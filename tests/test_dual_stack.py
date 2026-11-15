"""Comprehensive Dual-Stack (IPv4 & IPv6) Unit, Network, and Integration Tests."""
import os
import sys
import time
import socket
import sqlite3
import tempfile
import shutil
import unittest

os.environ['QT_QPA_PLATFORM'] = 'offscreen'

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication
_app = QApplication.instance() or QApplication([])

from utils.validators import (
    validate_ip, validate_ipv4, validate_ipv6, validate_subnet,
    validate_ip_range, is_private_ip, parse_ip_port, validate_ip_or_hostname
)
from network.network_utils import (
    parse_ip_address, get_ip_version, normalize_ip_address,
    is_ipv4, is_ipv6, is_link_local, format_ip_port, build_sockaddr,
    resolve_dns_records, resolve_socket_addresses, get_ip_range,
    get_network_interfaces, get_neighbor_cache
)
from network.ping import ping_detailed, tcp_probe
from network.scanner import LANScanner
from network.socket_manager import (
    TCPServer, TCPClient, UDPManager,
    FileTransferServer, FileTransferClient,
    LANChatServer, LANChatClient
)
from database.database import DatabaseManager
from database.models import Device, Connection
from services.device_service import DeviceService
from services.connection_service import ConnectionService
from ui.utilities_page import UtilitiesPage


def _free_port(family=socket.AF_INET, socktype=socket.SOCK_STREAM) -> int:
    with socket.socket(family, socktype) as s:
        addr = ("::1", 0) if family == socket.AF_INET6 else ("127.0.0.1", 0)
        s.bind(addr)
        return s.getsockname()[1]


class TestDualStackCore(unittest.TestCase):
    """Task 02.01: Core IPv4 & IPv6 address parsing, validation, normalization, and DNS."""

    def test_ipv4_and_ipv6_validation(self):
        self.assertTrue(validate_ipv4("192.168.1.10"))
        self.assertFalse(validate_ipv4("2001:db8::1"))
        self.assertTrue(validate_ipv6("::1"))
        self.assertTrue(validate_ipv6("2001:0db8:0000:0000:0000:0000:0000:0001"))
        self.assertTrue(validate_ipv6("fe80::1%14"))
        self.assertTrue(validate_ipv6("[2001:db8::1]"))
        self.assertFalse(validate_ipv6("192.168.1.1"))
        self.assertFalse(validate_ipv6("fe80::1%"))
        self.assertTrue(validate_ip("192.168.1.1"))
        self.assertTrue(validate_ip("2001:db8::1"))
        self.assertTrue(validate_ip_or_hostname("localhost"))

    def test_normalization_and_version_detection(self):
        self.assertEqual(get_ip_version("10.0.0.1"), 4)
        self.assertEqual(get_ip_version("2001:0db8::0001"), 6)
        self.assertIsNone(get_ip_version("not-an-ip"))
        self.assertTrue(is_ipv4("127.0.0.1"))
        self.assertTrue(is_ipv6("::1"))
        self.assertEqual(
            normalize_ip_address("2001:0db8:0000:0000:0000:0000:0000:0001"),
            "2001:db8::1"
        )
        self.assertEqual(normalize_ip_address("fe80:0000::0001%14"), "fe80::1%14")

    def test_scope_id_and_link_local_handling(self):
        parsed = parse_ip_address("fe80::1%12")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.version, 6)
        self.assertEqual(parsed.scope_id, "12")
        self.assertTrue(parsed.is_link_local)
        self.assertTrue(is_link_local("fe80::1%12"))
        self.assertTrue(is_private_ip("fe80::1%12"))
        self.assertTrue(is_private_ip("fd00::1"))

        sockaddr = build_sockaddr("fe80::1%12", 5000)
        self.assertEqual(sockaddr, ("fe80::1", 5000, 0, 12))

    def test_format_and_parse_ip_port(self):
        self.assertEqual(format_ip_port("192.168.1.1", 5000), "192.168.1.1:5000")
        self.assertEqual(format_ip_port("2001:db8::1", 5000), "[2001:db8::1]:5000")
        self.assertEqual(parse_ip_port("192.168.1.1:5000"), ("192.168.1.1", 5000))
        self.assertEqual(parse_ip_port("[2001:db8::1]:5000"), ("2001:db8::1", 5000))
        self.assertEqual(parse_ip_port("[fe80::1%12]:5000"), ("fe80::1%12", 5000))
        self.assertIsNone(parse_ip_port("2001:db8::1:5000"))

    def test_subnet_and_range_dual_stack(self):
        self.assertTrue(validate_subnet("2001:db8::/64"))
        self.assertTrue(validate_ip_range("2001:db8::1", "2001:db8::5"))
        self.assertFalse(validate_ip_range("192.168.1.1", "2001:db8::1"))
        # Safety guard: must refuse enumerating huge IPv6 /64 subnet
        self.assertEqual(get_ip_range("2001:db8::/64"), [])

    def test_dns_resolution(self):
        records = resolve_dns_records("localhost")
        self.assertTrue(len(records['all']) > 0)
        v4_cands = resolve_socket_addresses("127.0.0.1", 80, ip_version="ipv4")
        self.assertEqual(v4_cands[0][0], socket.AF_INET)
        if socket.has_ipv6:
            v6_cands = resolve_socket_addresses("::1", 80, ip_version="ipv6")
            self.assertEqual(v6_cands[0][0], socket.AF_INET6)
        with self.assertRaises(socket.gaierror):
            resolve_socket_addresses("::1", 80, ip_version="ipv4")


class TestDualStackDatabaseMigration(unittest.TestCase):
    """Test safe SQLite migration and multi-address device_addresses table."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "legacy.db")
        DatabaseManager._instance = None

    def tearDown(self):
        DatabaseManager._instance = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_legacy_migration_preserves_data(self):
        # Create a legacy Phase-01 devices table without ip_version/device_addresses
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip_address TEXT NOT NULL UNIQUE,
                hostname TEXT DEFAULT '',
                mac_address TEXT DEFAULT '',
                status TEXT DEFAULT 'UNKNOWN',
                response_time REAL,
                last_seen TEXT,
                first_discovered TEXT DEFAULT (datetime('now', 'localtime')),
                notes TEXT DEFAULT ''
            )
        """)
        conn.execute(
            "INSERT INTO devices (ip_address, hostname, status) VALUES ('192.168.1.50', 'legacy-pc', 'ONLINE')"
        )
        conn.commit()
        conn.close()

        # Initialize DatabaseManager -> must migrate safely without losing legacy-pc
        db = DatabaseManager(self.db_path)
        try:
            svc = DeviceService(db)
            legacy = svc.get_device("192.168.1.50")
            self.assertIsNotNone(legacy)
            self.assertEqual(legacy.hostname, "legacy-pc")
            self.assertEqual(legacy.ip_version, 4)

            # Save an IPv6 device
            svc.save_device(Device(
                ip_address="2001:db8::42",
                ip_version=6,
                hostname="ipv6-node",
                status="ONLINE",
                discovery_method="NDP + ICMPv6",
            ))
            stats = svc.get_statistics()
            self.assertEqual(stats['ipv4'], 1)
            self.assertEqual(stats['ipv6'], 1)
            v6_dev = svc.get_device("2001:db8::42")
            self.assertIsNotNone(v6_dev)
            self.assertEqual(v6_dev.discovery_method, "NDP + ICMPv6")
            addrs = svc.get_device_addresses(v6_dev.id)
            self.assertEqual(len(addrs), 1)
            self.assertEqual(addrs[0].ip_version, 6)
        finally:
            db.close()


@unittest.skipUnless(socket.has_ipv6, "IPv6 not supported by OS/Python")
class TestDualStackNetworkingLive(unittest.TestCase):
    """Task 02.02, 02.03, 02.04: Live IPv4 + IPv6 TCP, UDP, Chat, File Transfer, Ping, Scanner."""

    def test_tcp_ipv6_client_server(self):
        port = _free_port(socket.AF_INET6, socket.SOCK_STREAM)
        server = TCPServer()
        server.configure(port=port, host="::1", ip_version="ipv6")
        received = []
        server.message_received.connect(lambda addr, msg: received.append((addr, msg)))
        server.start()
        time.sleep(0.3)

        client = TCPClient()
        client.configure("::1", port, ip_version="ipv6")
        connected = []
        client.connected.connect(lambda addr: connected.append(addr))
        client.start()
        for _ in range(20):
            _app.processEvents()
            if connected:
                break
            time.sleep(0.05)

        self.assertTrue(len(connected) > 0, "TCP IPv6 client failed to connect")
        self.assertTrue(client.send_message("hello-ipv6"))
        for _ in range(20):
            _app.processEvents()
            if received:
                break
            time.sleep(0.05)

        client.disconnect_from_server()
        server.stop()
        client.wait(2000)
        server.wait(2000)
        self.assertEqual(received[0][1], "hello-ipv6")

    def test_udp_ipv6_send_receive(self):
        port = _free_port(socket.AF_INET6, socket.SOCK_DGRAM)
        udp = UDPManager()
        udp.configure(port=port, host="::1", ip_version="ipv6")
        received = []
        udp.message_received.connect(lambda sender, msg: received.append((sender, msg)))
        udp.start()
        time.sleep(0.3)

        self.assertTrue(udp.send_message("::1", port, "udp-v6-ping", ip_version="ipv6"))
        for _ in range(20):
            _app.processEvents()
            if received:
                break
            time.sleep(0.05)

        udp.stop()
        udp.wait(2000)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][1], "udp-v6-ping")

    def test_lan_chat_ipv6(self):
        port = _free_port(socket.AF_INET6, socket.SOCK_STREAM)
        srv = LANChatServer()
        srv.configure(port=port, host="::1", ip_version="ipv6")
        msgs = []
        srv.chat_message.connect(lambda u, m, ip, ts: msgs.append((u, m)))
        srv.start()
        time.sleep(0.3)

        cli = LANChatClient()
        cli.configure("::1", port, "v6tester", ip_version="ipv6")
        joined = []
        cli.connected.connect(lambda: joined.append(True))
        cli.start()
        for _ in range(20):
            _app.processEvents()
            if joined:
                break
            time.sleep(0.05)

        self.assertTrue(joined)
        self.assertTrue(cli.send_chat_message("chat over ipv6"))
        for _ in range(20):
            _app.processEvents()
            if msgs:
                break
            time.sleep(0.05)

        cli.disconnect_chat()
        srv.stop()
        cli.wait(2000)
        srv.wait(2000)
        self.assertEqual(msgs[0], ("v6tester", "chat over ipv6"))

    def test_file_transfer_ipv6(self):
        temp_dir = tempfile.mkdtemp()
        try:
            src_file = os.path.join(temp_dir, "v6_payload.txt")
            save_dir = os.path.join(temp_dir, "recv")
            os.makedirs(save_dir, exist_ok=True)
            with open(src_file, "w", encoding="utf-8") as f:
                f.write("Dual-Stack IPv6 File Transfer Test")

            port = _free_port(socket.AF_INET6, socket.SOCK_STREAM)
            fsrv = FileTransferServer()
            fsrv.configure(port=port, save_dir=save_dir, host="::1", ip_version="ipv6")
            done = []
            fsrv.transfer_complete.connect(lambda fn, p: done.append((fn, p)))
            fsrv.start()
            time.sleep(0.3)

            fcli = FileTransferClient()
            fcli.configure("::1", port, src_file, ip_version="ipv6")
            sent = []
            fcli.transfer_complete.connect(lambda fn: sent.append(fn))
            fcli.start()
            for _ in range(40):
                _app.processEvents()
                if done and sent:
                    break
                time.sleep(0.05)

            fsrv.stop()
            fcli.wait(2000)
            fsrv.wait(2000)
            self.assertEqual(sent, ["v6_payload.txt"])
            self.assertEqual(len(done), 1)
            with open(done[0][1], "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "Dual-Stack IPv6 File Transfer Test")
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_ping_and_tcp_probe_dual_stack(self):
        r4 = ping_detailed("127.0.0.1", timeout=1.0, count=1, ip_version="ipv4")
        self.assertTrue(r4.reachable)
        self.assertEqual(r4.ip_version, 4)

        r6 = ping_detailed("::1", timeout=1.0, count=1, ip_version="ipv6")
        self.assertTrue(r6.reachable)
        self.assertEqual(r6.ip_version, 6)

        # Port probe against an open IPv6 socket
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as srv_sock:
            srv_sock.bind(("::1", 0))
            srv_sock.listen(1)
            open_port = srv_sock.getsockname()[1]
            status, latency, resolved_ip, ver, _ = tcp_probe(
                "::1", open_port, timeout=1.5, ip_version="ipv6"
            )
            self.assertEqual(status, "OPEN")
            self.assertEqual(ver, 6)
            self.assertIsNotNone(latency)

        # Port probe against unused port on ::1 (CLOSED or FILTERED on Windows)
        closed_port = _free_port(socket.AF_INET6, socket.SOCK_STREAM)
        status, _, _, ver, _ = tcp_probe("::1", closed_port, timeout=2.5, ip_version="ipv6")
        self.assertIn(status, ("CLOSED", "FILTERED"))
        self.assertEqual(ver, 6)

    def test_scanner_single_dual_stack_loopback(self):
        scanner = LANScanner()
        scanner.configure(ip_list=["127.0.0.1", "::1"], timeout=1.0, thread_count=2)
        results = []
        scanner.scan_complete.connect(lambda devs: results.extend(devs))
        scanner.start()
        scanner.wait(5000)
        _app.processEvents()
        ips = {d.ip_address for d in results}
        self.assertIn("127.0.0.1", ips)
        self.assertIn("::1", ips)

    def test_utilities_page_instantiation(self):
        page = UtilitiesPage()
        page.refresh()
        self.assertGreater(page._iface_table.rowCount(), 0)


if __name__ == "__main__":
    unittest.main()
