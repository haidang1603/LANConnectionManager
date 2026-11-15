"""Comprehensive tests for LAN Administrator, RBAC, Resource Policies, Chat Moderation, and Access Control."""
import sys
import os
import time
import socket
import json
import unittest
import tempfile
import shutil
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.database import DatabaseManager
from database.models import Member, MemberResourcePolicy, MemberBlock, GroupPolicy
from services.member_service import MemberService
from services.resource_policy_service import ResourcePolicyService
from services.chat_moderation_service import ChatModerationService
from services.block_service import BlockManagementService
from services.audit_service import AuditService
from network.socket_manager import LANChatServer, FileTransferServer


class TestLANAdministratorRBAC(unittest.TestCase):
    """Test RBAC, Member Management, and Authentication."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_admin.db")
        DatabaseManager._instance = None
        self.db = DatabaseManager(self.db_path)
        self.audit_service = AuditService(self.db)
        self.member_service = MemberService(self.db, self.audit_service)

    def tearDown(self):
        self.db.close()
        DatabaseManager._instance = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_default_accounts_seeded(self):
        """Test default admin and user accounts are seeded on DB init."""
        admin = self.member_service.get_member_by_username("admin")
        self.assertIsNotNone(admin)
        self.assertEqual(admin.role_name, "Administrator")
        self.assertEqual(admin.role_id, 1)

        user1 = self.member_service.get_member_by_username("user1")
        self.assertIsNotNone(user1)
        self.assertEqual(user1.role_name, "Member")
        self.assertEqual(user1.role_id, 2)

    def test_authentication_and_session(self):
        """Test secure login, password hash verification, and session creation."""
        # Correct password
        success, msg, member, token = self.member_service.authenticate("admin", "admin123")
        self.assertTrue(success)
        self.assertIsNotNone(token)
        self.assertEqual(member.username, "admin")

        # Wrong password
        f_success, f_msg, _, _ = self.member_service.authenticate("admin", "wrong_password")
        self.assertFalse(f_success)

        # Validate valid session
        val_success, val_member = self.member_service.validate_session(token)
        self.assertTrue(val_success)
        self.assertEqual(val_member.username, "admin")

        # Logout invalidates session
        self.member_service.logout(token)
        val_success, _ = self.member_service.validate_session(token)
        self.assertFalse(val_success)

    def test_rbac_permissions(self):
        """Test role permissions: Admin vs Member."""
        admin = self.member_service.get_member_by_username("admin")
        user1 = self.member_service.get_member_by_username("user1")

        # Admin has admin permissions
        self.assertTrue(self.member_service.has_permission(admin.id, "admin.dashboard"))
        self.assertTrue(self.member_service.has_permission(admin.id, "member.manage"))
        self.assertTrue(self.member_service.has_permission(admin.id, "chat.moderate"))
        self.assertTrue(self.member_service.has_permission(admin.id, "member.block"))
        self.assertTrue(self.member_service.is_admin(admin.id))

        # Member does NOT have administrative permissions
        self.assertFalse(self.member_service.has_permission(user1.id, "admin.dashboard"))
        self.assertFalse(self.member_service.has_permission(user1.id, "member.manage"))
        self.assertFalse(self.member_service.has_permission(user1.id, "member.block"))
        self.assertFalse(self.member_service.is_admin(user1.id))

        # Member DOES have standard network permissions
        self.assertTrue(self.member_service.has_permission(user1.id, "chat.use"))
        self.assertTrue(self.member_service.has_permission(user1.id, "file.transfer"))

    def test_admin_grant_and_revoke_role(self):
        """Test administrator assigning and revoking roles."""
        user1 = self.member_service.get_member_by_username("user1")
        self.assertEqual(user1.role_id, 2)

        # Promote user1 to Administrator
        success, msg = self.member_service.assign_role("admin", user1.id, 1, "Promoted by manager")
        self.assertTrue(success)
        user1_updated = self.member_service.get_member(user1.id)
        self.assertEqual(user1_updated.role_id, 1)
        self.assertTrue(self.member_service.is_admin(user1.id))

        # Demote back to Member
        success, msg = self.member_service.assign_role("admin", user1.id, 2, "Demoted back")
        self.assertTrue(success)
        user1_demoted = self.member_service.get_member(user1.id)
        self.assertEqual(user1_demoted.role_id, 2)

        # Ensure primary admin cannot be demoted
        admin = self.member_service.get_member_by_username("admin")
        fail_success, _ = self.member_service.assign_role("admin", admin.id, 2)
        self.assertFalse(fail_success)


class TestResourcePolicyAndModeration(unittest.TestCase):
    """Test Resource Policies, Quotas, Chat Bans, and Rate Limiting."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_policy.db")
        DatabaseManager._instance = None
        self.db = DatabaseManager(self.db_path)
        self.audit_service = AuditService(self.db)
        self.member_service = MemberService(self.db, self.audit_service)
        self.policy_service = ResourcePolicyService(self.db, self.audit_service)
        self.chat_mod_service = ChatModerationService(self.db, self.audit_service)
        self.block_service = BlockManagementService(self.db, self.audit_service)

    def tearDown(self):
        self.db.close()
        DatabaseManager._instance = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_policy_resolution_priority(self):
        """Test priority: Member Specific Override -> Group Default -> Fallback."""
        user1 = self.member_service.get_member_by_username("user1")

        # Initially, effective policy comes from user's custom or group policy
        pol = self.policy_service.get_effective_policy(user1.id)
        self.assertTrue(pol.allow_chat)

        # Override with custom policy: limit file size to 5MB, disable chat
        custom = MemberResourcePolicy(
            member_id=user1.id,
            max_connections=3,
            max_concurrent_transfers=1,
            max_file_size=5 * 1024 * 1024,
            allow_chat=False,
            allow_file_send=True,
            allow_file_receive=True
        )
        self.policy_service.set_member_policy("admin", custom)

        eff = self.policy_service.get_effective_policy(user1.id)
        self.assertFalse(eff.allow_chat)
        self.assertEqual(eff.max_file_size, 5 * 1024 * 1024)
        self.assertEqual(eff.max_connections, 3)

        # Reset to group default
        self.policy_service.reset_to_group_default("admin", user1.id)
        eff_reset = self.policy_service.get_effective_policy(user1.id)
        self.assertTrue(eff_reset.allow_chat)
        self.assertEqual(eff_reset.max_file_size, 52428800) # 50MB group default

    def test_chat_ban_and_unban(self):
        """Test banning and unbanning chat for a member."""
        user1 = self.member_service.get_member_by_username("user1")

        # Ban chat
        success, msg = self.chat_mod_service.ban_chat("admin", user1.id, "Spamming")
        self.assertTrue(success)
        allowed, reason = self.chat_mod_service.is_chat_allowed(user1.id)
        self.assertFalse(allowed)

        # Unban chat
        success, msg = self.chat_mod_service.unban_chat("admin", user1.id)
        self.assertTrue(success)
        allowed, _ = self.chat_mod_service.is_chat_allowed(user1.id)
        self.assertTrue(allowed)

    def test_rate_limiting(self):
        """Test rate limit detection (max 5 msgs in 3 sec)."""
        username = "chatter1"
        for i in range(5):
            allowed, _ = self.chat_mod_service.check_rate_limit(username, max_messages=5, window_seconds=2.0)
            self.assertTrue(allowed)

        # 6th message exceeds limit
        allowed, msg = self.chat_mod_service.check_rate_limit(username, max_messages=5, window_seconds=2.0)
        self.assertFalse(allowed)
        self.assertIn("Rate limit", msg)

    def test_file_transfer_size_quota(self):
        """Test validation of file send quotas."""
        user1 = self.member_service.get_member_by_username("user1")

        # 10 MB file within 50MB quota -> Allowed
        allowed, _ = self.policy_service.validate_file_send(user1.id, 10 * 1024 * 1024)
        self.assertTrue(allowed)

        # 100 MB file exceeds 50MB quota -> Rejected
        allowed, msg = self.policy_service.validate_file_send(user1.id, 100 * 1024 * 1024)
        self.assertFalse(allowed)
        self.assertIn("exceeds", msg)


class TestMemberBlockService(unittest.TestCase):
    """Test Application Blocking: Permanent, Temporary, Expiration, and DB Persistence."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_block.db")
        DatabaseManager._instance = None
        self.db = DatabaseManager(self.db_path)
        self.audit_service = AuditService(self.db)
        self.member_service = MemberService(self.db, self.audit_service)
        self.block_service = BlockManagementService(self.db, self.audit_service)

    def tearDown(self):
        self.db.close()
        DatabaseManager._instance = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_permanent_block_and_rejection(self):
        """Test permanent block prevents login and persists after DB reconnect."""
        user1 = self.member_service.get_member_by_username("user1")

        # Block user1 permanently
        success, msg = self.block_service.block_member("admin", user1.id, "Violation", "PERMANENT")
        self.assertTrue(success)
        self.assertTrue(self.block_service.is_blocked(user1.id))

        # Login fails when blocked
        login_success, err_msg, _, _ = self.member_service.authenticate("user1", "user123")
        self.assertFalse(login_success)
        self.assertIn("blocked", err_msg.lower())

        # Simulate Server Restart: Close DB, re-open from same file
        self.db.close()
        DatabaseManager._instance = None
        restarted_db = DatabaseManager(self.db_path)
        restarted_block_service = BlockManagementService(restarted_db)

        # Permanent block must still be active!
        self.assertTrue(restarted_block_service.is_blocked(user1.id))

        # Unblock member
        unblock_success, _ = restarted_block_service.unblock_member("admin", user1.id)
        self.assertTrue(unblock_success)
        self.assertFalse(restarted_block_service.is_blocked(user1.id))
        restarted_db.close()

    def test_temporary_block_and_auto_expiration(self):
        """Test temporary block expires automatically after timeout."""
        user1 = self.member_service.get_member_by_username("user1")

        # Block temporarily for 60 minutes
        self.block_service.block_member("admin", user1.id, "Cooling down", "TEMPORARY", duration_minutes=60)
        self.assertTrue(self.block_service.is_blocked(user1.id))

        # Simulate expiration by adjusting expires_at in database to past
        past_time = (datetime.now() - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
        self.db.execute(
            "UPDATE member_blocks SET expires_at = ? WHERE member_id = ?",
            (past_time, user1.id)
        )

        # is_blocked should auto-expire the temporary block and return False
        self.assertFalse(self.block_service.is_blocked(user1.id))


class TestNetworkSocketEnforcement(unittest.TestCase):
    """Test actual TCP socket server interception of banned and blocked members."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_net.db")
        DatabaseManager._instance = None
        self.db = DatabaseManager(self.db_path)
        self.audit_service = AuditService(self.db)
        self.member_service = MemberService(self.db, self.audit_service)
        self.policy_service = ResourcePolicyService(self.db, self.audit_service)
        self.chat_mod_service = ChatModerationService(self.db, self.audit_service)
        self.block_service = BlockManagementService(self.db, self.audit_service)

    def tearDown(self):
        self.db.close()
        DatabaseManager._instance = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_chat_server_blocks_banned_chat_message(self):
        """Test that server intercepts raw socket messages from a chat-banned member."""
        # Start Chat Server
        server = LANChatServer()
        server.configure(port=0)  # OS assigned port
        server.attach_services(
            self.db, self.member_service, self.chat_mod_service,
            self.block_service, self.audit_service
        )
        server.start()
        time.sleep(0.15)
        server_port = server._port

        # Ban user1 from chatting
        user1 = self.member_service.get_member_by_username("user1")
        self.chat_mod_service.ban_chat("admin", user1.id, "Banned test")

        # Client socket connects directly
        client_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client_sock.connect(("127.0.0.1", server_port))

        # Send join message as user1
        join_payload = json.dumps({"type": "join", "username": "user1"}) + "\n"
        client_sock.sendall(join_payload.encode('utf-8'))
        time.sleep(0.1)

        # Receive policy notice from server
        client_sock.settimeout(2.0)
        data = client_sock.recv(4096).decode('utf-8')
        self.assertIn("allow_chat", data)

        # Try to send a chat message directly over socket
        msg_payload = json.dumps({
            "type": "message",
            "message": "I am trying to bypass ban via socket"
        }) + "\n"
        client_sock.sendall(msg_payload.encode('utf-8'))

        # Server must reply with error MUTED and NOT broadcast!
        response_data = client_sock.recv(4096).decode('utf-8')
        resp = json.loads(response_data.strip().split("\n")[-1])
        self.assertEqual(resp.get("type"), "error")
        self.assertEqual(resp.get("code"), "MUTED")

        client_sock.close()
        server.stop()
        server.wait(2000)

    def test_file_server_blocks_file_exceeding_quota(self):
        """Test file transfer server rejects file that exceeds member resource quota."""
        # Set quota for user1: max 2MB
        user1 = self.member_service.get_member_by_username("user1")
        custom_pol = MemberResourcePolicy(
            member_id=user1.id,
            max_file_size=2 * 1024 * 1024 # 2 MB
        )
        self.policy_service.set_member_policy("admin", custom_pol)

        # Start File Server
        file_server = FileTransferServer()
        file_server.configure(port=0, save_dir=self.temp_dir)
        file_server.attach_services(
            self.db, self.policy_service, self.block_service,
            self.audit_service, self.member_service
        )
        file_server.start()
        time.sleep(0.15)
        server_port = file_server._port

        # Connect client socket and send header with 10MB
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.connect(("127.0.0.1", server_port))

        import struct
        header_dict = {
            "filename": "huge_file.zip",
            "file_size": 10 * 1024 * 1024, # 10MB > 2MB limit
            "username": "user1"
        }
        header_bytes = json.dumps(header_dict).encode('utf-8')
        client.sendall(struct.pack('>I', len(header_bytes)))
        client.sendall(header_bytes)

        # Server must reject
        client.settimeout(2.0)
        ack = client.recv(1024).decode('utf-8')
        self.assertTrue(ack.startswith("REJECTED: File size"))

        client.close()
        file_server.stop()
        file_server.wait(2000)

    def test_unrestricted_member_chat_and_file_transfer_success(self):
        """Test that members without restrictions can chat and transfer files normally."""
        # 1. Chat Test
        server = LANChatServer()
        server.configure(port=0)
        server.attach_services(self.db, self.member_service, self.chat_mod_service, self.block_service, self.audit_service)
        server.start()
        time.sleep(0.15)

        received_msgs = []
        from PySide6.QtCore import Qt
        server.chat_message.connect(
            lambda user, msg, ip, ts: received_msgs.append((user, msg)),
            Qt.ConnectionType.DirectConnection
        )

        # Peer client to verify broadcast over network socket
        peer = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        peer.connect(("127.0.0.1", server._port))
        peer.sendall((json.dumps({"type": "join", "username": "admin"}) + "\n").encode('utf-8'))
        time.sleep(0.1)

        # Sender client
        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.connect(("127.0.0.1", server._port))
        client.sendall((json.dumps({"type": "join", "username": "user1"}) + "\n").encode('utf-8'))
        time.sleep(0.1)

        # Send legitimate message
        client.sendall((json.dumps({"type": "message", "message": "Normal message from allowed user"}) + "\n").encode('utf-8'))
        time.sleep(0.2)

        peer.settimeout(2.0)
        peer_raw = peer.recv(4096).decode('utf-8')
        lines = [l for l in peer_raw.strip().split("\n") if l.strip()]
        last_msg = json.loads(lines[-1])
        self.assertEqual(last_msg.get("type"), "message")
        self.assertEqual(last_msg.get("username"), "user1")
        self.assertEqual(last_msg.get("message"), "Normal message from allowed user")

        client.close()
        peer.close()
        server.stop()
        server.wait(2000)

        self.assertGreaterEqual(len(received_msgs), 1)
        self.assertEqual(received_msgs[0][0], "user1")
        self.assertEqual(received_msgs[0][1], "Normal message from allowed user")

        # 2. File Transfer Test
        file_server = FileTransferServer()
        file_server.configure(port=0, save_dir=self.temp_dir)
        file_server.attach_services(self.db, self.policy_service, self.block_service, self.audit_service, self.member_service)
        file_server.start()
        time.sleep(0.15)

        test_data = b"Hello LAN File Transfer Content"
        file_client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        file_client.connect(("127.0.0.1", file_server._port))

        import struct
        header_dict = {
            "filename": "allowed_test.txt",
            "file_size": len(test_data),
            "username": "user1"
        }
        header_bytes = json.dumps(header_dict).encode('utf-8')
        file_client.sendall(struct.pack('>I', len(header_bytes)))
        file_client.sendall(header_bytes)
        file_client.sendall(test_data)

        file_client.settimeout(2.0)
        ack = file_client.recv(16)
        self.assertEqual(ack, b"OK")

        file_client.close()
        file_server.stop()
        file_server.wait(2000)

        # Verify file arrived on disk
        saved_file = os.path.join(self.temp_dir, "allowed_test.txt")
        self.assertTrue(os.path.exists(saved_file))
        with open(saved_file, "rb") as f:
            self.assertEqual(f.read(), test_data)

    def test_blocked_member_cannot_join_chat(self):
        """Test that a blocked member cannot join the chat server."""
        user1 = self.member_service.get_member_by_username("user1")
        self.block_service.block_member("admin", user1.id, "Blocked test", "PERMANENT")

        server = LANChatServer()
        server.configure(port=0)
        server.attach_services(self.db, self.member_service, self.chat_mod_service, self.block_service, self.audit_service)
        server.start()
        time.sleep(0.15)

        client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        client.connect(("127.0.0.1", server._port))
        client.sendall((json.dumps({"type": "join", "username": "user1"}) + "\n").encode('utf-8'))

        client.settimeout(2.0)
        data = client.recv(4096).decode('utf-8')
        resp = json.loads(data.strip().split("\n")[0])
        self.assertEqual(resp.get("type"), "error")
        self.assertEqual(resp.get("code"), "BLOCKED")

        client.close()
        server.stop()
        server.wait(2000)



class TestAuditLogVerification(unittest.TestCase):
    """Test administrative audit log capturing and querying."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_audit.db")
        DatabaseManager._instance = None
        self.db = DatabaseManager(self.db_path)
        self.audit_service = AuditService(self.db)
        self.member_service = MemberService(self.db, self.audit_service)
        self.block_service = BlockManagementService(self.db, self.audit_service)

    def tearDown(self):
        self.db.close()
        DatabaseManager._instance = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_audit_logs_recorded(self):
        """Test that administrative actions are captured in audit logs."""
        user1 = self.member_service.get_member_by_username("user1")

        # 1. Block action
        self.block_service.block_member("admin", user1.id, "Violation test", "PERMANENT")

        # 2. Unblock action
        self.block_service.unblock_member("admin", user1.id, "Restored")

        # 3. Role change action
        self.member_service.assign_role("admin", user1.id, 1, "Promoted")

        # Verify audit logs
        logs = self.audit_service.get_recent_logs(limit=20)
        actions = [l.action for l in logs]
        self.assertIn("BLOCK_PERMANENT", actions)
        self.assertIn("UNBLOCK", actions)
        self.assertIn("CHANGE_ROLE", actions)

        # Verify log details
        block_log = next(l for l in logs if l.action == "BLOCK_PERMANENT")
        self.assertEqual(block_log.actor_name, "admin")
        self.assertEqual(block_log.target_name, "user1")
        self.assertEqual(block_log.result, "SUCCESS")


if __name__ == "__main__":
    unittest.main()
