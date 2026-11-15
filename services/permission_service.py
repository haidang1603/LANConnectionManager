"""
services/permission_service.py - Phase 04 Network Service Permissions & RBAC
evaluator with explicit ALLOW/DENY overrides, deny-by-default, and audit logging.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from app.constants import PermissionEffect
from database.database import DatabaseManager
from database.repository import MemberRepository, UserPermissionRepository
from services.audit_service import AuditService


class PermissionService:
    """Authoritative RBAC + explicit ALLOW/DENY service permission evaluator."""

    def __init__(self, db: DatabaseManager, audit_service: Optional[AuditService] = None):
        self.db = db
        self._member_repo = MemberRepository(db)
        self._perm_repo = UserPermissionRepository(db)
        self._audit = audit_service or AuditService(db)

    def check_permission(
        self,
        user_id: Optional[int],
        permission_key: str,
        action: str = "",
        resource: str = "",
        audit_denied: bool = True,
        audit_allowed: bool = False,
    ) -> Tuple[bool, str]:
        """Evaluate whether `user_id` is authorized for `permission_key`.

        Precedence (deny-by-default):
          1. Invalid / missing user -> DENY.
          2. Explicit USER DENY -> DENY.
          3. Explicit ROLE DENY -> DENY (not overridden by broader allow rules).
          4. Explicit USER ALLOW -> ALLOW.
          5. Explicit ROLE ALLOW -> ALLOW.
          6. Base `role_permissions` grant -> ALLOW.
          7. Default -> DENY.
        """
        if user_id is None:
            reason = f"Authentication required for '{permission_key}'."
            if audit_denied:
                self._audit.log_event(
                    actor_name="ANONYMOUS",
                    target_name=resource or permission_key,
                    action=action or f"PERM:{permission_key}",
                    reason=reason,
                    result="DENIED",
                )
            return False, reason

        member = self._member_repo.get_by_id(user_id)
        if member is None:
            reason = f"Unknown user ID {user_id}."
            if audit_denied:
                self._audit.log_event(
                    actor_name=f"uid:{user_id}",
                    target_name=resource or permission_key,
                    action=action or f"PERM:{permission_key}",
                    reason=reason,
                    result="DENIED",
                )
            return False, reason

        if member.is_blocked or member.status == "BLOCKED":
            reason = f"Account '{member.username}' is blocked."
            if audit_denied:
                self._audit.log_event(
                    actor_name=member.username,
                    target_name=resource or permission_key,
                    action=action or f"PERM:{permission_key}",
                    reason=reason,
                    result="DENIED",
                )
            return False, reason

        user_overrides = {o.permission_key: o.effect for o in self._perm_repo.get_for_user(user_id)}
        role_overrides = {o.permission_key: o.effect for o in self._perm_repo.get_for_role(member.role_id)}
        role_base = set(self._perm_repo.get_role_base_permissions(member.role_id))

        allowed = False
        reason = "OK"

        if user_overrides.get(permission_key) == PermissionEffect.DENY.value:
            allowed = False
            reason = f"Explicit user DENY on '{permission_key}'."
        elif role_overrides.get(permission_key) == PermissionEffect.DENY.value:
            allowed = False
            reason = f"Explicit role DENY on '{permission_key}'."
        elif user_overrides.get(permission_key) == PermissionEffect.ALLOW.value:
            allowed = True
        elif role_overrides.get(permission_key) == PermissionEffect.ALLOW.value:
            allowed = True
        elif permission_key in role_base:
            allowed = True
        else:
            allowed = False
            reason = f"Permission '{permission_key}' is not granted to role '{member.role_name}'."

        if (allowed and audit_allowed) or (not allowed and audit_denied):
            self._audit.log_event(
                actor_name=member.username,
                target_name=resource or permission_key,
                action=action or f"PERM:{permission_key}",
                new_value="ALLOW" if allowed else "DENY",
                reason=reason,
                result="SUCCESS" if allowed else "DENIED",
            )

        return allowed, reason

    def get_effective_permissions(self, user_id: int) -> Dict[str, bool]:
        """Return a mapping of all known permission keys -> effective boolean for `user_id`."""
        rows = self.db.fetch_all("SELECT permission_key FROM permissions ORDER BY id ASC")
        result: Dict[str, bool] = {}
        for r in rows:
            key = r["permission_key"]
            ok, _ = self.check_permission(user_id, key, audit_denied=False, audit_allowed=False)
            result[key] = ok
        return result

    def set_user_override(
        self, actor_name: str, user_id: int, permission_key: str, effect: str
    ) -> Tuple[bool, str]:
        member = self._member_repo.get_by_id(user_id)
        if not member:
            return False, f"User ID {user_id} not found."
        eff = effect.upper()
        if eff not in (PermissionEffect.ALLOW.value, PermissionEffect.DENY.value):
            return False, "Effect must be ALLOW or DENY."
        self._perm_repo.set_override(permission_key, eff, user_id=user_id)
        self._audit.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="SET_USER_PERMISSION",
            new_value=f"{permission_key}={eff}",
            reason="Administrator updated user permission override",
            result="SUCCESS",
        )
        return True, f"Set {permission_key}={eff} for {member.username}."

    def set_role_override(
        self, actor_name: str, role_id: int, permission_key: str, effect: str
    ) -> Tuple[bool, str]:
        eff = effect.upper()
        if eff not in (PermissionEffect.ALLOW.value, PermissionEffect.DENY.value):
            return False, "Effect must be ALLOW or DENY."
        self._perm_repo.set_override(permission_key, eff, role_id=role_id)
        self._audit.log_event(
            actor_name=actor_name,
            target_name=f"Role:{role_id}",
            action="SET_ROLE_PERMISSION",
            new_value=f"{permission_key}={eff}",
            reason="Administrator updated role permission override",
            result="SUCCESS",
        )
        return True, f"Set {permission_key}={eff} for role {role_id}."

    def grant_role_permission(self, actor_name: str, role_id: int, permission_key: str) -> None:
        self._perm_repo.grant_role_base_permission(role_id, permission_key)
        self._perm_repo.clear_override(permission_key, role_id=role_id)
        self._audit.log_event(
            actor_name=actor_name,
            target_name=f"Role:{role_id}",
            action="GRANT_ROLE_PERMISSION",
            new_value=permission_key,
            result="SUCCESS",
        )

    def revoke_role_permission(self, actor_name: str, role_id: int, permission_key: str) -> None:
        self._perm_repo.revoke_role_base_permission(role_id, permission_key)
        self._audit.log_event(
            actor_name=actor_name,
            target_name=f"Role:{role_id}",
            action="REVOKE_ROLE_PERMISSION",
            old_value=permission_key,
            result="SUCCESS",
        )
