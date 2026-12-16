"""Block management service for temporary and permanent application blocking."""
import logging
from typing import List, Optional, Tuple
from datetime import datetime, timedelta

from database.database import DatabaseManager
from database.repository import BlockRepository, DeviceBlockRepository, MemberRepository
from database.models import MemberBlock
from services.audit_service import AuditService

logger = logging.getLogger(__name__)


class BlockManagementService:
    """Service to handle application-level member and device blocks."""

    def __init__(self, db: DatabaseManager, audit_service: Optional[AuditService] = None):
        self.db = db
        self.block_repo = BlockRepository(db)
        self.device_block_repo = DeviceBlockRepository(db)
        self.member_repo = MemberRepository(db)
        self.audit_service = audit_service or AuditService(db)

    def block_member(self, actor_name: str, member_id: int, reason: str,
                     block_type: str = "PERMANENT",
                     duration_minutes: int = 0) -> Tuple[bool, str]:
        """Block a member from accessing application services.

        Args:
            actor_name: Administrator performing the block.
            member_id: Target member ID.
            reason: Reason for the block.
            block_type: 'PERMANENT' or 'TEMPORARY'.
            duration_minutes: Duration in minutes if block_type == 'TEMPORARY'.

        Returns:
            (success: bool, message: str)
        """
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member with ID {member_id} not found."

        # Do not allow blocking Administrator 1 by standard rules
        if member.role_id == 1 and member.username == "admin":
            return False, "Cannot block the primary Administrator account."

        expires_at = None
        if block_type.upper() == "TEMPORARY":
            if duration_minutes <= 0:
                duration_minutes = 60  # Default 1 hour
            now = datetime.now()
            expires_at = (now + timedelta(minutes=duration_minutes)).strftime("%Y-%m-%d %H:%M:%S")

        block = MemberBlock(
            member_id=member_id,
            block_type=block_type.upper(),
            reason=reason or "Administrative block",
            created_by=actor_name,
            created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            expires_at=expires_at,
            active=True
        )

        # Deactivate any previous blocks
        self.block_repo.unblock(member_id)
        # Add new block
        self.block_repo.add_block(block)
        # Update member status
        self.member_repo.update_status(member_id, "BLOCKED")

        action_desc = f"BLOCK_{block_type.upper()}"
        details = f"Duration: {duration_minutes}m, Expires: {expires_at}" if expires_at else "Permanent"
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action=action_desc,
            old_value=member.status,
            new_value="BLOCKED",
            reason=f"{reason} ({details})",
            result="SUCCESS"
        )
        logger.info("Member %s blocked by %s: %s", member.username, actor_name, details)
        return True, f"Member '{member.username}' has been blocked ({block_type.lower()})."

    def unblock_member(self, actor_name: str, member_id: int, reason: str = "") -> Tuple[bool, str]:
        """Unblock a member.

        Args:
            actor_name: Administrator performing unblock.
            member_id: Target member ID.
            reason: Optional unblock reason.

        Returns:
            (success: bool, message: str)
        """
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member with ID {member_id} not found."

        self.block_repo.unblock(member_id)
        self.member_repo.update_status(member_id, "OFFLINE")

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="UNBLOCK",
            old_value="BLOCKED",
            new_value="OFFLINE",
            reason=reason or "Administrator unblocked member",
            result="SUCCESS"
        )
        logger.info("Member %s unblocked by %s", member.username, actor_name)
        return True, f"Member '{member.username}' has been unblocked."

    def is_blocked(self, member_id: int) -> bool:
        """Check if a member is currently blocked (auto-expires temporary blocks)."""
        blocked = self.block_repo.is_member_blocked(member_id)
        return blocked

    def get_active_block(self, member_id: int) -> Optional[MemberBlock]:
        """Get active block record for a member."""
        return self.block_repo.get_active_block(member_id)

    def get_all_blocks(self, active_only: bool = True) -> List[MemberBlock]:
        """Retrieve all blocks."""
        return self.block_repo.get_all_blocks(active_only=active_only)

    # ─── Application-Level Device / IP Blocking ─────────────────────────────

    def block_device(
        self,
        actor_name: str,
        ip_address: str,
        mac_address: str = "",
        device_id: Optional[int] = None,
        reason: str = "",
    ) -> Tuple[bool, str]:
        """Block a device IP from application-level LAN services (Chat / File Transfer)."""
        clean_ip = (ip_address or "").strip()
        if not clean_ip:
            return False, "IP address is required to block a device."
        if clean_ip in ("127.0.0.1", "::1"):
            return False, "Cannot block localhost loopback address."

        self.device_block_repo.block_device(
            ip_address=clean_ip,
            mac_address=mac_address,
            device_id=device_id,
            reason=reason or "Blocked by administrator",
            blocked_by=actor_name,
        )
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=clean_ip,
            action="BLOCK_DEVICE",
            old_value="ALLOWED",
            new_value="BLOCKED",
            reason=reason or "Application-level device block",
            result="SUCCESS",
        )
        return True, f"Device {clean_ip} blocked from LAN application services."

    def unblock_device(self, actor_name: str, ip_address: str, reason: str = "") -> Tuple[bool, str]:
        """Unblock a previously blocked device IP."""
        clean_ip = (ip_address or "").strip()
        if not clean_ip:
            return False, "IP address is required."
        self.device_block_repo.unblock_device(clean_ip)
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=clean_ip,
            action="UNBLOCK_DEVICE",
            old_value="BLOCKED",
            new_value="ALLOWED",
            reason=reason or "Administrator unblocked device",
            result="SUCCESS",
        )
        return True, f"Device {clean_ip} has been unblocked."

    def is_device_blocked(self, ip_address: str) -> bool:
        """Check whether an IP address is blocked at the application level."""
        return self.device_block_repo.is_ip_blocked((ip_address or "").strip())

    def get_blocked_devices(self) -> List[dict]:
        """Return all active device IP blocks."""
        return self.device_block_repo.get_active_blocks()
