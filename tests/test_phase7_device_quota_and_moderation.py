"""Tests for Phase 07: Per-Device MB Quota Allocation & Chat Inappropriate Speech Moderation."""

import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication(sys.argv)

from database.database import DatabaseManager
from database.models import Device
from database.repository import DeviceRepository
from network.socket_manager import (
    FileTransferClient,
    FileTransferServer,
    LANChatClient,
    LANChatServer,
)
from services.chat_moderation_service import ChatModerationService
from services.connection_service import ConnectionService
from services.device_resource_service import DeviceResourceService
from services.device_service import DeviceService
from services.member_service import MemberService
from services.monitoring_service import MonitoringService
from ui.connections_page import ConnectionsPage
from ui.devices_page import DevicesPage
from ui.dialogs.device_details_dialog import DeviceDetailsDialog


class TestDeviceResourceAllocationService(unittest.TestCase):
    """Unit tests for DeviceResourceService (per-device MB quota & permissions)."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(os.path.join(self.tmp_dir.name, "quota.db"))
        self.svc = DeviceResourceService(self.db)
        self.members = MemberService(self.db)
        self.dev_repo = DeviceRepository(self.db)

        self.admin = self.members.get_member_by_username("admin")
        ok, _msg, self.std_user = self.members.register_member("stduser", "Standard User", "pass123")
        self.assertTrue(ok)

        dev_id = self.dev_repo.upsert(
            Device(
                ip_address="192.168.10.50",
                ip_version=4,
                hostname="workstation-50",
                mac_address="AA:BB:CC:11:22:33",
                status="ONLINE",
            )
        )
        self.device = self.dev_repo.get_by_id(dev_id)

    def tearDown(self):
        self.db.close()
        self.tmp_dir.cleanup()

    def test_default_unallocated_device_is_allowed(self):
        ok, _msg, bw = self.svc.validate_device_transfer("192.168.10.99", 50 * 1024 * 1024)
        self.assertTrue(ok)
        self.assertEqual(bw, 0)
        self.assertTrue(self.svc.validate_device_chat("192.168.10.99")[0])
        self.assertTrue(self.svc.validate_device_protocol("192.168.10.99", "TCP")[0])
        self.assertTrue(self.svc.validate_device_protocol("192.168.10.99", "UDP")[0])

    def test_allocate_resources_rbac_and_persistence(self):
        # Standard user lacks admin.resource.manage
        denied, msg = self.svc.allocate_resources(
            actor_name=self.std_user.username,
            actor_member_id=self.std_user.id,
            device_id=self.device.id,
            ip_address=self.device.ip_address,
            allocated_quota_mb=10.0,
        )
        self.assertFalse(denied)
        self.assertIn("denied", msg.lower())

        # Admin can allocate MB quota and granular permissions
        ok, _msg = self.svc.allocate_resources(
            actor_name=self.admin.username,
            actor_member_id=self.admin.id,
            device_id=self.device.id,
            ip_address=self.device.ip_address,
            mac_address=self.device.mac_address,
            allocated_quota_mb=2.0,
            max_file_size_mb=1.5,
            max_bandwidth_kbps=512,
            max_connections=3,
            allow_chat=False,
            allow_file_send=True,
            allow_file_receive=False,
            allow_tcp=True,
            allow_udp=False,
        )
        self.assertTrue(ok)

        rec = self.svc.get_allocation(device_id=self.device.id)
        self.assertIsNotNone(rec)
        self.assertAlmostEqual(rec["allocated_quota_mb"], 2.0)
        self.assertAlmostEqual(rec["max_file_size_mb"], 1.5)
        self.assertEqual(rec["max_bandwidth_kbps"], 512)
        self.assertFalse(bool(rec["allow_chat"]))
        self.assertFalse(bool(rec["allow_udp"]))
        self.assertTrue(bool(rec["allow_tcp"]))

    def test_quota_tracking_validation_and_reset(self):
        ok, _ = self.svc.allocate_resources(
            actor_name=self.admin.username,
            actor_member_id=self.admin.id,
            device_id=self.device.id,
            ip_address=self.device.ip_address,
            allocated_quota_mb=1.0,  # 1 MiB
            max_file_size_mb=0.75,   # 768 KiB
            max_bandwidth_kbps=256,
            allow_chat=False,
            allow_udp=False,
        )
        self.assertTrue(ok)

        # Single file exceeding max_file_size_mb rejected
        ok_size, msg_size, _bw = self.svc.validate_device_transfer(
            self.device.ip_address, int(0.9 * 1024 * 1024)
        )
        self.assertFalse(ok_size)
        self.assertIn("limit", msg_size.lower())

        # 600 KiB transfer allowed and returns device bandwidth limit (256 KB/s -> 256,000 B/s)
        ok_t1, _m1, bw1 = self.svc.validate_device_transfer(
            self.device.ip_address, 600 * 1024
        )
        self.assertTrue(ok_t1)
        self.assertEqual(bw1, 256000)
        self.svc.record_device_usage(self.device.ip_address, 600 * 1024)

        # Next 500 KiB transfer pushes cumulative > 1 MiB -> rejected
        ok_t2, msg_t2, _bw2 = self.svc.validate_device_transfer(
            self.device.ip_address, 500 * 1024
        )
        self.assertFalse(ok_t2)
        self.assertIn("quota", msg_t2.lower())

        # Permissions check
        chat_ok, _ = self.svc.validate_device_chat(self.device.ip_address)
        self.assertFalse(chat_ok)
        udp_ok, _ = self.svc.validate_device_protocol(self.device.ip_address, "UDP")
        self.assertFalse(udp_ok)
        tcp_ok, _ = self.svc.validate_device_protocol(self.device.ip_address, "TCP")
        self.assertTrue(tcp_ok)

        # Reset usage restores remaining quota
        rst_ok, _ = self.svc.reset_device_usage(
            self.admin.username, self.admin.id, self.device.id
        )
        self.assertTrue(rst_ok)
        rec = self.svc.get_allocation(device_id=self.device.id)
        self.assertEqual(rec["used_bytes"], 0)
        ok_after, _m_after, _bw_after = self.svc.validate_device_transfer(
            self.device.ip_address, 500 * 1024
        )
        self.assertTrue(ok_after)


class TestFileTransferDeviceQuotaEnforcement(unittest.TestCase):
    """Loopback FileTransferServer integration test for device MB quota enforcement."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(os.path.join(self.tmp_dir.name, "ft_quota.db"))
        self.recv_dir = os.path.join(self.tmp_dir.name, "recv")
        os.makedirs(self.recv_dir, exist_ok=True)
        self.members = MemberService(self.db)
        self.admin = self.members.get_member_by_username("admin")
        self.dev_svc = DeviceResourceService(self.db)
        dev_id = DeviceRepository(self.db).upsert(
            Device(ip_address="127.0.0.1", ip_version=4, hostname="localhost", status="ONLINE")
        )
        # Allocate 0.10 MB (~102,400 bytes) to 127.0.0.1
        ok, _ = self.dev_svc.allocate_resources(
            actor_name=self.admin.username,
            actor_member_id=self.admin.id,
            device_id=dev_id,
            ip_address="127.0.0.1",
            allocated_quota_mb=0.10,
            allow_file_receive=True,
        )
        self.assertTrue(ok)

    def tearDown(self):
        self.db.close()
        self.tmp_dir.cleanup()

    def test_server_accepts_within_quota_and_rejects_over_quota(self):
        server = FileTransferServer()
        server.attach_services(self.db)
        server.configure(port=0, save_dir=self.recv_dir, host="127.0.0.1", ip_version="ipv4")

        ready_ports = []
        completed = []
        server.server_ready.connect(ready_ports.append)
        server.transfer_complete.connect(lambda fn, p: completed.append((fn, p)))
        server.start()

        deadline = time.time() + 5.0
        while not ready_ports and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.03)
        self.assertTrue(ready_ports)
        port = ready_ports[0]

        # 1st file: 60 KiB -> passes (< 102.4 KiB)
        f1 = os.path.join(self.tmp_dir.name, "chunk1.bin")
        with open(f1, "wb") as fp:
            fp.write(b"A" * (60 * 1024))

        c1 = FileTransferClient()
        c1.configure("127.0.0.1", port, f1, sender_username="admin", ip_version="ipv4")
        c1.start()

        deadline = time.time() + 5.0
        while not completed and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.03)
        c1.wait(2000)
        self.assertEqual(len(completed), 1)

        rec = self.dev_svc.get_allocation(ip_address="127.0.0.1")
        self.assertGreaterEqual(rec["used_bytes"], 60 * 1024)

        # 2nd file: 60 KiB -> exceeds remaining ~42.4 KiB -> rejected by server
        f2 = os.path.join(self.tmp_dir.name, "chunk2.bin")
        with open(f2, "wb") as fp:
            fp.write(b"B" * (60 * 1024))

        c2 = FileTransferClient()
        c2_errs = []
        c2.transfer_error.connect(c2_errs.append)
        c2.configure("127.0.0.1", port, f2, sender_username="admin", ip_version="ipv4")
        c2.start()

        deadline = time.time() + 5.0
        while not c2_errs and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.03)
        c2.wait(2000)
        self.assertTrue(c2_errs)
        self.assertIn("rejected", c2_errs[0].lower())
        self.assertIn("quota", c2_errs[0].lower())

        server.stop()
        server.wait(2000)


class TestChatModerationAndAutoMod(unittest.TestCase):
    """Tests for ChatModerationService inappropriate speech moderation & LANChatServer enforcement."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(os.path.join(self.tmp_dir.name, "chat_mod.db"))
        self.members = MemberService(self.db)
        self.mod = ChatModerationService(self.db)
        self.admin = self.members.get_member_by_username("admin")
        ok1, _m1, self.user_bad = self.members.register_member("baduser", "Bad User", "secret123")
        ok2, _m2, self.user_norm = self.members.register_member("normuser", "Normal User", "secret123")
        self.assertTrue(ok1 and ok2)

    def tearDown(self):
        self.db.close()
        self.tmp_dir.cleanup()

    def test_speech_filter_check_and_rbac_actions(self):
        # Clean messages pass
        clean_ok, hit = self.mod.check_message_content("Hello team, server is online.")
        self.assertTrue(clean_ok)
        self.assertIsNone(hit)

        # Forbidden word triggers detection
        bad_ok, hit2 = self.mod.check_message_content("Stop talking asshole!")
        self.assertFalse(bad_ok)
        self.assertEqual(hit2, "asshole")

        # Non-admin user cannot configure words or moderate users
        ok_cfg, _ = self.mod.set_forbidden_words(
            self.user_norm.username, ["spamword"], actor_member_id=self.user_norm.id
        )
        self.assertFalse(ok_cfg)
        ok_mod_deny, _ = self.mod.moderate_inappropriate_speech(
            self.user_norm.username,
            "baduser",
            "MUTE",
            actor_member_id=self.user_norm.id,
        )
        self.assertFalse(ok_mod_deny)

        # Primary admin cannot be muted/blocked/deleted
        ok_prot, msg_prot = self.mod.moderate_inappropriate_speech(
            self.admin.username, "admin", "BLOCK", actor_member_id=self.admin.id
        )
        self.assertFalse(ok_prot)
        self.assertIn("primary", msg_prot.lower())

        # Admin MUTE -> BLOCK -> DELETE baduser
        ok_mute, _ = self.mod.moderate_inappropriate_speech(
            self.admin.username,
            "baduser",
            "MUTE",
            reason="Profanity",
            message_snippet="asshole",
            actor_member_id=self.admin.id,
        )
        self.assertTrue(ok_mute)
        self.assertFalse(self.mod.is_chat_allowed(self.user_bad.id)[0])

        ok_blk, _ = self.mod.moderate_inappropriate_speech(
            self.admin.username,
            "baduser",
            "BLOCK",
            reason="Repeated profanity",
            actor_member_id=self.admin.id,
        )
        self.assertTrue(ok_blk)
        self.assertTrue(self.mod.block_repo.is_member_blocked(self.user_bad.id))
        self.assertEqual(self.members.get_member(self.user_bad.id).status, "BLOCKED")

        ok_del, _ = self.mod.moderate_inappropriate_speech(
            self.admin.username,
            "baduser",
            "DELETE",
            reason="Severe violation",
            actor_member_id=self.admin.id,
        )
        self.assertTrue(ok_del)
        self.assertIsNone(self.members.get_member_by_username("baduser"))

    def test_lan_chat_server_auto_moderation_blocks_bad_speech(self):
        self.mod.set_auto_mod_action(
            self.admin.username, "BLOCK", actor_member_id=self.admin.id
        )

        srv = LANChatServer()
        srv.attach_services(self.db)
        srv.configure(port=0, host="127.0.0.1", ip_version="ipv4")

        ports = []
        srv_msgs = []
        srv.server_started.connect(ports.append)
        srv.chat_message.connect(lambda u, m, ip, t: srv_msgs.append((u, m)))
        srv.start()

        cli = LANChatClient()
        try:
            deadline = time.time() + 5.0
            while not ports and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertTrue(ports)

            cli_users = []
            cli_errs = []
            cli.users_updated.connect(cli_users.append)
            cli.chat_error.connect(cli_errs.append)
            cli.configure("127.0.0.1", ports[0], "baduser", ip_version="ipv4")
            cli.start()

            deadline = time.time() + 5.0
            while not cli_users and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)

            # Clean message is broadcast
            cli.send_chat_message("hello team")
            deadline = time.time() + 3.0
            while not srv_msgs and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertEqual(len(srv_msgs), 1)
            self.assertEqual(srv_msgs[0][1], "hello team")

            # Forbidden message is rejected & triggers AUTO=BLOCK
            cli.send_chat_message("you are an asshole")
            deadline = time.time() + 5.0
            while not cli_errs and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)

            self.assertTrue(cli_errs)
            self.assertIn("inappropriate", cli_errs[0].lower())
            self.assertEqual(len(srv_msgs), 1)  # bad message was never broadcast
            deadline = time.time() + 2.0
            while not self.mod.block_repo.is_member_blocked(self.user_bad.id) and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertTrue(self.mod.block_repo.is_member_blocked(self.user_bad.id))
            self.assertEqual(self.members.get_member(self.user_bad.id).status, "BLOCKED")
        finally:
            cli.disconnect_chat()
            cli.wait(2000)
            srv.stop()
            srv.wait(2000)


class TestPhase07UIComponents(unittest.TestCase):
    """Smoke tests for Phase 07 UI controls in DeviceDetailsDialog, DevicesPage, and ConnectionsPage."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(os.path.join(self.tmp_dir.name, "ui_p7.db"))
        self.members = MemberService(self.db)
        self.admin = self.members.get_member_by_username("admin")
        dev_id = DeviceRepository(self.db).upsert(
            Device(ip_address="192.168.1.44", ip_version=4, hostname="pc-44", status="ONLINE")
        )
        self.device = DeviceRepository(self.db).get_by_id(dev_id)

    def tearDown(self):
        self.db.close()
        self.tmp_dir.cleanup()

    def test_device_details_resource_allocation_tab_and_page_buttons(self):
        dlg = DeviceDetailsDialog(
            self.device,
            self.db,
            can_edit=True,
            initial_tab=5,
            actor_name=self.admin.username,
            actor_member_id=self.admin.id,
        )
        self.assertEqual(dlg._tabs.count(), 6)
        self.assertEqual(dlg._tabs.currentIndex(), 5)
        self.assertEqual(dlg._tabs.tabText(5), "Resource Allocation")

        dlg._quota_mb_spin.setValue(250.0)
        dlg._chk_dev_udp.setChecked(False)
        with (
            patch("ui.dialogs.device_details_dialog.QMessageBox.information"),
            patch("ui.dialogs.device_details_dialog.QMessageBox.warning"),
        ):
            dlg._save_allocation()
        dlg.close()

        saved = DeviceResourceService(self.db).get_allocation(device_id=self.device.id)
        self.assertIsNotNone(saved)
        self.assertAlmostEqual(saved["allocated_quota_mb"], 250.0)
        self.assertFalse(bool(saved["allow_udp"]))

        dev_page = DevicesPage(DeviceService(self.db), self.db)
        self.assertTrue(hasattr(dev_page, "_alloc_btn"))
        dev_page.close()

        conn_page = ConnectionsPage(
            ConnectionService(self.db), MonitoringService(self.db), db=self.db
        )
        conn_page.set_current_user(self.admin)
        self.assertTrue(hasattr(conn_page, "_chat_mute_btn"))
        self.assertTrue(hasattr(conn_page, "_chat_block_btn"))
        self.assertTrue(hasattr(conn_page, "_chat_delete_btn"))
        self.assertTrue(hasattr(conn_page, "_chat_filter_btn"))
        self.assertTrue(conn_page._chat_mute_btn.isEnabled())
        self.assertTrue(conn_page._chat_block_btn.isEnabled())
        self.assertTrue(conn_page._chat_delete_btn.isEnabled())
        self.assertTrue(conn_page._chat_filter_btn.isEnabled())
        conn_page.cleanup()
        conn_page.close()


if __name__ == "__main__":
    unittest.main()
