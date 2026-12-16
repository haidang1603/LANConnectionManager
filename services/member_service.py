"""Member management, authentication, and RBAC service."""
import hashlib
import secrets
import logging
from typing import Optional, Tuple, List, Dict
from datetime import datetime, timedelta

from database.database import DatabaseManager
from database.repository import MemberRepository, RoleRepository, SessionRepository, BlockRepository
from database.models import Member, Role, Session
from services.audit_service import AuditService

logger = logging.getLogger(__name__)


class MemberService:
    """Service to handle member accounts, authentication, RBAC, and online status."""

    def __init__(self, db: DatabaseManager, audit_service: Optional[AuditService] = None):
        self.db = db
        self.member_repo = MemberRepository(db)
        self.role_repo = RoleRepository(db)
        self.session_repo = SessionRepository(db)
        self.block_repo = BlockRepository(db)
        self.audit_service = audit_service or AuditService(db)

    @staticmethod
    def hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
        """Hash a password with PBKDF2-HMAC-SHA256 and salt."""
        if salt is None:
            salt = secrets.token_hex(16)
        pwd_hash = hashlib.pbkdf2_hmac(
            'sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000
        ).hex()
        return pwd_hash, salt

    def register_member(self, username: str, display_name: str, password: str,
                        role_id: int = 2, group_id: int = 2,
                        actor_name: str = "SYSTEM") -> Tuple[bool, str, Optional[Member]]:
        """Register a new member."""
        username = username.strip()
        if not username or len(username) < 3:
            return False, "Username must be at least 3 characters.", None

        if self.member_repo.get_by_username(username):
            return False, f"Username '{username}' is already taken.", None

        if not password or len(password) < 4:
            return False, "Password must be at least 4 characters.", None

        pwd_hash, salt = self.hash_password(password)
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        member = Member(
            username=username,
            display_name=display_name.strip() or username,
            password_hash=pwd_hash,
            salt=salt,
            role_id=role_id,
            group_id=group_id,
            status="OFFLINE",
            created_at=now,
            last_seen=now
        )
        member_id = self.member_repo.create(member)
        member.id = member_id

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=username,
            action="MEMBER_REGISTER",
            old_value="",
            new_value=f"Role:{role_id}, Group:{group_id}",
            reason="New member account registered",
            result="SUCCESS"
        )
        logger.info("New member registered: %s (ID: %d)", username, member_id)
        return True, "Member registered successfully.", member

    def authenticate(self, username: str, password: str,
                     ip_address: str = "", hostname: str = "") -> Tuple[bool, str, Optional[Member], Optional[str]]:
        """Authenticate member and generate a secure session token.

        Returns:
            (success: bool, message: str, member: Optional[Member], token: Optional[str])
        """
        member = self.member_repo.get_by_username(username.strip())
        if not member:
            return False, "Invalid username or password.", None, None

        # Verify password
        expected_hash, _ = self.hash_password(password, member.salt)
        if expected_hash != member.password_hash:
            self.audit_service.log_event(
                actor_name=username,
                target_name=username,
                action="AUTH_FAILED",
                reason="Invalid credentials",
                result="FAILED"
            )
            return False, "Invalid username or password.", None, None

        # Check if member is disabled
        if (member.status or "").upper() == "DISABLED":
            self.audit_service.log_event(
                actor_name=username,
                target_name=username,
                action="AUTH_REJECTED",
                reason="Account disabled",
                result="FAILED"
            )
            return False, "Account is disabled by administrator.", None, None

        # Check if member is blocked
        if self.block_repo.is_member_blocked(member.id):
            active_block = self.block_repo.get_active_block(member.id)
            reason = active_block.reason if active_block else "Administrative restriction"
            self.audit_service.log_event(
                actor_name=username,
                target_name=username,
                action="AUTH_REJECTED",
                reason=f"Blocked: {reason}",
                result="FAILED"
            )
            return False, f"Access blocked: {reason}", None, None

        # Create session token
        token = secrets.token_hex(24)
        expires_at = (datetime.now() + timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        self.session_repo.create(token, member.id, expires_at)

        # Update presence
        self.member_repo.update_status(member.id, "ONLINE", last_ip=ip_address, last_hostname=hostname)
        member.status = "ONLINE"
        member.last_ip = ip_address
        member.last_hostname = hostname

        self.audit_service.log_event(
            actor_name=username,
            target_name=username,
            action="LOGIN",
            new_value=f"IP: {ip_address}",
            reason="User logged in successfully",
            result="SUCCESS"
        )
        return True, "Authentication successful.", member, token

    def validate_session(self, token: str) -> Tuple[bool, Optional[Member]]:
        """Validate an existing session token."""
        if not token:
            return False, None
        session = self.session_repo.get(token)
        if not session:
            return False, None

        # Verify not blocked
        if self.block_repo.is_member_blocked(session.member_id):
            return False, None

        member = self.member_repo.get_by_id(session.member_id)
        return (member is not None), member

    def logout(self, token: str) -> None:
        """Terminate a session and set member to offline."""
        session = self.session_repo.get(token)
        if session:
            self.session_repo.delete(token)
            self.member_repo.update_status(session.member_id, "OFFLINE")
            self.audit_service.log_event(
                actor_name=session.username,
                target_name=session.username,
                action="LOGOUT",
                reason="User logged out",
                result="SUCCESS"
            )

    def assign_role(self, actor_name: str, member_id: int, new_role_id: int,
                    reason: str = "") -> Tuple[bool, str]:
        """Change a member's role (Administrator or Member)."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} not found."

        # Prevent demoting the primary admin
        if member.username == "admin" and new_role_id != 1:
            return False, "Cannot change the role of the primary Administrator."

        old_role = member.role_name
        self.member_repo.update_role(member_id, new_role_id)
        new_role_obj = self.role_repo.get_by_id(new_role_id)
        new_role_name = new_role_obj.name if new_role_obj else str(new_role_id)

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="CHANGE_ROLE",
            old_value=old_role,
            new_value=new_role_name,
            reason=reason or "Administrator changed role",
            result="SUCCESS"
        )
        logger.info("Role of %s changed from %s to %s by %s",
                    member.username, old_role, new_role_name, actor_name)
        return True, f"Role for '{member.username}' changed to {new_role_name}."

    def assign_group(self, actor_name: str, member_id: int, new_group_id: int,
                     reason: str = "") -> Tuple[bool, str]:
        """Change a member's assigned group."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} not found."

        old_group = member.group_name
        self.member_repo.update_group(member_id, new_group_id)

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="CHANGE_GROUP",
            old_value=old_group,
            new_value=f"Group ID {new_group_id}",
            reason=reason or "Administrator reassigned group",
            result="SUCCESS"
        )
        return True, f"Group for '{member.username}' updated."

    def update_presence(self, member_id: int, status: str,
                        ip: str = "", hostname: str = "") -> None:
        """Update online/offline status and network addresses."""
        self.member_repo.update_status(member_id, status, last_ip=ip, last_hostname=hostname)

    def get_member(self, member_id: int) -> Optional[Member]:
        """Get member by ID."""
        return self.member_repo.get_by_id(member_id)

    def get_member_by_username(self, username: str) -> Optional[Member]:
        """Get member by username."""
        return self.member_repo.get_by_username(username)

    def get_all_members(self, search: Optional[str] = None,
                        status: Optional[str] = None) -> List[Member]:
        """Get all members with optional filters."""
        return self.member_repo.get_all(search=search, status=status)

    def get_roles(self) -> List[Role]:
        """Get all roles."""
        return self.role_repo.get_all()

    def has_permission(self, member_id: int, permission_key: str) -> bool:
        """Check if a member has a specific permission."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False
        # If user is blocked, all permissions are denied
        if self.block_repo.is_member_blocked(member_id):
            return False
        return self.role_repo.has_permission(member.role_id, permission_key)

    def is_admin(self, member_id: int) -> bool:
        """Check if member has role Administrator (role_id == 1)."""
        member = self.member_repo.get_by_id(member_id)
        return bool(member and member.role_id == 1)

    def get_member_stats(self) -> Dict[str, int]:
        """Compute member statistics for the admin dashboard."""
        return {
            "total": self.member_repo.count(),
            "online": self.member_repo.count(status="ONLINE"),
            "offline": self.member_repo.count(status="OFFLINE"),
            "blocked": self.member_repo.count_blocked(),
            "chat_restricted": self.member_repo.count_chat_restricted()
        }

    def edit_member(
        self,
        actor_name: str,
        member_id: int,
        display_name: Optional[str] = None,
        new_password: Optional[str] = None,
        status: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Edit an existing member's display name, optional password, or status."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} not found."

        old_summary = f"name={member.display_name}, status={member.status}"
        if display_name is not None and display_name.strip():
            member.display_name = display_name.strip()
        if status is not None and status.strip():
            new_st = status.strip().upper()
            if member.username == "admin" and new_st == "DISABLED":
                return False, "Cannot disable the primary Administrator account."
            member.status = new_st

        self.member_repo.update(member)

        if new_password:
            if len(new_password) < 4:
                return False, "Password must be at least 4 characters."
            pw_hash, salt = self.hash_password(new_password)
            self.member_repo.update_password(member_id, pw_hash, salt)

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="EDIT_MEMBER",
            old_value=old_summary,
            new_value=f"name={member.display_name}, status={member.status}",
            reason="Administrator updated account details",
            result="SUCCESS",
        )
        return True, f"Member '{member.username}' updated successfully."

    def set_member_disabled(
        self,
        actor_name: str,
        member_id: int,
        disabled: bool,
        reason: str = "",
    ) -> Tuple[bool, str]:
        """Disable or enable a member account and revoke active sessions when disabled."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} not found."
        if disabled and member.username == "admin":
            return False, "Cannot disable the primary Administrator account."

        old_status = member.status
        new_status = "DISABLED" if disabled else "OFFLINE"
        self.member_repo.update_status(member_id, new_status)
        if disabled:
            self.session_repo.delete_for_member(member_id)

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="DISABLE_MEMBER" if disabled else "ENABLE_MEMBER",
            old_value=old_status,
            new_value=new_status,
            reason=reason or ("Account disabled" if disabled else "Account enabled"),
            result="SUCCESS",
        )
        state_word = "disabled" if disabled else "enabled"
        return True, f"Member '{member.username}' has been {state_word}."

    def delete_member(
        self,
        actor_name: str,
        member_id: int,
        reason: str = "",
    ) -> Tuple[bool, str]:
        """Delete a non-primary member account safely."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} not found."
        if member.username == "admin":
            return False, "Cannot delete the primary Administrator account."
        if member.username == actor_name:
            return False, "Cannot delete your own currently active account."

        deleted = self.member_repo.delete(member_id)
        if not deleted:
            return False, f"Failed to delete member '{member.username}'."

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="DELETE_MEMBER",
            old_value=member.username,
            new_value="DELETED",
            reason=reason or "Administrator deleted member account",
            result="SUCCESS",
        )
        return True, f"Member '{member.username}' deleted."
