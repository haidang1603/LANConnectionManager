"""
services/connection_limit_service.py - Phase 04 thread-safe global & per-user
connection limit management, atomic reservation, lifecycle tracking, and stale cleanup.
"""

from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterator, List, Optional, Tuple

from app.config import AppConfig
from app.constants import SessionStatus
from database.database import DatabaseManager
from database.models import ConnectionSession
from database.repository import ConnectionSessionRepository, MemberRepository
from services.audit_service import AuditService
from services.resource_alert_service import ResourceAlertService
from services.resource_policy_service import ResourcePolicyService


class ConnectionLimitService:
    """Thread-safe connection reservation, limit enforcement, and session lifecycle manager."""

    def __init__(
        self,
        db: DatabaseManager,
        config: Optional[AppConfig] = None,
        policy_service: Optional[ResourcePolicyService] = None,
        alert_service: Optional[ResourceAlertService] = None,
        audit_service: Optional[AuditService] = None,
    ):
        self.db = db
        self.config = config or AppConfig()
        self._repo = ConnectionSessionRepository(db)
        self._member_repo = MemberRepository(db)
        self._audit = audit_service or AuditService(db)
        self._policy_service = policy_service or ResourcePolicyService(db, self._audit, self.config)
        self._alert_service = alert_service or ResourceAlertService(db, self.config)
        self._lock = threading.RLock()
        self._active: Dict[str, ConnectionSession] = {}

    def _reject(
        self,
        session_key: str,
        user_id: Optional[int],
        username: str,
        device_id: Optional[int],
        connection_type: str,
        protocol: str,
        ip_version: int,
        local_address: str,
        remote_address: str,
        local_port: int,
        remote_port: int,
        reason: str,
    ) -> Tuple[bool, str, Optional[str]]:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rejected = ConnectionSession(
            session_key=f"rej-{session_key}-{uuid.uuid4().hex[:6]}",
            user_id=user_id,
            username=username or "anonymous",
            device_id=device_id,
            connection_type=connection_type,
            protocol=protocol,
            ip_version=ip_version,
            local_address=local_address,
            remote_address=remote_address,
            local_port=local_port,
            remote_port=remote_port,
            started_at=now,
            last_activity=now,
            ended_at=now,
            status=SessionStatus.REJECTED.value,
            rejection_reason=reason,
        )
        try:
            self._repo.create(rejected)
        except Exception:
            pass
        self._audit.log_event(
            actor_name=username or "SYSTEM",
            target_name=f"{connection_type}:{remote_address or local_address}",
            action="CONNECTION_REJECTED",
            reason=reason,
            result="DENIED",
        )
        self._alert_service.record_alert(
            event_type="CONNECTION_LIMIT_REJECTED",
            resource_type=connection_type,
            resource_value=float(len(self._active)),
            threshold_value=float(self.config.max_global_connections),
            severity="WARNING",
            message=reason,
            user_id=user_id,
            dedup_key=f"CONN_REJ:{user_id}:{connection_type}",
        )
        return False, reason, None

    def acquire_session(
        self,
        connection_type: str,
        protocol: str = "TCP",
        user_id: Optional[int] = None,
        username: str = "",
        device_id: Optional[int] = None,
        ip_version: int = 4,
        local_address: str = "",
        remote_address: str = "",
        local_port: int = 0,
        remote_port: int = 0,
        session_key: Optional[str] = None,
    ) -> Tuple[bool, str, Optional[str]]:
        """Atomically evaluate global & per-user limits and reserve a session slot."""
        key = session_key or uuid.uuid4().hex
        proto = (protocol or "TCP").upper()
        ctype = (connection_type or "TCP_CLIENT").upper()

        with self._lock:
            # Duplicate session protection
            if key in self._active:
                return False, f"Duplicate active session '{key}'.", None

            resolved_name = username
            if not resolved_name and user_id is not None:
                m = self._member_repo.get_by_id(user_id)
                if m:
                    resolved_name = m.username

            active_list = list(self._active.values())
            total_active = len(active_list)
            if total_active >= self.config.max_global_connections:
                return self._reject(
                    key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                    local_address, remote_address, local_port, remote_port,
                    f"Global connection limit reached ({total_active}/{self.config.max_global_connections}).",
                )

            if proto == "TCP":
                tcp_active = sum(1 for s in active_list if s.protocol == "TCP")
                if tcp_active >= self.config.max_global_tcp_connections:
                    return self._reject(
                        key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                        local_address, remote_address, local_port, remote_port,
                        f"Global TCP connection limit reached ({tcp_active}/{self.config.max_global_tcp_connections}).",
                    )
            elif proto == "UDP":
                udp_active = sum(1 for s in active_list if s.protocol == "UDP")
                if udp_active >= self.config.max_global_udp_sessions:
                    return self._reject(
                        key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                        local_address, remote_address, local_port, remote_port,
                        f"Global UDP session limit reached ({udp_active}/{self.config.max_global_udp_sessions}).",
                    )

            if ctype == "FILE_TRANSFER":
                ft_active = sum(1 for s in active_list if s.connection_type == "FILE_TRANSFER")
                if ft_active >= self.config.max_global_file_transfers:
                    return self._reject(
                        key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                        local_address, remote_address, local_port, remote_port,
                        f"Global concurrent file transfer limit reached ({ft_active}/{self.config.max_global_file_transfers}).",
                    )
            elif ctype == "LAN_CHAT":
                chat_active = sum(1 for s in active_list if s.connection_type == "LAN_CHAT")
                if chat_active >= self.config.max_global_chat_sessions:
                    return self._reject(
                        key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                        local_address, remote_address, local_port, remote_port,
                        f"Global LAN Chat session limit reached ({chat_active}/{self.config.max_global_chat_sessions}).",
                    )

            # Per-user limits (authenticated user)
            if user_id is not None:
                limits = self._policy_service.get_effective_limits(user_id)
                user_sessions = [s for s in active_list if s.user_id == user_id]
                max_user_conns = int(limits.get("max_connections", self.config.default_user_max_connections))
                if len(user_sessions) >= max_user_conns:
                    return self._reject(
                        key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                        local_address, remote_address, local_port, remote_port,
                        f"Per-user active connection limit reached ({len(user_sessions)}/{max_user_conns}).",
                    )

                if proto == "TCP":
                    user_tcp = sum(1 for s in user_sessions if s.protocol == "TCP")
                    max_user_tcp = int(limits.get("max_tcp_connections", self.config.default_user_max_tcp_connections))
                    if user_tcp >= max_user_tcp:
                        return self._reject(
                            key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                            local_address, remote_address, local_port, remote_port,
                            f"Per-user TCP connection limit reached ({user_tcp}/{max_user_tcp}).",
                        )

                if ctype == "FILE_TRANSFER":
                    user_ft = sum(1 for s in user_sessions if s.connection_type == "FILE_TRANSFER")
                    max_user_ft = int(limits.get("max_file_transfers", self.config.default_user_max_transfers))
                    if user_ft >= max_user_ft:
                        return self._reject(
                            key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                            local_address, remote_address, local_port, remote_port,
                            f"Per-user concurrent file transfer limit reached ({user_ft}/{max_user_ft}).",
                        )

                max_svc = int(limits.get("max_service_sessions", self.config.default_user_max_service_sessions))
                if len(user_sessions) >= max_svc:
                    return self._reject(
                        key, user_id, resolved_name, device_id, ctype, proto, ip_version,
                        local_address, remote_address, local_port, remote_port,
                        f"Per-user service session limit reached ({len(user_sessions)}/{max_svc}).",
                    )

            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            session = ConnectionSession(
                session_key=key,
                user_id=user_id,
                username=resolved_name,
                device_id=device_id,
                connection_type=ctype,
                protocol=proto,
                ip_version=ip_version,
                local_address=local_address,
                remote_address=remote_address,
                local_port=local_port,
                remote_port=remote_port,
                started_at=now,
                last_activity=now,
                status=SessionStatus.ACTIVE.value,
            )
            session.id = self._repo.create(session)
            self._active[key] = session

            self._alert_service.check_connection_threshold(
                len(self._active), self.config.max_global_connections
            )
            return True, "OK", key

    def touch_activity(self, session_key: str) -> None:
        with self._lock:
            sess = self._active.get(session_key)
            if sess is not None:
                sess.last_activity = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                self._repo.touch_activity(session_key)

    def release_session(self, session_key: Optional[str], status: str = SessionStatus.CLOSED.value) -> None:
        if not session_key:
            return
        with self._lock:
            self._active.pop(session_key, None)
            self._repo.update_status(session_key, status)

    def terminate_session(self, session_key: str, actor_name: str = "Administrator") -> bool:
        with self._lock:
            sess = self._active.pop(session_key, None)
            self._repo.update_status(session_key, SessionStatus.TERMINATED.value)
            if sess is not None:
                self._audit.log_event(
                    actor_name=actor_name,
                    target_name=sess.username or sess.remote_address or session_key,
                    action="TERMINATE_CONNECTION_SESSION",
                    new_value=session_key,
                    reason="Administrator disconnected session",
                    result="SUCCESS",
                )
                return True
            return False

    def cleanup_stale_sessions(self, default_timeout_seconds: Optional[int] = None) -> int:
        """Expire active sessions whose inactivity exceeds their effective timeout."""
        now_dt = datetime.now(timezone.utc)
        expired: List[str] = []
        with self._lock:
            for key, sess in list(self._active.items()):
                timeout_s = default_timeout_seconds
                if timeout_s is None:
                    if sess.user_id is not None:
                        limits = self._policy_service.get_effective_limits(sess.user_id)
                        timeout_s = int(limits.get("session_timeout", self.config.default_session_timeout_seconds))
                    else:
                        timeout_s = self.config.default_session_timeout_seconds
                try:
                    last_dt = datetime.strptime(sess.last_activity, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    if (now_dt - last_dt) > timedelta(seconds=max(1, timeout_s)):
                        expired.append(key)
                except Exception:
                    continue

            for key in expired:
                self._active.pop(key, None)
                self._repo.update_status(key, SessionStatus.TIMED_OUT.value)

        return len(expired)

    def get_active_sessions(
        self,
        user_id: Optional[int] = None,
        protocol: Optional[str] = None,
        ip_version: Optional[int] = None,
    ) -> List[ConnectionSession]:
        with self._lock:
            items = list(self._active.values())
        if user_id is not None:
            items = [s for s in items if s.user_id == user_id]
        if protocol and protocol != "ALL":
            items = [s for s in items if s.protocol == protocol.upper()]
        if ip_version in (4, 6):
            items = [s for s in items if s.ip_version == ip_version]
        return items

    def get_rejected_sessions(self, limit: int = 100) -> List[ConnectionSession]:
        return self._repo.get_recent(status=SessionStatus.REJECTED.value, limit=limit)

    def count_rejected(self) -> int:
        return self._repo.count_rejected()

    @contextmanager
    def session_scope(self, **kwargs) -> Iterator[Tuple[bool, str, Optional[str]]]:
        """Context manager ensuring reserved session slots are always released."""
        ok, reason, key = self.acquire_session(**kwargs)
        try:
            yield ok, reason, key
        finally:
            if ok and key:
                self.release_session(key)
