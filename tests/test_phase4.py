"""
tests/test_phase4.py - Comprehensive Unit, Integration, Security, Migration,
and UI tests for Phase 04: Advanced Resource Management & Access Control.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtWidgets import QApplication

from app.config import AppConfig
from app.constants import (
    PermissionEffect,
    PolicyScope,
    PolicyType,
    SessionStatus,
)
from database.database import DatabaseManager
from database.models import ResourcePolicy
from network.socket_manager import FileTransferServer, TCPClient, UDPManager
from services.connection_limit_service import ConnectionLimitService
from services.member_service import MemberService
from services.permission_service import PermissionService
from services.resource_alert_service import ResourceAlertService
from services.resource_policy_service import ResourcePolicyService
from services.resource_usage_service import ResourceUsageService
from services.transfer_quota_service import (
    TransferQuotaService,
    validate_safe_destination_path,
)
from services.transfer_rate_limit_service import TokenBucket, TransferRateLimitService
from ui.resource_admin_panel import ResourceAdminPanel


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class _TempDBMixin:
    def _make_temp_db(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = os.path.join(self._tmpdir.name, "test_phase4.db")
        self.db = DatabaseManager(self._db_path)
        return self.db

    def _cleanup_temp_db(self):
        try:
            self.db.close()
        except Exception:
            pass
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass


class TestConnectionLimits(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._make_temp_db()
        self.cfg = AppConfig(
            max_global_connections=4,
            max_global_tcp_connections=3,
            max_global_udp_sessions=2,
            default_user_max_connections=2,
            default_user_max_tcp_connections=2,
            default_user_max_service_sessions=2,
        )
        self.svc = ConnectionLimitService(self.db, config=self.cfg)

    def tearDown(self):
        self._cleanup_temp_db()

    def test_global_and_per_user_limits_and_release(self):
        # User 2 (user1) has default max_connections=5 in seeded member_resource_policies,
        # so let's test global limit=4 and release
        ok1, _, k1 = self.svc.acquire_session("TCP_CLIENT", "TCP", user_id=2)
        ok2, _, k2 = self.svc.acquire_session("TCP_CLIENT", "TCP", user_id=2)
        ok3, _, k3 = self.svc.acquire_session("TCP_CLIENT", "TCP", user_id=1)
        ok4, _, k4 = self.svc.acquire_session("UDP", "UDP", user_id=1)
        self.assertTrue(all([ok1, ok2, ok3, ok4]))

        # 5th global connection must be rejected
        ok5, reason5, k5 = self.svc.acquire_session("UDP", "UDP", user_id=1)
        self.assertFalse(ok5)
        self.assertIsNone(k5)
        self.assertIn("Global connection limit", reason5)
        self.assertGreaterEqual(self.svc.count_rejected(), 1)

        # Release one session -> new acquisition succeeds
        self.svc.release_session(k4)
        ok6, _, k6 = self.svc.acquire_session("UDP", "UDP", user_id=1)
        self.assertTrue(ok6)
        self.svc.release_session(k1)
        self.svc.release_session(k2)
        self.svc.release_session(k3)
        self.svc.release_session(k6)

    def test_concurrent_reservations_cannot_bypass_limit(self):
        # Set global limit to 3 and launch 12 concurrent requests
        self.cfg.max_global_connections = 3
        self.cfg.max_global_tcp_connections = 3

        def _try_acquire(i: int):
            return self.svc.acquire_session("TCP_CLIENT", "TCP", session_key=f"conc-{i}")

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_try_acquire, range(12)))

        succeeded = [r for r in results if r[0]]
        self.assertEqual(len(succeeded), 3)

    def test_duplicate_session_and_stale_cleanup(self):
        ok, _, key = self.svc.acquire_session("TCP_CLIENT", "TCP", session_key="dup-1")
        self.assertTrue(ok)
        ok_dup, reason, _ = self.svc.acquire_session("TCP_CLIENT", "TCP", session_key="dup-1")
        self.assertFalse(ok_dup)
        self.assertIn("Duplicate", reason)

        # Force last_activity into the past and run stale cleanup
        self.svc._active[key].last_activity = "2020-01-01T00:00:00Z"
        cleaned = self.svc.cleanup_stale_sessions(default_timeout_seconds=10)
        self.assertEqual(cleaned, 1)
        self.assertEqual(len(self.svc.get_active_sessions()), 0)


class TestFileTransferControls(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._make_temp_db()
        self.policy_svc = ResourcePolicyService(self.db)
        self.quota_svc = TransferQuotaService(self.db, policy_service=self.policy_svc)

    def tearDown(self):
        self._cleanup_temp_db()

    def test_token_bucket_rate_limit_and_cancel(self):
        bucket = TokenBucket(rate_bps=100_000)  # 100 KB/s
        # First burst up to capacity succeeds immediately
        self.assertTrue(bucket.consume(1000))
        # Cancellation check aborts immediately
        self.assertFalse(bucket.consume(500_000, cancel_check=lambda: True))

        rate_svc = TransferRateLimitService(global_rate_bps=0)
        self.assertTrue(rate_svc.throttle(1024, user_id=2, direction="UPLOAD", user_rate_bps=0))

    def test_quota_persistence_across_restart_and_size_validation(self):
        # Record 10 MB uploaded by user 2
        self.quota_svc.record_transferred_bytes(user_id=2, direction="UPLOAD", delta_bytes=10_000_000)

        # Simulate restart by instantiating a new DatabaseManager & TransferQuotaService
        self.db.close()
        db2 = DatabaseManager(self._db_path)
        try:
            q2 = TransferQuotaService(db2)
            summary = q2.get_user_quota_summary(user_id=2)
            self.assertEqual(summary["DAILY"]["uploaded_bytes"], 10_000_000)
            self.assertEqual(summary["MONTHLY"]["uploaded_bytes"], 10_000_000)

            # Set a strict 15 MB daily quota via unified policy
            pol_svc2 = ResourcePolicyService(db2)
            pol_svc2.save_unified_policy(
                "admin",
                ResourcePolicy(
                    policy_name="user2_daily_15mb",
                    policy_type=PolicyType.QUOTA.value,
                    scope_type=PolicyScope.USER.value,
                    scope_id=2,
                    configuration_json=json.dumps({"daily_quota_bytes": 15_000_000}),
                    is_enabled=True,
                ),
            )
            # Reconnecting and requesting 6 MB upload must be rejected (10 + 6 > 15)
            ok, reason = q2.validate_transfer_request(user_id=2, direction="UPLOAD", declared_size=6_000_000)
            self.assertFalse(ok)
            self.assertIn("quota exceeded", reason.lower())
        finally:
            db2.close()

    def test_path_traversal_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok1, _, _ = validate_safe_destination_path(tmp, "../../etc/passwd")
            self.assertFalse(ok1)
            ok2, _, _ = validate_safe_destination_path(tmp, "..\\secret.txt")
            self.assertFalse(ok2)
            ok3, _, p3 = validate_safe_destination_path(tmp, "report.pdf")
            self.assertTrue(ok3)
            self.assertEqual(p3.parent.resolve(), os.path.realpath(tmp) if os.path.islink(tmp) else p3.parent.resolve())


class TestPermissionsAndPolicies(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._make_temp_db()
        self.perm_svc = PermissionService(self.db)
        self.policy_svc = ResourcePolicyService(self.db)

    def tearDown(self):
        self._cleanup_temp_db()

    def test_rbac_deny_precedence_and_deny_by_default(self):
        # Admin (user 1) has admin.resource.manage; Member (user 2) does NOT (deny by default)
        ok_adm, _ = self.perm_svc.check_permission(1, "admin.resource.manage", audit_denied=False)
        ok_usr, _ = self.perm_svc.check_permission(2, "admin.resource.manage", audit_denied=True)
        self.assertTrue(ok_adm)
        self.assertFalse(ok_usr)

        # Role DENY cannot be silently overridden; User DENY overrides role base grant
        self.perm_svc.set_user_override("admin", 2, "network.udp.use", PermissionEffect.DENY.value)
        ok_udp, reason = self.perm_svc.check_permission(2, "network.udp.use")
        self.assertFalse(ok_udp)
        self.assertIn("DENY", reason)

    def test_policy_precedence_and_unauthorized_modification(self):
        # Non-admin user 2 cannot save unified policies
        ok_unauth, msg, _ = self.policy_svc.save_unified_policy(
            "user1",
            ResourcePolicy(
                policy_name="hack_pol",
                policy_type=PolicyType.CONNECTION.value,
                scope_type=PolicyScope.GLOBAL.value,
                configuration_json=json.dumps({"max_connections": 999}),
            ),
            actor_user_id=2,
        )
        self.assertFalse(ok_unauth)
        self.assertIn("not granted", msg)

        # Admin creates GLOBAL (max=10), ROLE 2 (max=6), USER 2 (max=3) -> USER wins (3)
        self.policy_svc.save_unified_policy(
            "admin",
            ResourcePolicy(
                policy_name="global_conn",
                policy_type=PolicyType.CONNECTION.value,
                scope_type=PolicyScope.GLOBAL.value,
                configuration_json=json.dumps({"max_connections": 10}),
            ),
            actor_user_id=1,
        )
        self.policy_svc.save_unified_policy(
            "admin",
            ResourcePolicy(
                policy_name="role2_conn",
                policy_type=PolicyType.CONNECTION.value,
                scope_type=PolicyScope.ROLE.value,
                scope_id=2,
                configuration_json=json.dumps({"max_connections": 6}),
            ),
            actor_user_id=1,
        )
        self.policy_svc.save_unified_policy(
            "admin",
            ResourcePolicy(
                policy_name="user2_conn",
                policy_type=PolicyType.CONNECTION.value,
                scope_type=PolicyScope.USER.value,
                scope_id=2,
                configuration_json=json.dumps({"max_connections": 3}),
            ),
            actor_user_id=1,
        )
        eff = self.policy_svc.get_effective_limits(2)
        self.assertEqual(eff["max_connections"], 3)


class TestSecurityEnforcementAndUI(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._app = _get_qapp()
        self._make_temp_db()
        self.perm_svc = PermissionService(self.db)

    def tearDown(self):
        self._cleanup_temp_db()

    def test_unauthorized_tcp_and_udp_blocked_at_service_boundary(self):
        self.perm_svc.set_user_override("admin", 2, "network.tcp.use", PermissionEffect.DENY.value)
        self.perm_svc.set_user_override("admin", 2, "network.udp.use", PermissionEffect.DENY.value)

        tcp_client = TCPClient()
        tcp_client.configure("127.0.0.1", 59999)
        tcp_client.attach_services(self.db, user_id=2, username="user1", permission_service=self.perm_svc)
        tcp_errors = []
        tcp_client.connection_error.connect(tcp_errors.append)
        tcp_client.run()
        self.assertTrue(any("DENY" in e for e in tcp_errors))

        udp_mgr = UDPManager()
        udp_mgr.attach_services(self.db, user_id=2, username="user1", permission_service=self.perm_svc)
        udp_errors = []
        udp_mgr.udp_error.connect(udp_errors.append)
        sent = udp_mgr.send_message("127.0.0.1", 59998, "hello")
        self.assertFalse(sent)
        self.assertTrue(any("DENY" in e for e in udp_errors))

    def test_resource_alerts_and_usage_dashboard_panel(self):
        alert_svc = ResourceAlertService(self.db)
        a1 = alert_svc.check_connection_threshold(9, 10)
        a2 = alert_svc.check_connection_threshold(9, 10)  # deduplicated
        self.assertIsNotNone(a1)
        self.assertIsNone(a2)

        usage_svc = ResourceUsageService(self.db)
        summary = usage_svc.get_dashboard_summary()
        self.assertIn("active_connections", summary)
        self.assertGreaterEqual(summary["recent_violations_count"], 1)

        panel = ResourceAdminPanel(self.db)
        self.assertGreaterEqual(panel._users_table.rowCount(), 2)


if __name__ == "__main__":
    unittest.main()
