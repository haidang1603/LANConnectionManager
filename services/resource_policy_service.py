"""Resource policy service for quotas, limits, and service restrictions."""
import json
import logging
import threading
from typing import Any, Dict, Optional, Tuple, List

from app.config import AppConfig
from app.constants import PolicyScope, PolicyType
from database.database import DatabaseManager
from database.repository import (
    ResourcePolicyRepository,
    MemberRepository,
    UnifiedResourcePolicyRepository,
)
from database.models import MemberResourcePolicy, GroupPolicy, Group, ResourcePolicy
from services.audit_service import AuditService
from services.permission_service import PermissionService

logger = logging.getLogger(__name__)


class ResourcePolicyService:
    """Service to evaluate and enforce resource allocation and permission policies."""

    def __init__(
        self,
        db: DatabaseManager,
        audit_service: Optional[AuditService] = None,
        config: Optional[AppConfig] = None,
    ):
        self.db = db
        self.config = config or AppConfig()
        self.policy_repo = ResourcePolicyRepository(db)
        self.unified_repo = UnifiedResourcePolicyRepository(db)
        self.member_repo = MemberRepository(db)
        self.audit_service = audit_service or AuditService(db)
        self.permission_service = PermissionService(db, self.audit_service)
        self._cache_lock = threading.Lock()
        self._policy_cache: Optional[List[ResourcePolicy]] = None

    def get_effective_policy(self, member_id: int) -> MemberResourcePolicy:
        """Resolve policy by priority: Member Override -> Group Policy -> Default."""
        return self.policy_repo.get_effective_policy(member_id)

    def get_member_custom_policy(self, member_id: int) -> Optional[MemberResourcePolicy]:
        """Get custom policy override for member if defined."""
        return self.policy_repo.get_for_member(member_id)

    def set_member_policy(self, actor_name: str, policy: MemberResourcePolicy) -> Tuple[bool, str]:
        """Save custom resource policy for a member."""
        member = self.member_repo.get_by_id(policy.member_id)
        if not member:
            return False, f"Member ID {policy.member_id} does not exist."

        old_pol = self.get_effective_policy(policy.member_id)
        policy.updated_by = actor_name
        self.policy_repo.upsert_for_member(policy)

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="UPDATE_MEMBER_POLICY",
            old_value=f"Chat:{old_pol.allow_chat}, FileSend:{old_pol.allow_file_send}, MaxSize:{old_pol.max_file_size}",
            new_value=f"Chat:{policy.allow_chat}, FileSend:{policy.allow_file_send}, MaxSize:{policy.max_file_size}",
            reason="Administrator updated member policy",
            result="SUCCESS"
        )
        logger.info("Policy updated for %s by %s", member.username, actor_name)
        return True, f"Policy for '{member.username}' saved successfully."

    def reset_to_group_default(self, actor_name: str, member_id: int) -> Tuple[bool, str]:
        """Remove member custom override and revert to group default."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} does not exist."

        self.policy_repo.delete_for_member(member_id)
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="RESET_MEMBER_POLICY",
            old_value="Custom Policy",
            new_value=f"Group Default ({member.group_name})",
            reason="Reset policy override to group defaults",
            result="SUCCESS"
        )
        return True, f"Policy for '{member.username}' reset to group default."

    def get_group_policy(self, group_id: int) -> Optional[GroupPolicy]:
        """Get policy for group."""
        return self.policy_repo.get_for_group(group_id)

    def set_group_policy(self, actor_name: str, policy: GroupPolicy) -> Tuple[bool, str]:
        """Update policy for group."""
        self.policy_repo.upsert_for_group(policy)
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=f"Group:{policy.group_id}",
            action="UPDATE_GROUP_POLICY",
            old_value="",
            new_value=f"Chat:{policy.allow_chat}, FileSend:{policy.allow_file_send}, MaxSize:{policy.max_file_size}",
            reason="Administrator updated group policy",
            result="SUCCESS"
        )
        return True, "Group policy saved successfully."

    def get_all_groups(self) -> List[Group]:
        """Get all groups."""
        return self.policy_repo.get_all_groups()

    # ─── Enforcement Validations ────────────────────────────────────────

    def validate_chat_allowed(self, member_id: int) -> Tuple[bool, str]:
        """Check if chat is permitted for member."""
        policy = self.get_effective_policy(member_id)
        if not policy.allow_chat:
            return False, "Chat is disabled for your account policy."
        return True, "OK"

    def validate_file_send(self, member_id: int, file_size: int) -> Tuple[bool, str]:
        """Check if file upload/send is allowed and within size quota."""
        policy = self.get_effective_policy(member_id)
        if not policy.allow_file_send:
            return False, "File sending is disabled for your account policy."
        if file_size > policy.max_file_size:
            max_mb = policy.max_file_size / (1024 * 1024)
            size_mb = file_size / (1024 * 1024)
            return False, f"File size ({size_mb:.2f} MB) exceeds maximum allowed limit ({max_mb:.2f} MB)."
        return True, "OK"

    def validate_file_receive(self, member_id: int) -> Tuple[bool, str]:
        """Check if file receiving is allowed."""
        policy = self.get_effective_policy(member_id)
        if not policy.allow_file_receive:
            return False, "File receiving is disabled for your account policy."
        return True, "OK"

    def validate_tcp_client(self, member_id: int) -> Tuple[bool, str]:
        """Check if TCP client connection is permitted."""
        policy = self.get_effective_policy(member_id)
        if not policy.allow_tcp_client:
            return False, "TCP client service is disabled for your account policy."
        return True, "OK"

    def validate_tcp_server(self, member_id: int) -> Tuple[bool, str]:
        """Check if hosting a TCP server is permitted."""
        policy = self.get_effective_policy(member_id)
        if not policy.allow_tcp_server:
            return False, "Hosting TCP server is restricted to administrators."
        return True, "OK"

    def validate_udp(self, member_id: int) -> Tuple[bool, str]:
        """Check if UDP messaging is permitted."""
        policy = self.get_effective_policy(member_id)
        if not policy.allow_udp:
            return False, "UDP messaging is disabled for your account policy."
        return True, "OK"

    # ─── Phase 04: Unified Resource Policy Engine ───────────────────────

    def invalidate_cache(self) -> None:
        with self._cache_lock:
            self._policy_cache = None

    def _load_active_unified_policies(self) -> List[ResourcePolicy]:
        return self.unified_repo.get_all(enabled_only=True)

    @staticmethod
    def validate_policy_config(policy_type: str, cfg: Dict[str, Any]) -> Tuple[bool, str]:
        """Validate policy configuration values."""
        non_neg_int_keys = (
            "max_connections",
            "max_tcp_connections",
            "max_file_transfers",
            "max_service_sessions",
            "max_upload_size",
            "max_download_size",
            "max_upload_speed_bps",
            "max_download_speed_bps",
            "daily_quota_bytes",
            "weekly_quota_bytes",
            "monthly_quota_bytes",
            "session_timeout",
        )
        for key in non_neg_int_keys:
            if key in cfg and cfg[key] is not None:
                try:
                    val = int(cfg[key])
                    if val < 0:
                        return False, f"Policy field '{key}' cannot be negative."
                except (TypeError, ValueError):
                    return False, f"Policy field '{key}' must be an integer."
        if policy_type not in {p.value for p in PolicyType}:
            return False, f"Unknown policy_type '{policy_type}'."
        return True, "OK"

    def save_unified_policy(
        self,
        actor_name: str,
        policy: ResourcePolicy,
        actor_user_id: Optional[int] = None,
    ) -> Tuple[bool, str, Optional[int]]:
        """Create or update a unified resource policy with validation and audit logging."""
        if actor_user_id is not None:
            ok, reason = self.permission_service.check_permission(
                actor_user_id, "admin.resource.manage", action="SAVE_POLICY", resource=policy.policy_name
            )
            if not ok:
                return False, reason, None

        if not policy.policy_name.strip():
            return False, "Policy name cannot be empty.", None
        try:
            cfg = json.loads(policy.configuration_json or "{}")
            if not isinstance(cfg, dict):
                return False, "Policy configuration must be a JSON object.", None
        except json.JSONDecodeError as exc:
            return False, f"Invalid JSON configuration: {exc}", None

        valid, msg = self.validate_policy_config(policy.policy_type, cfg)
        if not valid:
            return False, msg, None

        pid = self.unified_repo.upsert(policy)
        self.invalidate_cache()
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=policy.policy_name,
            action="UPSERT_RESOURCE_POLICY",
            new_value=f"{policy.policy_type} {policy.scope_type}:{policy.scope_id} enabled={policy.is_enabled}",
            reason="Resource policy saved",
            result="SUCCESS",
        )
        return True, f"Policy '{policy.policy_name}' saved.", pid

    def set_unified_policy_enabled(
        self, actor_name: str, policy_id: int, enabled: bool
    ) -> Tuple[bool, str]:
        existing = self.unified_repo.get_by_id(policy_id)
        if not existing:
            return False, f"Policy ID {policy_id} not found."
        self.unified_repo.set_enabled(policy_id, enabled)
        self.invalidate_cache()
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=existing.policy_name,
            action="TOGGLE_RESOURCE_POLICY",
            old_value=str(existing.is_enabled),
            new_value=str(enabled),
            result="SUCCESS",
        )
        return True, f"Policy '{existing.policy_name}' {'enabled' if enabled else 'disabled'}."

    def delete_unified_policy(self, actor_name: str, policy_id: int) -> Tuple[bool, str]:
        existing = self.unified_repo.get_by_id(policy_id)
        if not existing:
            return False, f"Policy ID {policy_id} not found."
        self.unified_repo.delete(policy_id)
        self.invalidate_cache()
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=existing.policy_name,
            action="DELETE_RESOURCE_POLICY",
            old_value=existing.policy_type,
            result="SUCCESS",
        )
        return True, f"Policy '{existing.policy_name}' deleted."

    def get_all_unified_policies(self) -> List[ResourcePolicy]:
        return self.unified_repo.get_all(enabled_only=False)

    def get_effective_limits(self, user_id: Optional[int]) -> Dict[str, Any]:
        """Resolve effective numeric & service limits for a user.

        Precedence:
          1. Base defaults from `AppConfig` and `MemberResourcePolicy` (member -> group -> default).
          2. Active unified policies in order: GLOBAL -> ROLE -> USER (more specific overrides broader).
          3. Explicit `False` / `DENY` service flags at any matching scope are never silently re-enabled by broader scopes.
        """
        limits: Dict[str, Any] = {
            "max_connections": self.config.default_user_max_connections,
            "max_tcp_connections": self.config.default_user_max_tcp_connections,
            "max_file_transfers": self.config.default_user_max_transfers,
            "max_service_sessions": self.config.default_user_max_service_sessions,
            "max_upload_size": self.config.default_max_upload_size,
            "max_download_size": self.config.default_max_download_size,
            "max_upload_speed_bps": self.config.default_user_transfer_rate_bps,
            "max_download_speed_bps": self.config.default_user_transfer_rate_bps,
            "daily_quota_bytes": self.config.default_daily_quota_bytes,
            "weekly_quota_bytes": self.config.default_weekly_quota_bytes,
            "monthly_quota_bytes": self.config.default_monthly_quota_bytes,
            "session_timeout": self.config.default_session_timeout_seconds,
            "allow_chat": True,
            "allow_file_send": True,
            "allow_file_receive": True,
            "allow_tcp_client": True,
            "allow_tcp_server": False,
            "allow_udp": True,
        }

        role_id: Optional[int] = None
        if user_id is not None:
            member = self.member_repo.get_by_id(user_id)
            if member is not None:
                role_id = member.role_id
            legacy = self.get_effective_policy(user_id)
            limits.update({
                "max_connections": legacy.max_connections,
                "max_file_transfers": legacy.max_concurrent_transfers,
                "max_upload_size": legacy.max_file_size,
                "max_download_size": legacy.max_file_size,
                "max_upload_speed_bps": legacy.max_transfer_rate,
                "max_download_speed_bps": legacy.max_transfer_rate,
                "session_timeout": legacy.session_timeout,
                "allow_chat": bool(legacy.allow_chat),
                "allow_file_send": bool(legacy.allow_file_send),
                "allow_file_receive": bool(legacy.allow_file_receive),
                "allow_tcp_client": bool(legacy.allow_tcp_client),
                "allow_tcp_server": bool(legacy.allow_tcp_server),
                "allow_udp": bool(legacy.allow_udp),
            })

        scope_order = {
            PolicyScope.GLOBAL.value: 0,
            PolicyScope.ROLE.value: 1,
            PolicyScope.USER.value: 2,
        }
        matching: List[Tuple[int, ResourcePolicy]] = []
        for pol in self._load_active_unified_policies():
            if pol.scope_type == PolicyScope.GLOBAL.value:
                matching.append((0, pol))
            elif pol.scope_type == PolicyScope.ROLE.value and role_id is not None and pol.scope_id == role_id:
                matching.append((1, pol))
            elif pol.scope_type == PolicyScope.USER.value and user_id is not None and pol.scope_id == user_id:
                matching.append((2, pol))

        matching.sort(key=lambda item: (scope_order.get(item[1].scope_type, 0), item[1].id or 0))
        explicit_denies: set[str] = set()
        for _rank, pol in matching:
            try:
                cfg = json.loads(pol.configuration_json or "{}")
            except json.JSONDecodeError:
                continue
            for k, v in cfg.items():
                if k.startswith("allow_") and v is False:
                    explicit_denies.add(k)
                    limits[k] = False
                elif k.startswith("allow_") and k in explicit_denies:
                    # Explicit deny at a matching scope is not overridden by broader allow
                    continue
                elif v is not None:
                    limits[k] = v

        return limits
