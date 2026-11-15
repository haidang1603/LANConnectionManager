"""Chat moderation service for banning/unbanning chat and enforcing message rate limits."""
import time
import logging
import threading
from typing import Optional, Tuple, Dict, List
from collections import defaultdict

from database.database import DatabaseManager
from database.repository import MemberRepository, ResourcePolicyRepository, BlockRepository
from database.models import MemberResourcePolicy
from services.audit_service import AuditService

logger = logging.getLogger(__name__)


class ChatModerationService:
    """Service to handle chat bans, mutes, and real-time message rate limiting."""

    def __init__(self, db: DatabaseManager, audit_service: Optional[AuditService] = None):
        self.db = db
        self.member_repo = MemberRepository(db)
        self.policy_repo = ResourcePolicyRepository(db)
        self.block_repo = BlockRepository(db)
        self.audit_service = audit_service or AuditService(db)

        # Rate limiting: sender_key -> list of float timestamps
        self._rate_limits: Dict[str, List[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def ban_chat(self, actor_name: str, member_id: int, reason: str = "") -> Tuple[bool, str]:
        """Mute / ban a member from using chat."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} not found."

        if member.role_id == 1 and member.username == "admin":
            return False, "Cannot ban chat for the primary Administrator."

        # Fetch current effective policy or create a member override
        policy = self.policy_repo.get_effective_policy(member_id)
        policy.member_id = member_id
        policy.allow_chat = False
        policy.updated_by = actor_name
        self.policy_repo.upsert_for_member(policy)

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="CHAT_BAN",
            old_value="allow_chat=True",
            new_value="allow_chat=False",
            reason=reason or "Administrator banned member from chat",
            result="SUCCESS"
        )
        logger.info("Chat banned for %s by %s: %s", member.username, actor_name, reason)
        return True, f"Member '{member.username}' has been banned from chat."

    def unban_chat(self, actor_name: str, member_id: int, reason: str = "") -> Tuple[bool, str]:
        """Unmute / unban chat for a member."""
        member = self.member_repo.get_by_id(member_id)
        if not member:
            return False, f"Member ID {member_id} not found."

        policy = self.policy_repo.get_effective_policy(member_id)
        policy.member_id = member_id
        policy.allow_chat = True
        policy.updated_by = actor_name
        self.policy_repo.upsert_for_member(policy)

        self.audit_service.log_event(
            actor_name=actor_name,
            target_name=member.username,
            action="CHAT_UNBAN",
            old_value="allow_chat=False",
            new_value="allow_chat=True",
            reason=reason or "Administrator restored chat access",
            result="SUCCESS"
        )
        logger.info("Chat unbanned for %s by %s", member.username, actor_name)
        return True, f"Chat access restored for '{member.username}'."

    def is_chat_allowed(self, member_id: int) -> Tuple[bool, str]:
        """Verify if member is allowed to chat (checking blocks and policies)."""
        if self.block_repo.is_member_blocked(member_id):
            return False, "You are blocked from using application services."

        policy = self.policy_repo.get_effective_policy(member_id)
        if not policy.allow_chat:
            return False, "You are currently muted/banned from chatting."

        return True, "OK"

    def check_rate_limit(self, sender_key: str, max_messages: int = 5,
                         window_seconds: float = 3.0) -> Tuple[bool, str]:
        """Check if sender has exceeded message rate limit (e.g. 5 msgs in 3s).

        Args:
            sender_key: Unique identifier (username or IP:port).
            max_messages: Allowed messages in window.
            window_seconds: Time window in seconds.

        Returns:
            (allowed: bool, message: str)
        """
        now = time.time()
        with self._lock:
            timestamps = self._rate_limits[sender_key]
            # Discard timestamps outside window
            cutoff = now - window_seconds
            timestamps = [t for t in timestamps if t > cutoff]
            self._rate_limits[sender_key] = timestamps

            if len(timestamps) >= max_messages:
                return False, f"Rate limit exceeded. Please wait a moment before sending more messages."

            timestamps.append(now)
            return True, "OK"
