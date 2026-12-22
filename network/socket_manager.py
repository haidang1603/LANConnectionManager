"""TCP Server/Client and UDP Manager with Qt signals for thread-safe UI."""
import socket
import json
import hashlib
import threading
import struct
import os
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional, Dict
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from network.network_utils import (
    connect_dual_stack, create_server_socket,
    resolve_socket_addresses, format_ip_port
)

logger = logging.getLogger(__name__)


def _normalize_ip_key(ip: str) -> str:
    """Normalize IP strings so ::ffff:192.168.1.15 matches 192.168.1.15."""
    raw = (ip or "").strip().strip("[]")
    if not raw:
        return ""
    try:
        import ipaddress
        parsed = ipaddress.ip_address(raw)
        if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(parsed)
    except ValueError:
        return raw


def _compute_file_sha256(file_path: str) -> str:
    """Compute SHA-256 hex digest of a file in streaming 64KB chunks."""
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


# ─── TCP Server ──────────────────────────────────────────────────────

class TCPServer(QThread):
    """Multi-client TCP server running in a background thread.

    Signals:
        client_connected: (client_address: str)
        client_disconnected: (client_address: str)
        message_received: (client_address: str, message: str)
        server_started: (port: int)
        server_stopped: ()
        server_error: (error_message: str)
        status_changed: (status: str)
    """

    client_connected = Signal(str)
    client_disconnected = Signal(str)
    message_received = Signal(str, str)
    server_started = Signal(int)
    server_stopped = Signal()
    server_error = Signal(str)
    status_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._port: int = 5000
        self._host: str = ""
        self._ip_version: str = "auto"
        self._running: bool = False
        self._server_socket: Optional[socket.socket] = None
        self._clients: Dict[str, socket.socket] = {}
        self._client_ips: Dict[str, str] = {}
        self._clients_lock = threading.Lock()
        self._max_clients: int = 20
        self._buffer_size: int = 4096
        self._block_service = None
        self._device_resource_service = None

    def attach_services(self, db, block_service=None, device_resource_service=None) -> None:
        """Attach block and per-device resource/protocol enforcement services."""
        from services.block_service import BlockManagementService
        from services.device_resource_service import DeviceResourceService
        self._block_service = block_service or BlockManagementService(db)
        self._device_resource_service = device_resource_service or DeviceResourceService(db)

    def configure(self, port: int = 5000, host: str = "",
                  max_clients: int = 20, buffer_size: int = 4096,
                  ip_version: str = "auto") -> None:
        """Configure server parameters."""
        self._port = port
        self._host = host
        self._max_clients = max_clients
        self._buffer_size = buffer_size
        self._ip_version = ip_version or "auto"

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def client_count(self) -> int:
        return len(self._clients)

    @property
    def client_list(self) -> list:
        return list(self._clients.keys())

    def stop(self) -> None:
        """Stop the server gracefully and close active client sockets."""
        self._running = False
        # Close server socket to unblock accept()
        if self._server_socket:
            try:
                self._server_socket.close()
            except OSError:
                pass
        with self._clients_lock:
            clients_snapshot = list(self._clients.values())
        for sock in clients_snapshot:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def disconnect_ip(self, target_ip: str) -> int:
        """Immediately disconnect all active TCP clients matching target_ip."""
        target = _normalize_ip_key(target_ip)
        if not target:
            return 0
        to_close = []
        with self._clients_lock:
            for addr, ip in list(self._client_ips.items()):
                if _normalize_ip_key(ip) == target:
                    sock = self._clients.get(addr)
                    if sock:
                        to_close.append(sock)
        for sock in to_close:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        return len(to_close)

    def send_to_client(self, client_addr: str, message: str) -> bool:
        """Send message to a specific client.

        Args:
            client_addr: Client address string.
            message: Message to send.

        Returns:
            True if sent successfully.
        """
        with self._clients_lock:
            client_sock = self._clients.get(client_addr)
        if client_sock:
            try:
                data = message.encode('utf-8')
                client_sock.sendall(data)
                return True
            except (OSError, BrokenPipeError) as e:
                logger.error("Error sending to %s: %s", client_addr, e)
                self._remove_client(client_addr)
        return False

    def broadcast(self, message: str, exclude: Optional[str] = None) -> None:
        """Broadcast message to all connected clients.

        Args:
            message: Message to broadcast.
            exclude: Client address to exclude.
        """
        with self._clients_lock:
            addrs = list(self._clients.keys())
        for addr in addrs:
            if addr != exclude:
                self.send_to_client(addr, message)

    def run(self) -> None:
        """Main server loop."""
        try:
            self._server_socket = create_server_socket(
                host=self._host,
                port=self._port,
                socktype=socket.SOCK_STREAM,
                ip_version=self._ip_version,
                backlog=self._max_clients,
            )
            self._server_socket.settimeout(1.0)
            self._port = self._server_socket.getsockname()[1]
            self._running = True

            self.server_started.emit(self._port)
            self.status_changed.emit("RUNNING")
            logger.info("TCP Server started on %s (mode=%s)",
                        format_ip_port(self._host or "::", self._port), self._ip_version)

            with ThreadPoolExecutor(max_workers=self._max_clients) as executor:
                while self._running:
                    try:
                        client_socket, addr = self._server_socket.accept()
                        remote_ip = str(addr[0])
                        client_addr = format_ip_port(addr[0], addr[1])
                        if self._block_service and self._block_service.is_device_blocked(remote_ip):
                            self.server_error.emit(f"TCP connection from blocked device {remote_ip} rejected.")
                            client_socket.close()
                            continue
                        if self._device_resource_service:
                            p_ok, p_msg = self._device_resource_service.validate_device_protocol(remote_ip, "TCP")
                            if not p_ok:
                                self.server_error.emit(p_msg)
                                client_socket.close()
                                continue
                            with self._clients_lock:
                                cur_ip_count = sum(1 for v in self._client_ips.values() if v == remote_ip)
                            c_ok, c_msg = self._device_resource_service.validate_device_connection(remote_ip, cur_ip_count)
                            if not c_ok:
                                self.server_error.emit(c_msg)
                                client_socket.close()
                                continue
                        with self._clients_lock:
                            self._clients[client_addr] = client_socket
                            self._client_ips[client_addr] = remote_ip
                        self.client_connected.emit(client_addr)
                        logger.info("Client connected: %s", client_addr)

                        executor.submit(self._handle_client, client_socket, client_addr)

                    except socket.timeout:
                        continue
                    except OSError:
                        if self._running:
                            logger.error("Server socket error")
                        break

        except OSError as e:
            error_msg = f"Server error: {str(e)}"
            if "Address already in use" in str(e) or "10048" in str(e):
                error_msg = f"Port {self._port} is already in use"
            self.server_error.emit(error_msg)
            logger.error(error_msg)
        finally:
            self._cleanup()

    def _handle_client(self, client_socket: socket.socket, client_addr: str) -> None:
        """Handle communication with a single client.

        Args:
            client_socket: Client socket.
            client_addr: Client address string.
        """
        client_socket.settimeout(None)

        try:
            while self._running:
                with self._clients_lock:
                    if client_addr not in self._clients:
                        break
                try:
                    data = client_socket.recv(self._buffer_size)
                    if not data:
                        break  # Client disconnected

                    message = data.decode('utf-8', errors='replace')
                    self.message_received.emit(client_addr, message)

                except socket.timeout:
                    continue
                except ConnectionResetError:
                    break
                except OSError:
                    break
        finally:
            self._remove_client(client_addr)

    def _remove_client(self, client_addr: str) -> None:
        """Remove and clean up a client connection."""
        with self._clients_lock:
            client_sock = self._clients.pop(client_addr, None)
            self._client_ips.pop(client_addr, None)
        if client_sock:
            try:
                client_sock.close()
            except OSError:
                pass
            self.client_disconnected.emit(client_addr)
            logger.info("Client disconnected: %s", client_addr)

    def _cleanup(self) -> None:
        """Clean up all connections."""
        self._running = False
        with self._clients_lock:
            addrs = list(self._clients.keys())
        for addr in addrs:
            self._remove_client(addr)
        if self._server_socket:
            try:
                self._server_socket.close()
            except OSError:
                pass
            self._server_socket = None
        self.server_stopped.emit()
        self.status_changed.emit("STOPPED")
        logger.info("TCP Server stopped")


# ─── TCP Client ──────────────────────────────────────────────────────

class TCPClient(QThread):
    """TCP client running in a background thread.

    Signals:
        connected: (server_address: str)
        disconnected: ()
        message_received: (message: str)
        connection_error: (error_message: str)
        status_changed: (status: str)
    """

    connected = Signal(str)
    disconnected = Signal()
    message_received = Signal(str)
    connection_error = Signal(str)
    status_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._host: str = ""
        self._port: int = 5000
        self._ip_version: str = "auto"
        self._socket: Optional[socket.socket] = None
        self._running: bool = False
        self._buffer_size: int = 4096
        self._timeout: float = 5.0
        self._user_id: Optional[int] = None
        self._username: str = ""
        self._conn_limit_service = None
        self._policy_service = None
        self._permission_service = None
        self._device_resource_service = None

    def attach_services(self, db, user_id: Optional[int] = None, username: str = "",
                        conn_limit_service=None, policy_service=None,
                        permission_service=None, device_resource_service=None) -> None:
        """Attach Phase 04 access control, connection limit, and device protocol services."""
        from services.connection_limit_service import ConnectionLimitService
        from services.resource_policy_service import ResourcePolicyService
        from services.permission_service import PermissionService
        from services.device_resource_service import DeviceResourceService
        self._user_id = user_id
        self._username = username
        self._policy_service = policy_service or ResourcePolicyService(db)
        self._conn_limit_service = conn_limit_service or ConnectionLimitService(db, policy_service=self._policy_service)
        self._permission_service = permission_service or PermissionService(db)
        self._device_resource_service = device_resource_service or DeviceResourceService(db)

    def set_actor(self, user_id: Optional[int], username: str = "") -> None:
        """Update active authenticated user context for RBAC and session accounting."""
        self._user_id = user_id
        self._username = username

    def configure(self, host: str, port: int,
                  timeout: float = 5.0, buffer_size: int = 4096,
                  ip_version: str = "auto") -> None:
        """Configure client connection parameters."""
        self._host = host
        self._port = port
        self._timeout = timeout
        self._buffer_size = buffer_size
        self._ip_version = ip_version or "auto"

    @property
    def is_connected(self) -> bool:
        return self._running and self._socket is not None

    def disconnect_from_server(self) -> None:
        """Disconnect from the server."""
        self._running = False
        if self._socket:
            try:
                self._socket.close()
            except OSError:
                pass

    def send_message(self, message: str) -> bool:
        """Send a message to the server.

        Args:
            message: Message string to send.

        Returns:
            True if sent successfully.
        """
        if not self._socket or not self._running:
            return False
        try:
            self._socket.sendall(message.encode('utf-8'))
            return True
        except (OSError, BrokenPipeError) as e:
            self.connection_error.emit(f"Send error: {str(e)}")
            self.disconnect_from_server()
            return False

    def run(self) -> None:
        """Connect and listen for messages."""
        session_key: Optional[str] = None
        try:
            if self._permission_service and self._user_id is not None:
                ok, reason = self._permission_service.check_permission(
                    self._user_id, "network.tcp.use", action="TCP_CONNECT", resource=f"{self._host}:{self._port}"
                )
                if not ok:
                    self.connection_error.emit(reason)
                    return

            if self._policy_service and self._user_id is not None:
                ok, reason = self._policy_service.validate_tcp_client(self._user_id)
                if not ok:
                    self.connection_error.emit(reason)
                    return

            if self._device_resource_service and self._host:
                d_ok, d_msg = self._device_resource_service.validate_device_protocol(self._host, "TCP")
                if not d_ok:
                    self.connection_error.emit(d_msg)
                    return

            if self._conn_limit_service:
                ok, reason, session_key = self._conn_limit_service.acquire_session(
                    connection_type="TCP_CLIENT",
                    protocol="TCP",
                    user_id=self._user_id,
                    username=self._username,
                    remote_address=self._host,
                    remote_port=self._port,
                )
                if not ok:
                    self.connection_error.emit(reason)
                    return

            self._socket = connect_dual_stack(
                self._host, self._port,
                socktype=socket.SOCK_STREAM,
                timeout=self._timeout,
                ip_version=self._ip_version,
            )
            self._running = True
            self._socket.settimeout(1.0)  # For recv loop

            server_addr = format_ip_port(self._host, self._port)
            self.connected.emit(server_addr)
            self.status_changed.emit("CONNECTED")
            logger.info("Connected to server %s", server_addr)

            while self._running:
                try:
                    data = self._socket.recv(self._buffer_size)
                    if not data:
                        break  # Server closed connection

                    message = data.decode('utf-8', errors='replace')
                    self.message_received.emit(message)

                except socket.timeout:
                    continue
                except ConnectionResetError:
                    break
                except OSError:
                    if self._running:
                        break

        except ConnectionRefusedError:
            self.connection_error.emit(
                f"Connection refused: {self._host}:{self._port}"
            )
            logger.warning("Connection refused: %s:%d", self._host, self._port)
        except socket.timeout:
            self.connection_error.emit(
                f"Connection timed out: {self._host}:{self._port}"
            )
        except OSError as e:
            self.connection_error.emit(f"Connection error: {str(e)}")
            logger.error("TCP Client error: %s", e)
        finally:
            if self._conn_limit_service and session_key:
                self._conn_limit_service.release_session(session_key)
            self._running = False
            if self._socket:
                try:
                    self._socket.close()
                except OSError:
                    pass
                self._socket = None
            self.disconnected.emit()
            self.status_changed.emit("DISCONNECTED")
            logger.info("Disconnected from server")


# ─── UDP Manager ─────────────────────────────────────────────────────

class UDPManager(QThread):
    """UDP send/receive manager.

    Signals:
        message_received: (sender_address: str, message: str)
        listener_started: (port: int)
        listener_stopped: ()
        send_success: (target: str)
        udp_error: (error_message: str)
    """

    message_received = Signal(str, str)
    listener_started = Signal(int)
    listener_stopped = Signal()
    send_success = Signal(str)
    udp_error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._port: int = 5001
        self._host: str = ""
        self._ip_version: str = "auto"
        self._running: bool = False
        self._socket: Optional[socket.socket] = None
        self._buffer_size: int = 4096
        self._user_id: Optional[int] = None
        self._username: str = ""
        self._conn_limit_service = None
        self._policy_service = None
        self._permission_service = None
        self._device_resource_service = None

    def attach_services(self, db, user_id: Optional[int] = None, username: str = "",
                        conn_limit_service=None, policy_service=None,
                        permission_service=None, device_resource_service=None) -> None:
        """Attach Phase 04 access control, connection limit, and device protocol services."""
        from services.connection_limit_service import ConnectionLimitService
        from services.resource_policy_service import ResourcePolicyService
        from services.permission_service import PermissionService
        from services.device_resource_service import DeviceResourceService
        self._user_id = user_id
        self._username = username
        self._policy_service = policy_service or ResourcePolicyService(db)
        self._conn_limit_service = conn_limit_service or ConnectionLimitService(db, policy_service=self._policy_service)
        self._permission_service = permission_service or PermissionService(db)
        self._device_resource_service = device_resource_service or DeviceResourceService(db)

    def set_actor(self, user_id: Optional[int], username: str = "") -> None:
        """Update active authenticated user context for RBAC and session accounting."""
        self._user_id = user_id
        self._username = username

    def configure(self, port: int = 5001, buffer_size: int = 4096,
                  host: str = "", ip_version: str = "auto") -> None:
        """Configure UDP listener."""
        self._port = port
        self._buffer_size = buffer_size
        self._host = host
        self._ip_version = ip_version or "auto"

    @property
    def is_running(self) -> bool:
        return self._running

    def stop(self) -> None:
        """Stop the UDP listener."""
        self._running = False
        if self._socket:
            try:
                self._socket.close()
            except OSError:
                pass

    def send_message(self, target_ip: str, target_port: int, message: str,
                     ip_version: str = "auto") -> bool:
        """Send a UDP message over IPv4 or IPv6.

        Args:
            target_ip: Target IP address or hostname.
            target_port: Target port number.
            message: Message to send.
            ip_version: 'auto', 'ipv4', or 'ipv6'.

        Returns:
            True if sent successfully.
        """
        try:
            if self._permission_service and self._user_id is not None:
                ok, reason = self._permission_service.check_permission(
                    self._user_id, "network.udp.use", action="UDP_SEND", resource=f"{target_ip}:{target_port}"
                )
                if not ok:
                    self.udp_error.emit(reason)
                    return False

            if self._policy_service and self._user_id is not None:
                ok, reason = self._policy_service.validate_udp(self._user_id)
                if not ok:
                    self.udp_error.emit(reason)
                    return False

            if self._device_resource_service and target_ip:
                d_ok, d_msg = self._device_resource_service.validate_device_protocol(target_ip, "UDP")
                if not d_ok:
                    self.udp_error.emit(d_msg)
                    return False

            candidates = resolve_socket_addresses(
                target_ip, target_port,
                socktype=socket.SOCK_DGRAM,
                ip_version=ip_version,
            )
            last_err: Optional[Exception] = None
            data = message.encode('utf-8')
            for fam, stype, proto, _, sockaddr in candidates:
                try:
                    with socket.socket(fam, stype, proto) as sock:
                        sock.settimeout(2.0)
                        sock.sendto(data, sockaddr)
                        self.send_success.emit(format_ip_port(target_ip, target_port))
                        return True
                except OSError as e:
                    last_err = e
            if last_err:
                raise last_err
            return False
        except OSError as e:
            self.udp_error.emit(f"UDP send error: {str(e)}")
            logger.error("UDP send error: %s", e)
            return False

    def run(self) -> None:
        """UDP listener loop."""
        try:
            self._socket = create_server_socket(
                host=self._host,
                port=self._port,
                socktype=socket.SOCK_DGRAM,
                ip_version=self._ip_version,
            )
            self._socket.settimeout(1.0)
            self._port = self._socket.getsockname()[1]
            self._running = True

            self.listener_started.emit(self._port)
            logger.info("UDP Listener started on port %d (mode=%s)", self._port, self._ip_version)

            while self._running:
                try:
                    data, addr = self._socket.recvfrom(self._buffer_size)
                    if self._device_resource_service:
                        d_ok, d_msg = self._device_resource_service.validate_device_protocol(str(addr[0]), "UDP")
                        if not d_ok:
                            self.udp_error.emit(d_msg)
                            continue
                    message = data.decode('utf-8', errors='replace')
                    sender = format_ip_port(addr[0], addr[1])
                    self.message_received.emit(sender, message)

                except socket.timeout:
                    continue
                except OSError:
                    if self._running:
                        break

        except OSError as e:
            error_msg = f"UDP error: {str(e)}"
            if "10048" in str(e) or "Address already in use" in str(e):
                error_msg = f"Port {self._port} is already in use"
            self.udp_error.emit(error_msg)
            logger.error(error_msg)
        finally:
            self._running = False
            if self._socket:
                try:
                    self._socket.close()
                except OSError:
                    pass
                self._socket = None
            self.listener_stopped.emit()
            logger.info("UDP Listener stopped")


# ─── File Transfer Server ────────────────────────────────────────────

class FileTransferServer(QThread):
    """Server for receiving files over TCP.

    Signals:
        transfer_started: (filename: str, file_size: int, sender: str)
        transfer_progress: (bytes_received: int, total: int)
        transfer_complete: (filename: str, save_path: str)
        transfer_error: (error_message: str)
        server_ready: (port: int)
        server_stopped: ()
    """

    transfer_started = Signal(str, int, str)
    transfer_progress = Signal(int, int)
    transfer_complete = Signal(str, str)
    transfer_error = Signal(str)
    server_ready = Signal(int)
    server_stopped = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._port: int = 5003
        self._host: str = ""
        self._ip_version: str = "auto"
        self._running: bool = False
        self._save_dir: str = str(Path.home() / "Downloads")
        self._chunk_size: int = 8192
        self._policy_service = None
        self._block_service = None
        self._member_service = None
        self._audit_service = None
        self._conn_limit_service = None
        self._quota_service = None
        self._rate_limit_service = None
        self._permission_service = None
        self._transfer_repo = None
        self._device_resource_service = None
        self._active_remote_ips: Dict[str, int] = {}
        self._active_ips_lock = threading.Lock()

    def attach_services(self, db, policy_service=None, block_service=None,
                        audit_service=None, member_service=None,
                        conn_limit_service=None, quota_service=None,
                        rate_limit_service=None, permission_service=None,
                        device_resource_service=None) -> None:
        """Attach database services for policy, quota, rate-limit, and access enforcement."""
        from services.resource_policy_service import ResourcePolicyService
        from database.repository import TransferRepository
        self._transfer_repo = TransferRepository(db)
        from services.block_service import BlockManagementService
        from services.audit_service import AuditService
        from services.member_service import MemberService
        from services.connection_limit_service import ConnectionLimitService
        from services.transfer_quota_service import TransferQuotaService
        from services.transfer_rate_limit_service import TransferRateLimitService
        from services.permission_service import PermissionService
        from services.device_resource_service import DeviceResourceService
        self._audit_service = audit_service or AuditService(db)
        self._policy_service = policy_service or ResourcePolicyService(db, self._audit_service)
        self._block_service = block_service or BlockManagementService(db, self._audit_service)
        self._member_service = member_service or MemberService(db, self._audit_service)
        self._conn_limit_service = conn_limit_service or ConnectionLimitService(db, policy_service=self._policy_service, audit_service=self._audit_service)
        self._quota_service = quota_service or TransferQuotaService(db, policy_service=self._policy_service)
        self._rate_limit_service = rate_limit_service or TransferRateLimitService()
        self._permission_service = permission_service or PermissionService(db, self._audit_service)
        self._device_resource_service = device_resource_service or DeviceResourceService(db, self._audit_service)

    def configure(self, port: int = 5003, save_dir: str = "",
                  chunk_size: int = 8192, host: str = "",
                  ip_version: str = "auto") -> None:
        """Configure file transfer server."""
        self._port = port
        self._host = host
        self._ip_version = ip_version or "auto"
        if save_dir:
            self._save_dir = save_dir
        self._chunk_size = chunk_size

    def stop(self) -> None:
        """Stop the file transfer server."""
        self._running = False

    def run(self) -> None:
        """Listen for incoming file transfers."""
        server_socket = None
        try:
            server_socket = create_server_socket(
                host=self._host,
                port=self._port,
                socktype=socket.SOCK_STREAM,
                ip_version=self._ip_version,
                backlog=5,
            )
            server_socket.settimeout(1.0)
            self._port = server_socket.getsockname()[1]
            self._running = True

            self.server_ready.emit(self._port)
            logger.info("File transfer server listening on port %d (mode=%s)",
                        self._port, self._ip_version)

            while self._running:
                try:
                    client_socket, addr = server_socket.accept()
                    sender = format_ip_port(addr[0], addr[1])
                    self._receive_file(client_socket, sender)
                except socket.timeout:
                    continue
                except OSError:
                    if self._running:
                        break

        except OSError as e:
            self.transfer_error.emit(f"File server error: {str(e)}")
            logger.error("File server error: %s", e)
        finally:
            self._running = False
            if server_socket:
                try:
                    server_socket.close()
                except OSError:
                    pass
            self.server_stopped.emit()

    @staticmethod
    def _send_rejection(client_socket: socket.socket, reason: str) -> None:
        """Send REJECTED reason, signal write-EOF, and briefly drain incoming bytes to avoid RST on Windows."""
        try:
            client_socket.sendall(f"REJECTED: {reason}".encode("utf-8"))
            client_socket.shutdown(socket.SHUT_WR)
            client_socket.settimeout(0.15)
            drained = 0
            while drained < 262144:
                chunk = client_socket.recv(8192)
                if not chunk:
                    break
                drained += len(chunk)
        except OSError:
            pass

    def _receive_file(self, client_socket: socket.socket, sender: str) -> None:
        """Receive a file from a client.

        Protocol:
            1. Receive 4-byte header length
            2. Receive JSON header: {filename, file_size, username}
            3. Verify policy & block limits
            4. Receive file data in chunks
        """
        session_key: Optional[str] = None
        usage_log_id: Optional[int] = None
        save_path: Optional[str] = None
        transfer_completed = False
        tracked_remote_ip = ""
        try:
            client_socket.settimeout(120.0)
            try:
                remote_ip = str(client_socket.getpeername()[0])
            except OSError:
                remote_ip = ""

            if self._block_service and remote_ip and self._block_service.is_device_blocked(remote_ip):
                self._send_rejection(client_socket, "Device IP is blocked by administrator")
                self.transfer_error.emit(f"File transfer from {sender} rejected: Device IP {remote_ip} is blocked")
                return

            # Read header length (4 bytes, big-endian)
            header_len_data = self._recv_exact(client_socket, 4)
            if not header_len_data:
                return
            header_len = struct.unpack('>I', header_len_data)[0]

            # Read header
            header_data = self._recv_exact(client_socket, header_len)
            if not header_data:
                return
            header = json.loads(header_data.decode('utf-8'))

            raw_filename = header.get('filename', '')
            file_size = int(header.get('file_size', 0))
            username = header.get('username', '')
            expected_sha256 = str(header.get('sha256', '') or '').strip().lower()

            from services.transfer_quota_service import validate_safe_destination_path
            path_ok, path_msg, safe_dest = validate_safe_destination_path(
                self._save_dir, raw_filename, allow_overwrite=False
            )
            if not path_ok or safe_dest is None:
                self._send_rejection(client_socket, path_msg)
                self.transfer_error.emit(f"File transfer from {sender} rejected: {path_msg}")
                return

            filename = safe_dest.name
            save_path = str(safe_dest)
            member_id: Optional[int] = None
            user_rate_bps = 0
            max_allowed_bytes = 0

            # Policy, Permission, Quota, and Block validation
            if self._member_service and username:
                member = self._member_service.get_member_by_username(username)
                if member:
                    member_id = member.id
                    if self._block_service and self._block_service.is_blocked(member.id):
                        self._send_rejection(
                            client_socket,
                            "Access blocked: You are restricted from transferring files.",
                        )
                        self.transfer_error.emit(f"File transfer from {sender} blocked: Member {username} is blocked.")
                        if self._audit_service:
                            self._audit_service.log_event(
                                actor_name=username,
                                target_name=username,
                                action="FILE_TRANSFER_BLOCKED",
                                reason="Member is blocked",
                                result="FAILED"
                            )
                        return

                    if self._permission_service:
                        perm_ok, perm_msg = self._permission_service.check_permission(
                            member.id, "file.upload", action="FILE_UPLOAD", resource=filename
                        )
                        if not perm_ok:
                            self._send_rejection(client_socket, perm_msg)
                            self.transfer_error.emit(f"File transfer from {sender} rejected: {perm_msg}")
                            return

                    if self._policy_service:
                        allowed, pol_msg = self._policy_service.validate_file_send(member.id, file_size)
                        if not allowed:
                            self._send_rejection(client_socket, pol_msg)
                            self.transfer_error.emit(f"File transfer from {sender} rejected: {pol_msg}")
                            if self._audit_service:
                                self._audit_service.log_event(
                                    actor_name=username,
                                    target_name=username,
                                    action="FILE_TRANSFER_REJECTED",
                                    reason=pol_msg,
                                    result="FAILED"
                                )
                            return
                        eff_limits = self._policy_service.get_effective_limits(member.id)
                        user_rate_bps = int(eff_limits.get("max_upload_speed_bps", 0))
                        max_allowed_bytes = int(eff_limits.get("max_upload_size", 0))

                    if self._quota_service:
                        q_ok, q_msg = self._quota_service.validate_transfer_request(
                            member.id, "UPLOAD", file_size
                        )
                        if not q_ok:
                            self._send_rejection(client_socket, q_msg)
                            self.transfer_error.emit(f"File transfer from {sender} rejected: {q_msg}")
                            return

            if self._device_resource_service:
                try:
                    local_ip = str(client_socket.getsockname()[0])
                except OSError:
                    local_ip = ""
                if local_ip and local_ip not in ("0.0.0.0", "::"):
                    rcv_ok, rcv_msg, _rcv_bw = self._device_resource_service.validate_device_transfer(
                        local_ip, file_size, direction="RECEIVE"
                    )
                    if not rcv_ok:
                        self._send_rejection(client_socket, rcv_msg)
                        self.transfer_error.emit(f"File transfer from {sender} rejected: {rcv_msg}")
                        return
                if remote_ip:
                    with self._active_ips_lock:
                        cur_ft_conns = self._active_remote_ips.get(remote_ip, 0)
                    dc_ok, dc_msg = self._device_resource_service.validate_device_connection(remote_ip, cur_ft_conns)
                    if not dc_ok:
                        self._send_rejection(client_socket, dc_msg)
                        self.transfer_error.emit(f"File transfer from {sender} rejected: {dc_msg}")
                        return
                    dev_ok, dev_msg, dev_rate_bps = self._device_resource_service.validate_device_transfer(
                        remote_ip, file_size, direction="SEND"
                    )
                    if not dev_ok:
                        self._send_rejection(client_socket, dev_msg)
                        self.transfer_error.emit(f"File transfer from {sender} rejected: {dev_msg}")
                        return
                    if dev_rate_bps > 0 and (user_rate_bps == 0 or dev_rate_bps < user_rate_bps):
                        user_rate_bps = dev_rate_bps
                    with self._active_ips_lock:
                        self._active_remote_ips[remote_ip] = self._active_remote_ips.get(remote_ip, 0) + 1
                    tracked_remote_ip = remote_ip
                else:
                    tracked_remote_ip = ""
            else:
                tracked_remote_ip = ""

            if self._conn_limit_service:
                c_ok, c_msg, session_key = self._conn_limit_service.acquire_session(
                    connection_type="FILE_TRANSFER",
                    protocol="TCP",
                    user_id=member_id,
                    username=username,
                    remote_address=sender,
                )
                if not c_ok:
                    self._send_rejection(client_socket, c_msg)
                    self.transfer_error.emit(f"File transfer from {sender} rejected: {c_msg}")
                    return

            if self._quota_service:
                usage_log_id = self._quota_service.start_transfer_log(
                    user_id=member_id,
                    filename=filename,
                    direction="UPLOAD",
                    declared_bytes=file_size,
                )

            self.transfer_started.emit(filename, file_size, sender)
            logger.info("Receiving file: %s (%d bytes) from %s",
                         filename, file_size, sender)

            # Receive file data with actual byte verification, SHA-256 integrity, & rate limiting
            bytes_received = 0
            start_ts = time.monotonic()
            sha256_hasher = hashlib.sha256()
            with open(save_path, 'wb') as f:
                while bytes_received < file_size:
                    remaining = file_size - bytes_received
                    chunk_size = min(self._chunk_size, remaining)
                    data = client_socket.recv(chunk_size)
                    if not data:
                        raise ConnectionError("Connection lost during transfer")
                    if max_allowed_bytes > 0 and (bytes_received + len(data)) > max_allowed_bytes:
                        raise ValueError("Actual received bytes exceeded policy maximum file size.")
                    if self._rate_limit_service:
                        self._rate_limit_service.throttle(
                            len(data),
                            user_id=member_id,
                            direction="UPLOAD",
                            user_rate_bps=user_rate_bps,
                        )
                    f.write(data)
                    sha256_hasher.update(data)
                    bytes_received += len(data)
                    if self._quota_service and member_id is not None:
                        self._quota_service.record_transferred_bytes(member_id, "UPLOAD", len(data))
                    if self._device_resource_service and remote_ip:
                        self._device_resource_service.record_device_usage(remote_ip, len(data))
                    self.transfer_progress.emit(bytes_received, file_size)

            actual_sha256 = sha256_hasher.hexdigest().lower()
            if expected_sha256 and actual_sha256 != expected_sha256:
                raise ValueError(
                    f"File integrity check (SHA-256) failed: expected {expected_sha256[:12]}..., got {actual_sha256[:12]}..."
                )

            elapsed = max(0.001, time.monotonic() - start_ts)
            avg_bps = bytes_received / elapsed
            if self._quota_service:
                self._quota_service.finish_transfer_log(
                    usage_log_id, bytes_received, "COMPLETED", peak_speed_bps=avg_bps, avg_speed_bps=avg_bps
                )
            if self._transfer_repo is not None:
                try:
                    from database.models import FileTransfer
                    self._transfer_repo.add(FileTransfer(
                        filename=filename,
                        file_size=bytes_received,
                        direction="RECEIVE",
                        peer_address=sender,
                        status="COMPLETED",
                        bytes_transferred=bytes_received,
                    ))
                except Exception as repo_err:
                    logger.debug("Failed to persist received transfer record: %s", repo_err)

            # Send acknowledgment
            client_socket.sendall(b"OK")
            transfer_completed = True

            self.transfer_complete.emit(filename, save_path)
            logger.info("File received: %s -> %s (sha256=%s)", filename, save_path, actual_sha256[:12])

        except Exception as e:
            if self._quota_service and usage_log_id is not None:
                self._quota_service.finish_transfer_log(
                    usage_log_id, 0, "FAILED", rejection_reason=str(e)
                )
            if not transfer_completed and save_path and os.path.exists(save_path):
                try:
                    os.remove(save_path)
                except OSError:
                    pass
            try:
                client_socket.sendall(f"REJECTED: {e}".encode("utf-8"))
            except OSError:
                pass
            self.transfer_error.emit(f"File receive error: {str(e)}")
            logger.error("File receive error: %s", e)
        finally:
            if tracked_remote_ip:
                with self._active_ips_lock:
                    cnt = self._active_remote_ips.get(tracked_remote_ip, 0) - 1
                    if cnt > 0:
                        self._active_remote_ips[tracked_remote_ip] = cnt
                    else:
                        self._active_remote_ips.pop(tracked_remote_ip, None)
            if self._conn_limit_service and session_key:
                self._conn_limit_service.release_session(session_key)
            try:
                client_socket.close()
            except OSError:
                pass

    @staticmethod
    def _recv_exact(sock: socket.socket, size: int) -> Optional[bytes]:
        """Receive exactly size bytes from socket."""
        data = bytearray()
        while len(data) < size:
            chunk = sock.recv(size - len(data))
            if not chunk:
                return None
            data.extend(chunk)
        return bytes(data)


# ─── File Transfer Client ────────────────────────────────────────────

class FileTransferClient(QThread):
    """Client for sending files over TCP.

    Signals:
        transfer_started: (filename: str, file_size: int)
        transfer_progress: (bytes_sent: int, total: int)
        transfer_complete: (filename: str)
        transfer_error: (error_message: str)
        speed_update: (bytes_per_sec: float)
    """

    transfer_started = Signal(str, int)
    transfer_progress = Signal(int, int)
    transfer_complete = Signal(str)
    transfer_error = Signal(str)
    speed_update = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._target_ip: str = ""
        self._target_port: int = 5003
        self._file_path: str = ""
        self._chunk_size: int = 8192
        self._sender_username: str = ""
        self._ip_version: str = "auto"
        self._cancelled: bool = False
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._override_sha256: Optional[str] = None

    def configure(self, target_ip: str, target_port: int,
                  file_path: str, chunk_size: int = 8192,
                  sender_username: str = "", ip_version: str = "auto") -> None:
        """Configure file transfer."""
        self._target_ip = target_ip
        self._target_port = target_port
        self._file_path = file_path
        self._chunk_size = chunk_size
        self._sender_username = sender_username
        self._ip_version = ip_version or "auto"
        self._cancelled = False
        self._pause_event.set()
        self._override_sha256 = None

    @property
    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    def pause(self) -> None:
        """Pause active transfer."""
        self._pause_event.clear()

    def resume(self) -> None:
        """Resume paused transfer."""
        self._pause_event.set()

    def cancel(self) -> None:
        """Cancel the transfer."""
        self._cancelled = True
        self._pause_event.set()

    def run(self) -> None:
        """Send the file."""
        sock = None
        try:
            if not os.path.isfile(self._file_path):
                self.transfer_error.emit(f"File not found: {self._file_path}")
                return

            filename = os.path.basename(self._file_path)
            file_size = os.path.getsize(self._file_path)
            file_sha256 = self._override_sha256 or _compute_file_sha256(self._file_path)

            # Connect (Dual-Stack)
            sock = connect_dual_stack(
                self._target_ip, self._target_port,
                socktype=socket.SOCK_STREAM,
                timeout=10.0,
                ip_version=self._ip_version,
            )

            # Send header
            header = json.dumps({
                'filename': filename,
                'file_size': file_size,
                'username': self._sender_username,
                'sha256': file_sha256,
            }).encode('utf-8')
            sock.sendall(struct.pack('>I', len(header)))
            sock.sendall(header)

            self.transfer_started.emit(filename, file_size)
            logger.info("Sending file: %s (%d bytes, sha256=%s) to %s:%d",
                         filename, file_size, file_sha256[:12], self._target_ip, self._target_port)

            # Send file data
            bytes_sent = 0
            start_time = time.time()
            last_speed_update = start_time

            with open(self._file_path, 'rb') as f:
                while bytes_sent < file_size:
                    while not self._pause_event.is_set():
                        if self._cancelled:
                            self.transfer_error.emit("Transfer cancelled")
                            return
                        time.sleep(0.05)

                    if self._cancelled:
                        self.transfer_error.emit("Transfer cancelled")
                        return

                    data = f.read(self._chunk_size)
                    if not data:
                        break
                    try:
                        sock.sendall(data)
                    except (ConnectionResetError, BrokenPipeError, OSError) as send_err:
                        try:
                            sock.settimeout(1.0)
                            ack = sock.recv(1024)
                            if ack:
                                err_msg = ack.decode('utf-8', errors='replace')
                                if err_msg.startswith("REJECTED:"):
                                    err_msg = err_msg[9:].strip()
                                self.transfer_error.emit(f"Transfer rejected: {err_msg}")
                                return
                        except OSError:
                            pass
                        raise send_err
                    bytes_sent += len(data)
                    self.transfer_progress.emit(bytes_sent, file_size)

                    # Speed update every 0.5s
                    now = time.time()
                    if now - last_speed_update >= 0.5:
                        elapsed = now - start_time
                        if elapsed > 0:
                            speed = bytes_sent / elapsed
                            self.speed_update.emit(speed)
                        last_speed_update = now

            # Wait for acknowledgment
            sock.settimeout(10.0)
            ack = sock.recv(1024)
            if ack != b"OK":
                err_msg = ack.decode('utf-8', errors='replace')
                if err_msg.startswith("REJECTED:"):
                    err_msg = err_msg[9:].strip()
                self.transfer_error.emit(f"Transfer rejected: {err_msg}")
                return

            self.transfer_complete.emit(filename)
            logger.info("File sent successfully: %s", filename)

        except ConnectionRefusedError:
            self.transfer_error.emit(
                f"Connection refused: {self._target_ip}:{self._target_port}"
            )
        except socket.timeout:
            self.transfer_error.emit("Transfer timed out")
        except Exception as e:
            self.transfer_error.emit(f"Transfer error: {str(e)}")
            logger.error("File transfer error: %s", e)
        finally:
            if sock:
                try:
                    sock.close()
                except OSError:
                    pass


# ─── LAN Chat ────────────────────────────────────────────────────────

class LANChatServer(QThread):
    """TCP-based chat server for LAN messaging with admin moderation & access control.

    Signals:
        chat_message: (username: str, message: str, ip: str, timestamp: str)
        user_joined: (username: str, ip: str)
        user_left: (username: str, ip: str)
        server_started: (port: int)
        server_stopped: ()
        chat_error: (error: str)
        user_restricted: (username: str, reason: str)
    """

    chat_message = Signal(str, str, str, str)
    user_joined = Signal(str, str)
    user_left = Signal(str, str)
    users_updated = Signal(list)
    server_started = Signal(int)
    server_stopped = Signal()
    chat_error = Signal(str)
    user_restricted = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._port: int = 5002
        self._host: str = ""
        self._ip_version: str = "auto"
        self._running: bool = False
        self._server_socket: Optional[socket.socket] = None
        self._clients: Dict[str, dict] = {}  # addr -> {socket, username, ip, member_id}
        self._clients_lock = threading.Lock()
        self._member_service = None
        self._moderation_service = None
        self._block_service = None
        self._audit_service = None
        self._chat_repo = None
        self._device_resource_service = None
        self._save_history: bool = True

    def set_save_history(self, enabled: bool) -> None:
        self._save_history = bool(enabled)

    def attach_services(self, db, member_service=None, moderation_service=None,
                        block_service=None, audit_service=None,
                        device_resource_service=None) -> None:
        """Attach database services for authentication, moderation, and block enforcement."""
        from services.member_service import MemberService
        from services.chat_moderation_service import ChatModerationService
        from services.block_service import BlockManagementService
        from services.audit_service import AuditService
        from services.device_resource_service import DeviceResourceService
        from database.repository import ChatRepository
        self._audit_service = audit_service or AuditService(db)
        self._member_service = member_service or MemberService(db, self._audit_service)
        self._moderation_service = moderation_service or ChatModerationService(db, self._audit_service)
        self._block_service = block_service or BlockManagementService(db, self._audit_service)
        self._device_resource_service = device_resource_service or DeviceResourceService(db, self._audit_service)
        self._chat_repo = ChatRepository(db)

    def _broadcast_user_list(self) -> None:
        """Emit and broadcast current online chat users to all connected clients."""
        with self._clients_lock:
            users = [
                {
                    'username': info.get('username', 'Unknown'),
                    'ip': info.get('ip', ''),
                    'status': 'ONLINE',
                }
                for info in self._clients.values()
                if info.get('username') and info.get('username') != 'Unknown'
            ]
            clients_snapshot = list(self._clients.items())
        self.users_updated.emit(users)
        payload = json.dumps({'type': 'users', 'users': users}).encode('utf-8') + b'\n'
        for _addr, info in clients_snapshot:
            try:
                info['socket'].sendall(payload)
            except OSError:
                pass

    def kick_user(self, username: str, reason: str = "Kicked by administrator") -> bool:
        """Kick a user and terminate their connection."""
        kicked = False
        with self._clients_lock:
            for addr, info in list(self._clients.items()):
                if info.get('username') == username:
                    sock = info.get('socket')
                    try:
                        sock.sendall(json.dumps({'type': 'kicked', 'reason': reason}).encode('utf-8') + b'\n')
                        sock.close()
                    except OSError:
                        pass
                    kicked = True
        return kicked

    def notify_user_policy(self, username: str, allow_chat: bool, reason: str = "") -> None:
        """Notify a connected client that their chat policy changed."""
        with self._clients_lock:
            for addr, info in self._clients.items():
                if info.get('username') == username:
                    sock = info.get('socket')
                    try:
                        sock.sendall(json.dumps({
                            'type': 'policy_notice',
                            'allow_chat': allow_chat,
                            'message': reason
                        }).encode('utf-8') + b'\n')
                    except OSError:
                        pass

    def configure(self, port: int = 5002, host: str = "", ip_version: str = "auto") -> None:
        """Configure chat server."""
        self._port = port
        self._host = host
        self._ip_version = ip_version or "auto"

    def stop(self) -> None:
        """Stop the chat server and close active client sockets to unblock workers."""
        self._running = False
        if self._server_socket:
            try:
                self._server_socket.close()
            except OSError:
                pass
        with self._clients_lock:
            clients_snapshot = list(self._clients.values())
        for info in clients_snapshot:
            sock = info.get('socket')
            if sock:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass

    def disconnect_ip(self, target_ip: str, reason: str = "Device blocked by administrator") -> int:
        """Immediately disconnect all active LAN Chat clients matching target_ip."""
        target = _normalize_ip_key(target_ip)
        if not target:
            return 0
        notice = json.dumps({
            'type': 'error',
            'code': 'BLOCKED',
            'message': f"Access blocked: {reason} ({target})",
        }).encode('utf-8') + b'\n'
        matched = []
        with self._clients_lock:
            for addr, info in list(self._clients.items()):
                if _normalize_ip_key(info.get('ip', '')) == target:
                    matched.append((info.get('username', 'Unknown'), info.get('socket')))
        for username, sock in matched:
            if sock:
                try:
                    sock.sendall(notice)
                except OSError:
                    pass
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass
            self.user_restricted.emit(username, f"Disconnected ({reason}: {target})")
        return len(matched)

    def broadcast_message(self, username: str, message: str,
                          exclude: Optional[str] = None) -> None:
        """Broadcast a chat message to all connected clients."""
        msg_data = json.dumps({
            'type': 'message',
            'username': username,
            'message': message,
            'timestamp': time.strftime("%H:%M:%S"),
        }).encode('utf-8')

        with self._clients_lock:
            clients_snapshot = list(self._clients.items())
        for addr, info in clients_snapshot:
            if addr != exclude:
                try:
                    info['socket'].sendall(msg_data + b'\n')
                except (OSError, BrokenPipeError):
                    self._remove_client(addr)

    def run(self) -> None:
        """Chat server main loop."""
        try:
            self._server_socket = create_server_socket(
                host=self._host,
                port=self._port,
                socktype=socket.SOCK_STREAM,
                ip_version=self._ip_version,
                backlog=20,
            )
            self._server_socket.settimeout(1.0)
            self._port = self._server_socket.getsockname()[1]
            self._running = True

            self.server_started.emit(self._port)
            logger.info("LAN Chat server started on port %d (mode=%s)",
                        self._port, self._ip_version)

            with ThreadPoolExecutor(max_workers=20) as executor:
                while self._running:
                    try:
                        client_socket, addr = self._server_socket.accept()
                        client_addr = format_ip_port(addr[0], addr[1])
                        with self._clients_lock:
                            self._clients[client_addr] = {
                                'socket': client_socket,
                                'username': 'Unknown',
                                'ip': addr[0],
                                'member_id': None,
                            }
                        executor.submit(self._handle_chat_client,
                                        client_socket, client_addr, addr[0])
                    except socket.timeout:
                        continue
                    except OSError:
                        if self._running:
                            break
        except OSError as e:
            self.chat_error.emit(f"Chat server error: {str(e)}")
        finally:
            self._cleanup()

    def _handle_chat_client(self, sock: socket.socket,
                            addr: str, ip: str) -> None:
        """Handle a chat client."""
        buffer = ""
        try:
            sock.settimeout(None)
            while self._running:
                with self._clients_lock:
                    if addr not in self._clients:
                        break
                try:
                    data = sock.recv(4096)
                    if not data:
                        break

                    buffer += data.decode('utf-8', errors='replace')

                    while '\n' in buffer:
                        line, buffer = buffer.split('\n', 1)
                        line = line.strip()
                        if not line:
                            continue

                        try:
                            msg = json.loads(line)
                            msg_type = msg.get('type', '')

                            if msg_type == 'join':
                                username = msg.get('username', 'Unknown')
                                if self._block_service and self._block_service.is_device_blocked(ip):
                                    sock.sendall(json.dumps({
                                        'type': 'error',
                                        'code': 'BLOCKED',
                                        'message': f"Access blocked: Device IP {ip} is blocked by administrator"
                                    }).encode('utf-8') + b'\n')
                                    self.user_restricted.emit(username, f"Join rejected (Device IP {ip} blocked)")
                                    return
                                if self._device_resource_service:
                                    d_ok, d_msg = self._device_resource_service.validate_device_chat(ip)
                                    if not d_ok:
                                        sock.sendall(json.dumps({
                                            'type': 'error',
                                            'code': 'DEVICE_RESTRICTED',
                                            'message': d_msg,
                                        }).encode('utf-8') + b'\n')
                                        self.user_restricted.emit(username, d_msg)
                                        return
                                    with self._clients_lock:
                                        cur_chat_ip = sum(
                                            1 for k, info in self._clients.items()
                                            if k != addr and info.get('ip') == ip
                                        )
                                    dc_ok, dc_msg = self._device_resource_service.validate_device_connection(ip, cur_chat_ip)
                                    if not dc_ok:
                                        sock.sendall(json.dumps({
                                            'type': 'error',
                                            'code': 'DEVICE_LIMIT',
                                            'message': dc_msg,
                                        }).encode('utf-8') + b'\n')
                                        self.user_restricted.emit(username, dc_msg)
                                        return
                                member_id = None
                                if self._member_service:
                                    member = self._member_service.get_member_by_username(username)
                                    if member:
                                        member_id = member.id
                                        # Check block
                                        if self._block_service and self._block_service.is_blocked(member.id):
                                            block_info = self._block_service.get_active_block(member.id)
                                            b_reason = block_info.reason if block_info else "Account blocked"
                                            sock.sendall(json.dumps({
                                                'type': 'error',
                                                'code': 'BLOCKED',
                                                'message': f"Access blocked: {b_reason}"
                                            }).encode('utf-8') + b'\n')
                                            self.user_restricted.emit(username, f"Join rejected (Blocked: {b_reason})")
                                            if self._audit_service:
                                                self._audit_service.log_event(
                                                    actor_name=username,
                                                    target_name=username,
                                                    action="CHAT_JOIN_BLOCKED",
                                                    reason=b_reason,
                                                    result="FAILED"
                                                )
                                            return

                                        # Check policy notice
                                        if self._moderation_service:
                                            allowed, m_reason = self._moderation_service.is_chat_allowed(member.id)
                                            if not allowed:
                                                sock.sendall(json.dumps({
                                                    'type': 'policy_notice',
                                                    'allow_chat': False,
                                                    'message': m_reason
                                                }).encode('utf-8') + b'\n')

                                with self._clients_lock:
                                    if addr in self._clients:
                                        self._clients[addr]['username'] = username
                                        self._clients[addr]['member_id'] = member_id

                                self.user_joined.emit(username, ip)
                                self._broadcast_user_list()
                                self.broadcast_message(
                                    "System",
                                    f"{username} has joined the chat",
                                    exclude=addr
                                )

                            elif msg_type == 'message':
                                with self._clients_lock:
                                    client_info = self._clients.get(addr, {})
                                    username = client_info.get('username', 'Unknown')
                                    member_id = client_info.get('member_id')
                                message = msg.get('message', '')
                                timestamp = msg.get(
                                    'timestamp',
                                    time.strftime("%H:%M:%S")
                                )

                                # If member_id was not resolved at join, try to look up now
                                if member_id is None and self._member_service:
                                    m_lookup = self._member_service.get_member_by_username(username)
                                    if m_lookup:
                                        member_id = m_lookup.id
                                        with self._clients_lock:
                                            if addr in self._clients:
                                                self._clients[addr]['member_id'] = member_id

                                # 1. Block Check
                                if self._block_service and member_id and self._block_service.is_blocked(member_id):
                                    sock.sendall(json.dumps({
                                        'type': 'error',
                                        'code': 'BLOCKED',
                                        'message': "Access blocked: You are restricted from using LAN services."
                                    }).encode('utf-8') + b'\n')
                                    self.user_restricted.emit(username, "Blocked member attempted to send message")
                                    continue

                                # 2. Chat Moderation Check (Ban Chat / Mute)
                                if self._moderation_service and member_id:
                                    allowed, m_reason = self._moderation_service.is_chat_allowed(member_id)
                                    if not allowed:
                                        sock.sendall(json.dumps({
                                            'type': 'error',
                                            'code': 'MUTED',
                                            'message': f"Cannot send message: {m_reason}"
                                        }).encode('utf-8') + b'\n')
                                        self.user_restricted.emit(username, f"Message rejected: {m_reason}")
                                        if self._audit_service:
                                            self._audit_service.log_event(
                                                actor_name=username,
                                                target_name=username,
                                                action="CHAT_MESSAGE_REJECTED",
                                                reason=m_reason,
                                                result="FAILED"
                                            )
                                        continue

                                # 3. Rate Limit Check
                                if self._moderation_service:
                                    allowed, r_msg = self._moderation_service.check_rate_limit(username or addr)
                                    if not allowed:
                                        sock.sendall(json.dumps({
                                            'type': 'error',
                                            'code': 'RATE_LIMIT',
                                            'message': r_msg
                                        }).encode('utf-8') + b'\n')
                                        self.user_restricted.emit(username, "Rate limit exceeded")
                                        continue

                                # 4. Device Chat Permission Check
                                if self._device_resource_service:
                                    d_ok, d_msg = self._device_resource_service.validate_device_chat(ip)
                                    if not d_ok:
                                        sock.sendall(json.dumps({
                                            'type': 'error',
                                            'code': 'DEVICE_RESTRICTED',
                                            'message': d_msg,
                                        }).encode('utf-8') + b'\n')
                                        self.user_restricted.emit(username, d_msg)
                                        continue

                                # 5. Inappropriate Speech Content Filter & Auto-Moderation
                                if self._moderation_service:
                                    is_clean, matched = self._moderation_service.check_message_content(message)
                                    if not is_clean:
                                        err_text = f"Message blocked: inappropriate language detected ('{matched}')."
                                        sock.sendall(json.dumps({
                                            'type': 'error',
                                            'code': 'INAPPROPRIATE_SPEECH',
                                            'message': err_text,
                                        }).encode('utf-8') + b'\n')
                                        self.user_restricted.emit(username, f"Inappropriate speech detected: '{matched}'")
                                        if self._audit_service:
                                            self._audit_service.log_event(
                                                actor_name=username,
                                                target_name=username,
                                                action="CHAT_INAPPROPRIATE_SPEECH",
                                                new_value=message[:120],
                                                reason=f"Matched keyword: {matched}",
                                                result="BLOCKED",
                                            )
                                        auto_action = self._moderation_service.get_auto_mod_action()
                                        if auto_action in ("MUTE", "BLOCK") and member_id is not None and username != "admin":
                                            self._moderation_service.moderate_inappropriate_speech(
                                                actor_name="SYSTEM_AUTOMOD",
                                                target_username=username,
                                                action=auto_action,
                                                reason=f"Automatic moderation: inappropriate language ('{matched}')",
                                                message_snippet=message[:120],
                                                actor_member_id=1,
                                                chat_server=self,
                                            )
                                            if auto_action == "BLOCK":
                                                break
                                        continue

                                # If checks pass, broadcast and optionally persist!
                                if self._save_history and self._chat_repo is not None:
                                    try:
                                        from database.models import ChatMessage
                                        self._chat_repo.add(ChatMessage(
                                            username=username,
                                            message=message,
                                            ip_address=ip,
                                            timestamp=timestamp,
                                            is_sent=False,
                                        ))
                                    except Exception:
                                        pass
                                self.chat_message.emit(
                                    username, message, ip, timestamp
                                )
                                self.broadcast_message(
                                    username, message, exclude=addr
                                )

                        except json.JSONDecodeError:
                            continue

                except socket.timeout:
                    continue
                except ConnectionResetError:
                    break
                except OSError:
                    break
        finally:
            self._remove_client(addr)

    def _remove_client(self, addr: str) -> None:
        """Remove a chat client."""
        with self._clients_lock:
            client_info = self._clients.pop(addr, None)
        if client_info:
            username = client_info.get('username', 'Unknown')
            ip = client_info.get('ip', '')
            try:
                client_info['socket'].close()
            except OSError:
                pass
            self.user_left.emit(username, ip)
            self._broadcast_user_list()
            self.broadcast_message("System", f"{username} has left the chat")

    def _cleanup(self) -> None:
        """Clean up all resources."""
        self._running = False
        with self._clients_lock:
            addrs = list(self._clients.keys())
        for addr in addrs:
            self._remove_client(addr)
        if self._server_socket:
            try:
                self._server_socket.close()
            except OSError:
                pass
        self.server_stopped.emit()


class LANChatClient(QThread):
    """TCP-based chat client with policy and moderation awareness.

    Signals:
        connected: ()
        disconnected: ()
        chat_message: (username: str, message: str, timestamp: str)
        chat_error: (error: str)
        policy_updated: (allow_chat: bool, message: str)
    """

    connected = Signal()
    disconnected = Signal()
    chat_message = Signal(str, str, str)
    chat_error = Signal(str)
    policy_updated = Signal(bool, str)
    users_updated = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._host: str = ""
        self._port: int = 5002
        self._username: str = ""
        self._ip_version: str = "auto"
        self._socket: Optional[socket.socket] = None
        self._running: bool = False

    def configure(self, host: str, port: int, username: str,
                  ip_version: str = "auto") -> None:
        """Configure chat client."""
        self._host = host
        self._port = port
        self._username = username
        self._ip_version = ip_version or "auto"

    @property
    def is_connected(self) -> bool:
        return self._running

    def disconnect_chat(self) -> None:
        """Disconnect from chat server."""
        self._running = False
        if self._socket:
            try:
                self._socket.close()
            except OSError:
                pass

    def send_chat_message(self, message: str) -> bool:
        """Send a chat message."""
        if not self._socket or not self._running:
            return False
        try:
            msg_data = json.dumps({
                'type': 'message',
                'username': self._username,
                'message': message,
                'timestamp': time.strftime("%H:%M:%S"),
            }).encode('utf-8')
            self._socket.sendall(msg_data + b'\n')
            return True
        except (OSError, BrokenPipeError) as e:
            self.chat_error.emit(f"Send error: {str(e)}")
            self.disconnect_chat()
            return False

    def run(self) -> None:
        """Connect and listen for messages."""
        try:
            self._socket = connect_dual_stack(
                self._host, self._port,
                socktype=socket.SOCK_STREAM,
                timeout=5.0,
                ip_version=self._ip_version,
            )
            self._running = True
            self._socket.settimeout(1.0)

            # Send join message
            join_msg = json.dumps({
                'type': 'join',
                'username': self._username,
            }).encode('utf-8')
            self._socket.sendall(join_msg + b'\n')

            self.connected.emit()
            logger.info("Chat connected to %s:%d as %s",
                         self._host, self._port, self._username)

            buffer = ""
            while self._running:
                try:
                    data = self._socket.recv(4096)
                    if not data:
                        break

                    buffer += data.decode('utf-8', errors='replace')

                    while '\n' in buffer:
                        line, buffer = buffer.split('\n', 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            msg = json.loads(line)
                            mtype = msg.get('type')
                            if mtype == 'message':
                                self.chat_message.emit(
                                    msg.get('username', 'Unknown'),
                                    msg.get('message', ''),
                                    msg.get('timestamp', ''),
                                )
                            elif mtype == 'users':
                                self.users_updated.emit(msg.get('users', []))
                            elif mtype == 'policy_notice':
                                self.policy_updated.emit(
                                    bool(msg.get('allow_chat', True)),
                                    msg.get('message', '')
                                )
                            elif mtype == 'error':
                                err_msg = msg.get('message', '')
                                code = msg.get('code', '')
                                self.chat_error.emit(err_msg)
                                if code == 'MUTED':
                                    self.policy_updated.emit(False, err_msg)
                            elif mtype == 'kicked':
                                self.chat_error.emit(f"You were kicked: {msg.get('reason', '')}")
                                self.disconnect_chat()
                        except json.JSONDecodeError:
                            continue

                except socket.timeout:
                    continue
                except ConnectionResetError:
                    break
                except OSError:
                    if self._running:
                        break

        except ConnectionRefusedError:
            self.chat_error.emit(f"Chat server not available at {self._host}:{self._port}")
        except socket.timeout:
            self.chat_error.emit("Connection timed out")
        except OSError as e:
            self.chat_error.emit(f"Chat error: {str(e)}")
        finally:
            self._running = False
            if self._socket:
                try:
                    self._socket.close()
                except OSError:
                    pass
                self._socket = None
            self.disconnected.emit()

