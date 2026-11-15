"""Audit service for logging administrative and security actions."""
import logging
from typing import List, Optional
from datetime import datetime

from database.database import DatabaseManager
from database.repository import AuditRepository
from database.models import AuditLog

logger = logging.getLogger(__name__)


class AuditService:
    """Service for recording and querying administrative audit trails."""

    def __init__(self, db: DatabaseManager):
        self.audit_repo = AuditRepository(db)

    def log_event(self, actor_name: str, target_name: str, action: str,
                  old_value: str = "", new_value: str = "",
                  reason: str = "", result: str = "SUCCESS") -> int:
        """Record an audit event.

        Args:
            actor_name: Username or identifier of the person/service performing the action.
            target_name: Affected username, device, or resource.
            action: Category or type of action (e.g. ROLE_CHANGE, CHAT_BAN, BLOCK, POLICY_UPDATE).
            old_value: Previous value before change.
            new_value: New value after change.
            reason: Justification or note for the action.
            result: SUCCESS or FAILED.

        Returns:
            Row ID of the created audit log.
        """
        log = AuditLog(
            actor_name=actor_name or "SYSTEM",
            target_name=target_name or "",
            action=action,
            old_value=str(old_value) if old_value else "",
            new_value=str(new_value) if new_value else "",
            reason=reason or "",
            result=result or "SUCCESS",
            created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        )
        log_id = self.audit_repo.add(log)
        logger.info(
            "AUDIT [%s] Actor: %s | Target: %s | Action: %s | Result: %s",
            log.created_at, actor_name, target_name, action, result
        )
        return log_id

    def get_recent_logs(self, limit: int = 100, action: Optional[str] = None,
                        search: Optional[str] = None) -> List[AuditLog]:
        """Retrieve recent audit logs with optional filters."""
        return self.audit_repo.get_recent(limit=limit, action=action, search=search)

    def get_total_count(self) -> int:
        """Get total number of audit logs."""
        return self.audit_repo.count()
