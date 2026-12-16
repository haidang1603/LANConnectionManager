"""Phase 06 completeness tests covering all gap closures across Modules 01-12."""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication(sys.argv)

from app.i18n import get_language_manager
from database.database import DatabaseManager
from database.models import ChatMessage, NetworkLog
from database.repository import (
    ChatRepository,
    LogRepository,
    TrafficHistoryRepository,
)
from network.socket_manager import (
    FileTransferClient,
    FileTransferServer,
    LANChatClient,
    LANChatServer,
)
from services.block_service import BlockManagementService
from services.member_service import MemberService
from ui.dialogs.admin_dialogs import EditMemberDialog, LoginDialog
from ui.settings_page import SettingsPage


class TestDatabaseRestoreAndRepositories(unittest.TestCase):
    """Verify DatabaseManager.restore, TrafficHistoryRepository, and LogRepository.get_filtered."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = os.path.join(self.tmp_dir.name, "test.db")
        self.bak_path = os.path.join(self.tmp_dir.name, "backup.db")
        self.db = DatabaseManager(self.db_path)

    def tearDown(self):
        self.db.close()
        self.tmp_dir.cleanup()

    def test_backup_and_restore_preserves_and_rejects_corrupt(self):
        log_repo = LogRepository(self.db)
        log_repo.add(NetworkLog(level="INFO", module="auth", message="baseline_marker"))
        self.assertTrue(self.db.backup(self.bak_path))

        # Mutate active DB after backup
        log_repo.clear()
        self.assertEqual(log_repo.count(), 0)

        # Corrupt restore must fail safely
        bad_file = os.path.join(self.tmp_dir.name, "corrupt.db")
        with open(bad_file, "wb") as f:
            f.write(b"not a sqlite file")
        self.assertFalse(self.db.restore(bad_file))

        # Valid restore brings back baseline_marker
        self.assertTrue(self.db.restore(self.bak_path))
        restored = LogRepository(self.db).get_all()
        self.assertTrue(any(r.message == "baseline_marker" for r in restored))

    def test_traffic_history_and_log_filters(self):
        th = TrafficHistoryRepository(self.db)
        th.add("eth0", 1250.0, 640.0, 50000, 25000)
        rows = th.get_recent(limit=10, interface_name="eth0")
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["download_bps"], 1250.0)
        th.clear()
        self.assertEqual(len(th.get_recent()), 0)

        logs = LogRepository(self.db)
        logs.add(NetworkLog(level="WARNING", module="scanner", message="probe timeout"))
        logs.add(NetworkLog(level="INFO", module="auth", message="login ok"))
        filtered = logs.get_filtered(level="WARNING", user_or_module="scanner")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].module, "scanner")
        today = time.strftime("%Y-%m-%d")
        by_date = logs.get_filtered(start_date=today, end_date=today)
        self.assertGreaterEqual(len(by_date), 2)


class TestUserCRUDAndDeviceBlocking(unittest.TestCase):
    """Verify MemberService edit/disable/delete and BlockManagementService device blocking."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db = DatabaseManager(self.tmp.name)
        self.members = MemberService(self.db)
        self.blocks = BlockManagementService(self.db)

    def tearDown(self):
        self.db.close()
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass

    def test_edit_disable_delete_member(self):
        ok, _msg, m = self.members.register_member("tester", "Tester One", "secret123")
        self.assertTrue(ok)
        self.assertIsNotNone(m)

        ok, _ = self.members.edit_member("admin", m.id, display_name="Tester Updated", new_password="newpass456")
        self.assertTrue(ok)
        updated = self.members.get_member(m.id)
        self.assertEqual(updated.display_name, "Tester Updated")

        # Authenticate with new password
        auth_ok, _m, _mem, _tok = self.members.authenticate("tester", "newpass456")
        self.assertTrue(auth_ok)

        # Disable blocks login
        dis_ok, _ = self.members.set_member_disabled("admin", m.id, True)
        self.assertTrue(dis_ok)
        auth_ok2, msg2, _mem2, _tok2 = self.members.authenticate("tester", "newpass456")
        self.assertFalse(auth_ok2)
        self.assertIn("disabled", msg2.lower())

        # Cannot delete primary admin
        admin_m = self.members.get_member_by_username("admin")
        del_admin_ok, _ = self.members.delete_member("admin", admin_m.id)
        self.assertFalse(del_admin_ok)

        # Can delete normal member
        del_ok, _ = self.members.delete_member("admin", m.id)
        self.assertTrue(del_ok)
        self.assertIsNone(self.members.get_member(m.id))

    def test_device_blocking(self):
        ok, _ = self.blocks.block_device("admin", "192.168.1.99", mac_address="AA:BB:CC:DD:EE:FF", reason="Test block")
        self.assertTrue(ok)
        self.assertTrue(self.blocks.is_device_blocked("192.168.1.99"))
        self.assertEqual(len(self.blocks.get_blocked_devices()), 1)

        # Loopback protection
        bad_ok, _ = self.blocks.block_device("admin", "127.0.0.1")
        self.assertFalse(bad_ok)

        un_ok, _ = self.blocks.unblock_device("admin", "192.168.1.99")
        self.assertTrue(un_ok)
        self.assertFalse(self.blocks.is_device_blocked("192.168.1.99"))


class TestFileTransferChecksumPauseAndChatPresence(unittest.TestCase):
    """Verify FileTransfer SHA-256 verification, pause/resume, and LANChat online users + history."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(os.path.join(self.tmp_dir.name, "net.db"))
        self.recv_dir = os.path.join(self.tmp_dir.name, "recv")
        os.makedirs(self.recv_dir, exist_ok=True)

    def tearDown(self):
        self.db.close()
        self.tmp_dir.cleanup()

    def test_file_transfer_sha256_valid_and_corrupted(self):
        server = FileTransferServer()
        server.attach_services(self.db)
        server.configure(port=0, save_dir=self.recv_dir, host="127.0.0.1", ip_version="ipv4")

        ready_ports = []
        completed = []
        errors = []
        server.server_ready.connect(ready_ports.append)
        server.transfer_complete.connect(lambda fn, p: completed.append((fn, p)))
        server.transfer_error.connect(errors.append)
        server.start()

        deadline = time.time() + 5.0
        while not ready_ports and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.05)
        self.assertTrue(ready_ports)
        port = ready_ports[0]

        src_file = os.path.join(self.tmp_dir.name, "payload.bin")
        with open(src_file, "wb") as f:
            f.write(b"LANConnectionManager-SHA256-Payload-" * 100)

        # 1. Valid transfer + pause/resume toggle
        client = FileTransferClient()
        client.configure("127.0.0.1", port, src_file, sender_username="admin", ip_version="ipv4")
        client.pause()
        self.assertTrue(client.is_paused)
        client.resume()
        self.assertFalse(client.is_paused)
        client.start()

        deadline = time.time() + 5.0
        while not completed and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.05)
        client.wait(2000)
        self.assertEqual(len(completed), 1)
        self.assertTrue(os.path.isfile(completed[0][1]))

        # 2. Tampered checksum rejected & partial file cleaned up
        bad_src = os.path.join(self.tmp_dir.name, "tampered.bin")
        with open(bad_src, "wb") as f:
            f.write(b"tampered content")
        client_bad = FileTransferClient()
        bad_client_errs = []
        client_bad.transfer_error.connect(bad_client_errs.append)
        client_bad.configure("127.0.0.1", port, bad_src, sender_username="admin", ip_version="ipv4")
        client_bad._override_sha256 = "0" * 64
        client_bad.start()

        deadline = time.time() + 5.0
        while not bad_client_errs and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.05)
        client_bad.wait(2000)
        self.assertTrue(bad_client_errs)
        self.assertFalse(os.path.exists(os.path.join(self.recv_dir, "tampered.bin")))

        server.stop()
        server.wait(2000)

    def test_lan_chat_presence_and_history(self):
        srv = LANChatServer()
        srv.attach_services(self.db)
        srv.set_save_history(True)
        srv.configure(port=0, host="127.0.0.1", ip_version="ipv4")

        ports = []
        srv_users = []
        srv.server_started.connect(ports.append)
        srv.users_updated.connect(srv_users.append)
        srv.start()

        deadline = time.time() + 5.0
        while not ports and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.05)
        self.assertTrue(ports)

        cli = LANChatClient()
        cli_users = []
        cli_msgs = []
        cli.users_updated.connect(cli_users.append)
        cli.chat_message.connect(lambda u, m, t: cli_msgs.append((u, m)))
        cli.configure("127.0.0.1", ports[0], "user1", ip_version="ipv4")
        cli.start()

        deadline = time.time() + 5.0
        while not cli_users and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.05)
        self.assertTrue(any(u["username"] == "user1" for u in cli_users[-1]))

        cli.send_chat_message("hello presence")
        deadline = time.time() + 3.0
        while len(ChatRepository(self.db).get_recent()) == 0 and time.time() < deadline:
            _app.processEvents()
            time.sleep(0.05)
        self.assertGreaterEqual(len(ChatRepository(self.db).get_recent()), 1)

        cli.disconnect_chat()
        cli.wait(2000)
        srv.stop()
        srv.wait(2000)


class TestPhase06UICompleteness(unittest.TestCase):
    """Verify LoginDialog, EditMemberDialog, SettingsPage 4 tabs & health check, and EN/VI retranslate."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.db = DatabaseManager(self.tmp.name)

    def tearDown(self):
        self.db.close()
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass

    def test_login_dialog_and_edit_member_dialog(self):
        svc = MemberService(self.db)
        dlg = LoginDialog(svc)
        dlg.username_input.setText("admin")
        dlg.password_input.setText("admin123")
        dlg._attempt_login()
        self.assertIsNotNone(dlg.authenticated_member)
        self.assertEqual(dlg.authenticated_member.username, "admin")
        self.assertTrue(bool(dlg.session_token))

        edit_dlg = EditMemberDialog(dlg.authenticated_member)
        data = edit_dlg.get_data()
        self.assertEqual(data["display_name"], dlg.authenticated_member.display_name)

    def test_settings_tabs_health_check_and_i18n(self):
        page = SettingsPage(self.db)
        self.assertEqual(page._tabs.count(), 4)
        summary = page._run_health_check()
        self.assertIn("SQLite: OK", summary)

        lang_mgr = get_language_manager("en")
        lang_mgr.set_language("vi")
        self.assertEqual(page._tabs.tabText(0), "Chung & Giao diện")
        lang_mgr.set_language("en")
        self.assertEqual(page._tabs.tabText(0), "General & Appearance")


if __name__ == "__main__":
    unittest.main()
