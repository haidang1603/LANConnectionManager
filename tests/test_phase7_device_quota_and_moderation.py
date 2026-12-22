"""Tests for Phase 07: Per-Device MB Quota Allocation & Chat Inappropriate Speech Moderation."""

import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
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
        # Default (unauthenticated) must be denied
        self.assertFalse(dev_page._alloc_btn.isEnabled())
        self.assertTrue(dev_page._alloc_btn.isHidden())
        self.assertFalse(dev_page._block_btn.isEnabled())
        self.assertTrue(dev_page._block_btn.isHidden())

        # Standard user (Member, role_id=2) must NOT have resource allocation or block controls
        ok_u, _m_u, std_member = self.members.register_member("stdcheck", "Std Check", "pass123")
        self.assertTrue(ok_u)
        dev_page.set_current_user(std_member)
        self.assertFalse(dev_page._alloc_btn.isEnabled())
        self.assertTrue(dev_page._alloc_btn.isHidden())
        self.assertFalse(dev_page._block_btn.isEnabled())
        self.assertTrue(dev_page._block_btn.isHidden())

        # DeviceDetailsDialog default must be read-only (no silent "admin" fallback)
        ro_dlg = DeviceDetailsDialog(self.device, self.db)
        self.assertFalse(ro_dlg._can_edit)
        self.assertFalse(ro_dlg._can_allocate)
        self.assertFalse(ro_dlg._quota_mb_spin.isEnabled())
        self.assertFalse(ro_dlg._reset_usage_btn.isEnabled())
        self.assertFalse(hasattr(ro_dlg, "_save_alloc_btn"))
        ro_dlg.close()

        # Network Manager (role_id=3) can manage/block devices but cannot allocate quotas
        ok_nm, _m_nm, netmgr = self.members.register_member("netmgr1", "Net Mgr", "pass123", role_id=3)
        self.assertTrue(ok_nm)
        dev_page.set_current_user(netmgr)
        self.assertTrue(dev_page._block_btn.isEnabled())
        self.assertFalse(dev_page._block_btn.isHidden())
        self.assertFalse(dev_page._alloc_btn.isEnabled())
        self.assertTrue(dev_page._alloc_btn.isHidden())
        nm_ok, _nm_msg = DeviceResourceService(self.db).allocate_resources(
            actor_name=netmgr.username,
            actor_member_id=netmgr.id,
            device_id=self.device.id,
            ip_address=self.device.ip_address,
            allocated_quota_mb=10.0,
        )
        self.assertFalse(nm_ok)

        # Administrator (role_id=1) gets both controls
        dev_page.set_current_user(self.admin)
        self.assertTrue(dev_page._alloc_btn.isEnabled())
        self.assertFalse(dev_page._alloc_btn.isHidden())
        self.assertTrue(dev_page._block_btn.isEnabled())
        self.assertFalse(dev_page._block_btn.isHidden())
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

    def test_connections_page_three_group_navigation_and_persistence(self):
        from app.i18n import get_language_manager
        from ui.themes import get_theme_manager

        lang_mgr = get_language_manager()
        prev_lang = lang_mgr.current_language
        lang_mgr.set_language("en")
        theme_mgr = get_theme_manager()
        prev_theme = theme_mgr.current_theme

        conn_page = ConnectionsPage(
            ConnectionService(self.db), MonitoringService(self.db), db=self.db
        )
        src_file = os.path.join(self.tmp_dir.name, "nav_test.txt")
        recv_dir = os.path.join(self.tmp_dir.name, "nav_recv")
        os.makedirs(recv_dir, exist_ok=True)
        with open(src_file, "w", encoding="utf-8") as fp:
            fp.write("connection-manager-navigation-payload")

        try:
            # 1. Exact hierarchy: 3 level-1 groups + 4 level-2 tabs inside Network Connections
            self.assertEqual(conn_page._group_stack.count(), 3)
            self.assertEqual(conn_page._group_nav.current_key, "network")
            self.assertEqual(conn_page._tabs.count(), 4)
            self.assertEqual(
                [conn_page._tabs.tabText(i) for i in range(4)],
                ["Active", "TCP Server", "TCP Client", "UDP"],
            )

            # 2. Switch across all 3 groups and all 4 sub-tabs, verifying drafts survive
            conn_page._client_msg_input.setText("draft-tcp-msg")
            conn_page._chat_input.setText("draft-chat-msg")
            conn_page.switch_group("chat")
            self.assertIs(conn_page._group_stack.currentWidget(), conn_page._chat_tab)
            conn_page.switch_group("file")
            self.assertIs(conn_page._group_stack.currentWidget(), conn_page._file_tab)
            conn_page.switch_group("network")
            self.assertIs(conn_page._group_stack.currentWidget(), conn_page._network_group_page)
            for idx in range(4):
                conn_page._tabs.setCurrentIndex(idx)
                self.assertEqual(conn_page._tabs.currentIndex(), idx)
            self.assertEqual(conn_page._client_msg_input.text(), "draft-tcp-msg")
            self.assertEqual(conn_page._chat_input.text(), "draft-chat-msg")
            conn_page._client_msg_input.clear()
            conn_page._chat_input.clear()

            # 3. Active Connections refresh
            conn_page._refresh_active()
            self.assertIn("connection(s)", conn_page._active_count_lbl.text())

            # 4. Host All / Stop All starts all 4 services cleanly
            conn_page._server_port.setValue(45200)
            conn_page._udp_port.setValue(45201)
            conn_page._chat_port.setValue(45202)
            conn_page._file_recv_port.setValue(45203)
            conn_page._file_server.configure(port=45203, save_dir=recv_dir, ip_version="ipv4")

            conn_page._toggle_host_all(confirm=False)
            deadline = time.time() + 4.0
            while time.time() < deadline:
                _app.processEvents()
                if (
                    all(conn_page.get_service_statuses().values())
                    and not conn_page._managed_sessions_strip.isHidden()
                    and not conn_page._managed_tcp_srv_btn.isHidden()
                ):
                    break
                time.sleep(0.03)
            self.assertTrue(all(conn_page.get_service_statuses().values()))
            self.assertFalse(conn_page._managed_sessions_strip.isHidden())
            self.assertFalse(conn_page._managed_tcp_srv_btn.isHidden())

            # 5. Live TCP Client connect + switch groups without losing connection + send/receive
            conn_page._client_ip.setText("127.0.0.1")
            conn_page._client_port.setValue(45200)
            conn_page._toggle_tcp_client()
            deadline = time.time() + 3.0
            while not conn_page._tcp_client.is_connected and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertTrue(conn_page._tcp_client.is_connected)

            conn_page.switch_group("chat")
            conn_page.switch_group("file")
            self.assertTrue(conn_page._tcp_client.is_connected)
            conn_page._client_msg_input.setText("hello-tcp")
            conn_page._client_send()
            deadline = time.time() + 3.0
            while "hello-tcp" not in conn_page._server_log.toPlainText() and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertIn("hello-tcp", conn_page._server_log.toPlainText())

            # 6. Live UDP send/receive
            conn_page._udp_target_ip.setText("127.0.0.1")
            conn_page._udp_target_port.setValue(45201)
            conn_page._udp_msg_input.setText("hello-udp")
            conn_page._udp_send()
            deadline = time.time() + 3.0
            while "From " not in conn_page._udp_log.toPlainText() and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertIn("hello-udp", conn_page._udp_log.toPlainText())

            # 7. Live LAN Chat join + message + unread badge when on File Transfer group
            conn_page.switch_group("file")
            conn_page._chat_username.setText("admin")
            conn_page._chat_server_ip.setText("127.0.0.1")
            conn_page._chat_port.setValue(45202)
            conn_page._toggle_chat_client()
            deadline = time.time() + 3.0
            while not conn_page._chat_client.is_connected and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertTrue(conn_page._chat_client.is_connected)

            conn_page._chat_client.send_chat_message("ping-unread-badge")
            deadline = time.time() + 3.0
            while conn_page._chat_unread_count == 0 and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertGreaterEqual(conn_page._chat_unread_count, 1)
            conn_page.switch_group("chat")
            self.assertEqual(conn_page._chat_unread_count, 0)

            # 8. Live File Transfer send & receive (SHA-256 verified)
            conn_page._file_target_ip.setText("127.0.0.1")
            conn_page._file_target_port.setValue(45203)
            conn_page._file_sender_user.setText("admin")
            conn_page._file_path_input.setText(src_file)
            conn_page._send_file()
            deadline = time.time() + 4.0
            while "File received & SHA-256 verified: nav_test.txt" not in conn_page._file_log.toPlainText() and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertIn("File received & SHA-256 verified: nav_test.txt", conn_page._file_log.toPlainText())
            self.assertTrue(os.path.isfile(os.path.join(recv_dir, "nav_test.txt")))

            # 9. Theme switch (Light <-> Dark), Language switch (VI <-> EN), and resize checks
            theme_mgr.set_theme("light", target=conn_page)
            theme_mgr.set_theme("dark", target=conn_page)
            lang_mgr.set_language("vi")
            self.assertEqual(conn_page._tabs.tabText(0), "Đang hoạt động")
            lang_mgr.set_language("en")
            self.assertEqual(conn_page._tabs.tabText(0), "Active")
            for w, h in ((1280, 720), (1366, 768), (1920, 1080)):
                conn_page.resize(w, h)
                _app.processEvents()

            # 10. Clean disconnect TCP/Chat and Stop All
            conn_page._toggle_tcp_client()
            conn_page._toggle_chat_client()
            conn_page._toggle_host_all(confirm=False)
            deadline = time.time() + 4.0
            while time.time() < deadline:
                _app.processEvents()
                if not any(conn_page.get_service_statuses().values()) and not conn_page._tcp_client.is_connected:
                    break
                time.sleep(0.03)
            self.assertFalse(any(conn_page.get_service_statuses().values()))
        finally:
            conn_page.cleanup()
            conn_page.close()
            lang_mgr.set_language(prev_lang)
            theme_mgr.set_theme(prev_theme)

    def test_lan_chat_inline_file_attach_and_cards(self):
        from app.i18n import get_language_manager

        lang_mgr = get_language_manager()
        prev_lang = lang_mgr.current_language
        lang_mgr.set_language("en")

        conn_page = ConnectionsPage(
            ConnectionService(self.db), MonitoringService(self.db), db=self.db
        )
        src_file = os.path.join(self.tmp_dir.name, "chat_inline_doc.txt")
        recv_dir = os.path.join(self.tmp_dir.name, "chat_inline_recv")
        os.makedirs(recv_dir, exist_ok=True)
        with open(src_file, "w", encoding="utf-8") as fp:
            fp.write("zalo-telegram-style-lan-chat-file")

        try:
            # Initially disabled until chat is active
            self.assertFalse(conn_page._chat_attach_btn.isEnabled())

            # Configure ephemeral ports for Chat (45302) and File Receiver (45303)
            conn_page._chat_port.setValue(45302)
            conn_page._file_recv_port.setValue(45303)
            conn_page._file_target_port.setValue(45303)
            conn_page._file_server.configure(port=45303, save_dir=recv_dir, ip_version="ipv4")

            conn_page._toggle_chat_server()
            conn_page._toggle_file_server()
            deadline = time.time() + 4.0
            while time.time() < deadline:
                _app.processEvents()
                if conn_page._chat_server.isRunning() and conn_page._file_server.isRunning() and conn_page._chat_attach_btn.isEnabled():
                    break
                time.sleep(0.03)
            self.assertTrue(conn_page._chat_attach_btn.isEnabled())

            # Join chat as client on loopback -> target auto-resolves to 127.0.0.1
            conn_page._chat_username.setText("admin")
            conn_page._chat_server_ip.setText("127.0.0.1")
            conn_page._toggle_chat_client()
            deadline = time.time() + 3.0
            while not conn_page._chat_client.is_connected and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.03)
            self.assertTrue(conn_page._chat_client.is_connected)
            self.assertEqual(conn_page._resolve_chat_file_target_ip(), "127.0.0.1")

            # Send file directly inside LAN Chat (Zalo/Telegram flow)
            conn_page.switch_group("chat")
            conn_page._send_chat_files([src_file])
            deadline = time.time() + 5.0
            while time.time() < deadline:
                _app.processEvents()
                plain = conn_page._chat_display.toPlainText()
                if (
                    "Sent File (SHA-256 Verified)" in plain
                    and "Received File (SHA-256 Verified)" in plain
                    and "chat_inline_doc.txt" in plain
                ):
                    break
                time.sleep(0.03)

            chat_text = conn_page._chat_display.toPlainText()
            self.assertIn("Sent File (SHA-256 Verified)", chat_text)
            self.assertIn("Received File (SHA-256 Verified)", chat_text)
            self.assertIn("chat_inline_doc.txt", chat_text)
            self.assertTrue(os.path.isfile(os.path.join(recv_dir, "chat_inline_doc.txt")))

            # Muting chat disables attach button too
            conn_page.set_chat_restricted(True, "Muted")
            self.assertFalse(conn_page._chat_attach_btn.isEnabled())
            conn_page.set_chat_restricted(False)
            self.assertTrue(conn_page._chat_attach_btn.isEnabled())

            # EN/VI labels
            lang_mgr.set_language("vi")
            self.assertEqual(conn_page._chat_attach_btn.text(), "Gửi tệp")
            self.assertEqual(conn_page._chat_open_files_btn.text(), "Tệp đã nhận")
            lang_mgr.set_language("en")
            self.assertEqual(conn_page._chat_attach_btn.text(), "Attach")
        finally:
            conn_page.cleanup()
            conn_page.close()
            lang_mgr.set_language(prev_lang)

    def test_socket_services_attached_and_device_quotas_enforced(self):
        from network.socket_manager import TCPClient, TCPServer, UDPManager

        conn_page = ConnectionsPage(
            ConnectionService(self.db), MonitoringService(self.db), db=self.db
        )
        try:
            self.assertIsNotNone(conn_page._tcp_server._device_resource_service)
            self.assertIsNotNone(conn_page._tcp_client._device_resource_service)
            self.assertIsNotNone(conn_page._tcp_client._permission_service)
            self.assertIsNotNone(conn_page._tcp_client._conn_limit_service)
            self.assertIsNotNone(conn_page._udp_manager._device_resource_service)
            self.assertIsNotNone(conn_page._udp_manager._permission_service)
            self.assertIsNotNone(conn_page._chat_server._device_resource_service)
            self.assertIsNotNone(conn_page._file_server._device_resource_service)

            conn_page.set_current_user(self.admin)
            self.assertEqual(conn_page._tcp_client._user_id, self.admin.id)
            self.assertEqual(conn_page._tcp_client._username, self.admin.username)
            self.assertEqual(conn_page._udp_manager._user_id, self.admin.id)
            self.assertEqual(conn_page._file_sender_user.text(), self.admin.username)
        finally:
            conn_page.cleanup()
            conn_page.close()

        # Restrict loopback device: disallow TCP, UDP, RECEIVE, and cap connections at 1
        drs = DeviceResourceService(self.db)
        ok, msg = drs.allocate_resources(
            actor_name=self.admin.username,
            actor_member_id=self.admin.id,
            device_id=self.device.id,
            ip_address="127.0.0.1",
            allow_tcp=False,
            allow_udp=False,
            allow_file_receive=False,
            max_connections=1,
        )
        self.assertTrue(ok, msg)

        ok_rx, _rx_msg, _rx_bw = drs.validate_device_transfer("127.0.0.1", 10, direction="RECEIVE")
        self.assertFalse(ok_rx)
        ok_conn, _ = drs.validate_device_connection("127.0.0.1", 1)
        self.assertFalse(ok_conn)
        ok_tcp, _ = drs.validate_device_protocol("127.0.0.1", "TCP")
        self.assertFalse(ok_tcp)
        ok_udp, _ = drs.validate_device_protocol("127.0.0.1", "UDP")
        self.assertFalse(ok_udp)

        # TCPClient & UDPManager block disallowed protocol immediately
        client = TCPClient()
        client.attach_services(self.db, device_resource_service=drs)
        errors: list[str] = []
        client.connection_error.connect(errors.append)
        client.configure("127.0.0.1", 45400, ip_version="ipv4")
        client.run()
        self.assertTrue(any("TCP" in e or "denied" in e.lower() for e in errors))

        udp = UDPManager()
        udp.attach_services(self.db, device_resource_service=drs)
        udp_errors: list[str] = []
        udp.udp_error.connect(udp_errors.append)
        udp.configure(45401, ip_version="ipv4")
        self.assertFalse(udp.send_message("127.0.0.1", 45402, "blocked"))
        self.assertTrue(any("UDP" in e or "denied" in e.lower() for e in udp_errors))

        # TCPServer rejects connection from disallowed device
        srv = TCPServer()
        srv.attach_services(self.db, device_resource_service=drs)
        srv_errors: list[str] = []
        srv.server_error.connect(srv_errors.append)
        srv.configure(port=45403, host="127.0.0.1", ip_version="ipv4")
        srv.start()
        deadline = time.time() + 2.0
        while not srv.is_running and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.02)
        try:
            self.assertTrue(srv.is_running)
            import socket
            with socket.create_connection(("127.0.0.1", 45403), timeout=1.0) as s:
                s.settimeout(1.0)
                try:
                    data = s.recv(128)
                except OSError:
                    data = b""
                self.assertEqual(data, b"")
            deadline = time.time() + 1.5
            while not srv_errors and time.time() < deadline:
                _app.processEvents()
                time.sleep(0.02)
            self.assertTrue(any("rejected" in e.lower() or "tcp" in e.lower() for e in srv_errors))
        finally:
            srv.stop()
            srv.wait(2000)

    def test_scanner_stop_exits_promptly_and_chat_clickable_broadcast_and_dialog_i18n(self):
        from PySide6.QtWidgets import QListWidgetItem, QTextBrowser
        from app.i18n import get_language_manager
        from network.scanner import LANScanner

        # 1. Scanner stop exits promptly mid-scan without hanging on executor.__exit__
        scanner = LANScanner()
        scanner.configure(
            ip_list=[f"192.0.2.{i}" for i in range(1, 201)],
            timeout=2.0,
            thread_count=20,
            include_ndp=False,
        )
        scanner.start()
        time.sleep(0.15)
        t0 = time.monotonic()
        scanner.stop()
        finished = scanner.wait(2500)
        self.assertTrue(finished, "LANScanner did not stop within 2.5s")
        self.assertLess(time.monotonic() - t0, 2.5)

        # 2. LAN Chat uses QTextBrowser with clickable file link + multi-peer broadcast queue
        lang_mgr = get_language_manager()
        prev_lang = lang_mgr.current_language
        lang_mgr.set_language("en")
        conn_page = ConnectionsPage(
            ConnectionService(self.db), MonitoringService(self.db), db=self.db
        )
        src_file = os.path.join(self.tmp_dir.name, "broadcast.txt")
        with open(src_file, "w", encoding="utf-8") as fp:
            fp.write("broadcast-payload")
        try:
            self.assertIsInstance(conn_page._chat_display, QTextBrowser)
            conn_page._append_chat_file_card(
                "Received File", "broadcast.txt", "(17 B)", "#22C55E", local_path=src_file
            )
            self.assertIn("[Open File]", conn_page._chat_display.toHtml())
            self.assertIn("file://", conn_page._chat_display.toHtml())

            # Populate two online peers and verify multi-peer job queue
            for uname, ip in (("peerA", "127.0.0.1"), ("peerB", "10.0.0.2")):
                it = QListWidgetItem(f"[ONLINE] {uname} ({ip})")
                it.setData(Qt.ItemDataRole.UserRole, uname)
                it.setData(Qt.ItemDataRole.UserRole + 1, ip)
                conn_page._chat_users_list.addItem(it)

            conn_page._chat_send_all_chk.setChecked(True)
            with patch.object(conn_page._chat_server, "isRunning", return_value=True), \
                 patch.object(conn_page, "_start_next_queued_transfer"):
                conn_page._send_chat_files([src_file])
            self.assertEqual(len(conn_page._file_queue_jobs), 2)
            self.assertEqual(conn_page.active_transfer_count(), 2)
            self.assertEqual(conn_page._transfer_table.rowCount(), 2)
            conn_page._cancel_transfer()
            self.assertEqual(len(conn_page._file_queue_jobs), 0)

            # 3. DeviceDetailsDialog EN/VI live retranslation
            dlg = DeviceDetailsDialog(self.device, self.db, can_edit=True)
            try:
                lang_mgr.set_language("vi")
                self.assertEqual(dlg._tabs.tabText(0), "Tổng quan")
                self.assertEqual(dlg._tabs.tabText(5), "Cấp phát tài nguyên")
                self.assertEqual(dlg._chk_dev_tcp.text(), "Cho phép TCP")
                lang_mgr.set_language("en")
                self.assertEqual(dlg._tabs.tabText(0), "Overview")
                self.assertEqual(dlg._tabs.tabText(5), "Resource Allocation")
                self.assertEqual(dlg._chk_dev_tcp.text(), "Allow TCP")
            finally:
                dlg.reject()
        finally:
            conn_page.cleanup()
            conn_page.close()
            lang_mgr.set_language(prev_lang)


if __name__ == "__main__":
    unittest.main()
