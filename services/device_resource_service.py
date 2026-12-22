"""Per-device resource allocation (MB quota, bandwidth, permissions) & enforcement service."""

from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from database.database import DatabaseManager
from database.repository import DeviceResourceQuotaRepository, MemberRepository
from services.audit_service import AuditService
from services.permission_service import PermissionService

logger = logging.getLogger(__name__)


class DeviceResourceService:
    """Service managing per-device MB quotas, bandwidth caps, and service permissions."""

    def __init__(self, db: DatabaseManager, audit_service: Optional[AuditService] = None):
        self.db = db
        self.repo = DeviceResourceQuotaRepository(db)
        self.member_repo = MemberRepository(db)
        self.audit_service = audit_service or AuditService(db)
        self.permission_service = PermissionService(db, self.audit_service)

    def _authorize(self, actor_name: str, actor_member_id: Optional[int], action: str, target: str) -> Tuple[bool, str]:
        """Verify administrator or resource/device management permission when actor_member_id or actor_name maps to a member."""
        member = None
        if actor_member_id is not None:
            member = self.member_repo.get_by_id(actor_member_id)
        elif actor_name:
            member = self.member_repo.get_by_username(actor_name)

        if member is None:
            return False, f"Unauthorized actor '{actor_name}': unknown account."

        if member.role_id == 1:
            return True, "OK"

        for perm in ("admin.resource.manage", "resource.configure"):
            ok, _ = self.permission_service.check_permission(
                member.id, perm, action=action, resource=target, audit_denied=False
            )
            if ok:
                return True, "OK"

        self.audit_service.log_event(
            actor_name=actor_name or member.username,
            target_name=target,
            action=f"{action}_DENIED",
            reason="Insufficient permission to allocate device resources",
            result="DENIED",
        )
        return False, "Permission denied: Administrator or resource management permission required."

    def allocate_resources(
        self,
        actor_name: str,
        actor_member_id: Optional[int],
        device_id: Optional[int],
        ip_address: str,
        mac_address: str = "",
        allocated_quota_mb: float = 0.0,
        max_file_size_mb: float = 0.0,
        max_bandwidth_kbps: int = 0,
        max_connections: int = 0,
        allow_chat: bool = True,
        allow_file_send: bool = True,
        allow_file_receive: bool = True,
        allow_tcp: bool = True,
        allow_udp: bool = True,
    ) -> Tuple[bool, str]:
        """Allocate data quota (MB) and permissions to a device, enforcing RBAC and validation."""
        clean_ip = (ip_address or "").strip()
        if not clean_ip:
            return False, "Device IP address is required."

        ok, auth_msg = self._authorize(actor_name, actor_member_id, "ALLOCATE_DEVICE_RESOURCE", clean_ip)
        if not ok:
            return False, auth_msg

        if allocated_quota_mb < 0 or max_file_size_mb < 0 or max_bandwidth_kbps < 0 or max_connections < 0:
            return False, "Quota, file size, bandwidth, and connection limits must be >= 0."

        self.repo.upsert(
            device_id=device_id,
            ip_address=clean_ip,
            mac_address=mac_address,
            allocated_quota_mb=allocated_quota_mb,
            max_file_size_mb=max_file_size_mb,
            max_bandwidth_kbps=max_bandwidth_kbps,
            max_connections=max_connections,
            allow_chat=allow_chat,
            allow_file_send=allow_file_send,
            allow_file_receive=allow_file_receive,
            allow_tcp=allow_tcp,
            allow_udp=allow_udp,
            updated_by=actor_name or "admin",
        )

        self.audit_service.log_event(
            actor_name=actor_name or "admin",
            target_name=clean_ip,
            action="ALLOCATE_DEVICE_RESOURCE",
            new_value=(
                f"quota={allocated_quota_mb:.2f}MB, max_file={max_file_size_mb:.2f}MB, "
                f"bw={max_bandwidth_kbps}KB/s, chat={allow_chat}, send={allow_file_send}, recv={allow_file_receive}"
            ),
            reason="Administrator updated device resource allocation",
            result="SUCCESS",
        )
        return True, f"Resource allocation saved for device {clean_ip}."

    def get_allocation(self, device_id: Optional[int] = None, ip_address: Optional[str] = None) -> Optional[dict]:
        """Retrieve allocation for a device ID or IP address."""
        if device_id is not None:
            row = self.repo.get_by_device_id(device_id)
            if row is not None:
                return row
        if ip_address:
            return self.repo.get_by_ip(ip_address.strip())
        return None

    def get_all_allocations(self) -> List[dict]:
        return self.repo.get_all()

    def reset_device_usage(
        self, actor_name: str, actor_member_id: Optional[int], device_id: int
    ) -> Tuple[bool, str]:
        """Reset recorded used bytes back to zero for a device."""
        row = self.repo.get_by_device_id(device_id)
        target = row["ip_address"] if row else f"device:{device_id}"
        ok, auth_msg = self._authorize(actor_name, actor_member_id, "RESET_DEVICE_QUOTA", target)
        if not ok:
            return False, auth_msg

        self.repo.reset_usage(device_id)
        self.audit_service.log_event(
            actor_name=actor_name or "admin",
            target_name=target,
            action="RESET_DEVICE_QUOTA",
            old_value=f"{row['used_bytes']} bytes" if row else "",
            new_value="0 bytes",
            reason="Administrator reset device quota usage",
            result="SUCCESS",
        )
        return True, f"Usage counter reset for {target}."

    def validate_device_transfer(
        self, ip_address: str, file_size_bytes: int, direction: str = "SEND"
    ) -> Tuple[bool, str, int]:
        """Validate whether a device IP can send or receive file_size_bytes.

        Args:
            ip_address: Target or remote device IP.
            file_size_bytes: File payload size in bytes.
            direction: 'SEND' checks allow_file_send; 'RECEIVE' checks allow_file_receive.

        Returns:
            (allowed: bool, reason: str, max_bandwidth_bps: int)
        """
        alloc = self.repo.get_by_ip((ip_address or "").strip())
        if alloc is None:
            return True, "OK", 0

        dir_norm = (direction or "SEND").strip().upper()
        if dir_norm == "RECEIVE":
            if not bool(alloc.get("allow_file_receive", 1)):
                return False, f"File receiving is disabled for device {ip_address}.", 0
        else:
            if not bool(alloc.get("allow_file_send", 1)):
                return False, f"File sending is disabled for device {ip_address}.", 0

        max_file_mb = float(alloc.get("max_file_size_mb", 0.0) or 0.0)
        if max_file_mb > 0 and file_size_bytes > int(max_file_mb * 1024 * 1024):
            size_mb = file_size_bytes / (1024 * 1024)
            return False, (
                f"File size ({size_mb:.2f} MB) exceeds device limit ({max_file_mb:.2f} MB) for {ip_address}."
            ), 0

        quota_mb = float(alloc.get("allocated_quota_mb", 0.0) or 0.0)
        if quota_mb > 0:
            quota_bytes = int(quota_mb * 1024 * 1024)
            used_bytes = int(alloc.get("used_bytes", 0) or 0)
            if used_bytes + file_size_bytes > quota_bytes:
                remaining_mb = max(0.0, (quota_bytes - used_bytes) / (1024 * 1024))
                need_mb = file_size_bytes / (1024 * 1024)
                return False, (
                    f"Device data quota exceeded for {ip_address}: needs {need_mb:.2f} MB, "
                    f"remaining {remaining_mb:.2f} MB of {quota_mb:.2f} MB."
                ), 0

        bw_kbps = int(alloc.get("max_bandwidth_kbps", 0) or 0)
        return True, "OK", bw_kbps * 1000 if bw_kbps > 0 else 0

    def validate_device_connection(self, ip_address: str, active_count: int) -> Tuple[bool, str]:
        """Validate whether a device IP can open another concurrent connection."""
        alloc = self.repo.get_by_ip((ip_address or "").strip())
        if alloc is None:
            return True, "OK"
        max_conns = int(alloc.get("max_connections", 0) or 0)
        if max_conns > 0 and active_count >= max_conns:
            return False, (
                f"Connection limit reached for device {ip_address}: "
                f"{active_count}/{max_conns} active connection(s)."
            )
        return True, "OK"

    def record_device_usage(self, ip_address: str, transferred_bytes: int) -> None:
        """Record actual transferred bytes against device quota."""
        self.repo.add_used_bytes((ip_address or "").strip(), transferred_bytes)

    def validate_device_chat(self, ip_address: str) -> Tuple[bool, str]:
        """Check if LAN Chat is allowed for a device IP."""
        alloc = self.repo.get_by_ip((ip_address or "").strip())
        if alloc is not None and not bool(alloc.get("allow_chat", 1)):
            return False, f"LAN Chat is disabled for device {ip_address}."
        return True, "OK"

    def validate_device_protocol(self, ip_address: str, protocol: str) -> Tuple[bool, str]:
        """Check whether TCP or UDP is permitted for a device IP."""
        alloc = self.repo.get_by_ip((ip_address or "").strip())
        if alloc is None:
            return True, "OK"
        proto = (protocol or "").strip().upper()
        if proto == "TCP" and not bool(alloc.get("allow_tcp", 1)):
            return False, f"TCP communication is disabled for device {ip_address}."
        if proto == "UDP" and not bool(alloc.get("allow_udp", 1)):
            return False, f"UDP communication is disabled for device {ip_address}."
        return True, "OK"
