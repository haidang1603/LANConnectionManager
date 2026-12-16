"""Chat moderation service for banning/unbanning chat, speech filtering, and rate limits."""
import logging
import re
import threading
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from database.database import DatabaseManager
from database.models import MemberResourcePolicy
from database.repository import (
    BlockRepository,
    MemberRepository,
    ResourcePolicyRepository,
    SettingsRepository,
)
from services.audit_service import AuditService

logger = logging.getLogger(__name__)

DEFAULT_FORBIDDEN_WORDS = [
    "fuck", "shit", "bitch", "asshole", "bastard",
    "địt", "đụ", "lồn", "cặc", "buồi", "đéo", "vãi lồn", "ngu si", "chết tiệt",
]
VALID_AUTO_MOD_ACTIONS = ("WARN", "MUTE", "BLOCK")


class ChatModerationService:
    """Service to handle chat bans, mutes, inappropriate speech moderation, and rate limiting."""

    def __init__(self, db: DatabaseManager, audit_service: Optional[AuditService] = None):
        self.db = db
        self.member_repo = MemberRepository(db)
        self.policy_repo = ResourcePolicyRepository(db)
        self.block_repo = BlockRepository(db)
        self.settings_repo = SettingsRepository(db)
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

    # ─── Speech Filter & Disciplinary Moderation (MUTE / BLOCK / DELETE) ─

    def _has_moderation_perm(self, actor_name: str, actor_member_id: Optional[int], perm_key: str) -> Tuple[bool, str]:
        member = (
            self.member_repo.get_by_id(actor_member_id)
            if actor_member_id is not None
            else self.member_repo.get_by_username(actor_name or "")
        )
        if member is None:
            return False, f"Unauthorized actor '{actor_name}': unknown account."
        if member.role_id == 1:
            return True, "OK"
        from services.permission_service import PermissionService
        ps = PermissionService(self.db, self.audit_service)
        ok, msg = ps.check_permission(member.id, perm_key, action=f"SPEECH_MOD_{perm_key}")
        if not ok:
            self.audit_service.log_event(
                actor_name=actor_name or member.username,
                target_name=perm_key,
                action="MODERATION_DENIED",
                reason=msg,
                result="DENIED",
            )
            return False, msg
        return True, "OK"

    def get_forbidden_words(self) -> List[str]:
        """Return configured forbidden keywords (falls back to DEFAULT_FORBIDDEN_WORDS)."""
        raw = self.settings_repo.get("chat_forbidden_words", "")
        if not raw or not raw.strip():
            return list(DEFAULT_FORBIDDEN_WORDS)
        return [w.strip().lower() for w in raw.split(",") if w.strip()]

    def set_forbidden_words(
        self, actor_name: str, words: List[str], actor_member_id: Optional[int] = None
    ) -> Tuple[bool, str]:
        """Save comma-separated forbidden speech keywords (RBAC protected)."""
        ok, msg = self._has_moderation_perm(actor_name, actor_member_id, "chat.moderate")
        if not ok:
            return False, msg
        cleaned = [w.strip().lower() for w in words if w and w.strip()]
        self.settings_repo.set("chat_forbidden_words", ", ".join(cleaned), "moderation")
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name="chat_forbidden_words",
            action="UPDATE_SPEECH_FILTER",
            new_value=f"{len(cleaned)} keywords",
            reason="Updated forbidden speech filter",
            result="SUCCESS",
        )
        return True, f"Saved {len(cleaned)} forbidden keyword(s)."

    def get_auto_mod_action(self) -> str:
        """Return automatic action on inappropriate speech: 'WARN', 'MUTE', or 'BLOCK'."""
        val = (self.settings_repo.get("chat_auto_mod_action", "WARN") or "WARN").strip().upper()
        return val if val in VALID_AUTO_MOD_ACTIONS else "WARN"

    def set_auto_mod_action(
        self, actor_name: str, action: str, actor_member_id: Optional[int] = None
    ) -> Tuple[bool, str]:
        """Set automatic moderation action on inappropriate speech."""
        ok, msg = self._has_moderation_perm(actor_name, actor_member_id, "chat.moderate")
        if not ok:
            return False, msg
        act = (action or "").strip().upper()
        if act not in VALID_AUTO_MOD_ACTIONS:
            return False, f"Invalid action '{action}'. Must be one of {VALID_AUTO_MOD_ACTIONS}."
        self.settings_repo.set("chat_auto_mod_action", act, "moderation")
        self.audit_service.log_event(
            actor_name=actor_name,
            target_name="chat_auto_mod_action",
            action="UPDATE_AUTO_MOD",
            new_value=act,
            reason="Updated automatic speech moderation policy",
            result="SUCCESS",
        )
        return True, f"Auto-moderation policy set to {act}."

    def check_message_content(self, message: str) -> Tuple[bool, Optional[str]]:
        """Check whether message contains any forbidden keyword. Returns (is_clean, matched_word)."""
        text = (message or "").strip().lower()
        if not text:
            return True, None
        for kw in self.get_forbidden_words():
            if not kw:
                continue
            if " " in kw:
                if kw in text:
                    return False, kw
            else:
                if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", text):
                    return False, kw
        return True, None

    def moderate_inappropriate_speech(
        self,
        actor_name: str,
        target_username: str,
        action: str,
        reason: str = "",
        message_snippet: str = "",
        actor_member_id: Optional[int] = None,
        chat_server=None,
    ) -> Tuple[bool, str]:
        """Enforce MUTE, BLOCK, or DELETE on a user for inappropriate chat speech."""
        act = (action or "").strip().upper()
        perm_map = {
            "MUTE": "chat.moderate",
            "BLOCK": "member.block",
            "DELETE": "member.manage",
        }
        if act not in perm_map:
            return False, f"Unsupported moderation action: {action}"

        ok, auth_msg = self._has_moderation_perm(actor_name, actor_member_id, perm_map[act])
        if not ok:
            return False, auth_msg

        clean_target = (target_username or "").strip()
        target = self.member_repo.get_by_username(clean_target)
        if target is None:
            return False, f"Member '{clean_target}' not found."
        if target.username == "admin":
            return False, "Cannot mute, block, or delete the primary Administrator account."
        if target.username == actor_name:
            return False, "Cannot apply speech moderation against your own active account."

        final_reason = (reason or "").strip() or "Inappropriate speech in LAN Chat"
        snippet = (message_snippet or "").strip()[:120]

        if act == "MUTE":
            res_ok, res_msg = self.ban_chat(actor_name, target.id, final_reason)
            if res_ok and chat_server is not None:
                chat_server.notify_user_policy(clean_target, False, final_reason)
        elif act == "BLOCK":
            from services.block_service import BlockManagementService
            bs = BlockManagementService(self.db, self.audit_service)
            res_ok, res_msg = bs.block_member(
                actor_name, target.id, final_reason, block_type="PERMANENT"
            )
            if res_ok and chat_server is not None:
                chat_server.kick_user(clean_target, final_reason)
        else:  # DELETE
            from services.member_service import MemberService
            ms = MemberService(self.db, self.audit_service)
            res_ok, res_msg = ms.delete_member(actor_name, target.id, reason=final_reason)
            if res_ok and chat_server is not None:
                chat_server.kick_user(clean_target, final_reason)

        if res_ok:
            self.audit_service.log_event(
                actor_name=actor_name,
                target_name=clean_target,
                action=f"CHAT_SPEECH_{act}",
                new_value=snippet,
                reason=final_reason,
                result="SUCCESS",
            )
            try:
                from app.constants import EventSeverity
                from services.network_event_service import NetworkEventService
                NetworkEventService(self.db).record_event(
                    event_type=f"CHAT_SPEECH_{act}",
                    severity=EventSeverity.WARNING.value,
                    title=f"Chat Speech Moderation ({act}): {clean_target}",
                    description=f"Actor={actor_name}; Reason={final_reason}" + (f"; Snippet='{snippet}'" if snippet else ""),
                    device_label=clean_target,
                )
            except Exception:
                pass

        return res_ok, res_msg
