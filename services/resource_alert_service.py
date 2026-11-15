"""
services/resource_alert_service.py - Phase 04 resource threshold & policy violation
alert evaluation with deduplication.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from app.config import AppConfig
from database.database import DatabaseManager
from database.models import ResourceEvent
from database.repository import ResourceEventRepository


class ResourceAlertService:
    """Evaluates resource usage thresholds and persists deduplicated alerts."""

    def __init__(self, db: DatabaseManager, config: Optional[AppConfig] = None):
        self.db = db
        self.config = config or AppConfig()
        self._repo = ResourceEventRepository(db)

    def record_alert(
        self,
        event_type: str,
        resource_type: str,
        resource_value: float,
        threshold_value: float,
        severity: str = "WARNING",
        message: str = "",
        user_id: Optional[int] = None,
        dedup_key: Optional[str] = None,
        dedup_window_seconds: Optional[int] = None,
    ) -> Optional[ResourceEvent]:
        window = (
            dedup_window_seconds
            if dedup_window_seconds is not None
            else int(getattr(self.config, "resource_alert_dedup_window", 300))
        )
        key = dedup_key or f"{event_type}:{resource_type}:{user_id or 'global'}"
        if window > 0:
            since = (datetime.now(timezone.utc) - timedelta(seconds=window)).strftime("%Y-%m-%dT%H:%M:%SZ")
            if self._repo.find_recent_by_dedup_key(key, since) is not None:
                return None

        ev = ResourceEvent(
            user_id=user_id,
            event_type=event_type,
            resource_type=resource_type,
            resource_value=float(resource_value),
            threshold_value=float(threshold_value),
            severity=severity,
            message=message,
            dedup_key=key,
            created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        ev.id = self._repo.add(ev)
        return ev

    def check_connection_threshold(self, active_count: int, max_count: int) -> Optional[ResourceEvent]:
        if max_count <= 0:
            return None
        pct = (active_count / max_count) * 100.0
        thresh = float(getattr(self.config, "resource_alert_connection_pct", 80.0))
        if pct >= thresh:
            sev = "CRITICAL" if pct >= 95.0 else "WARNING"
            return self.record_alert(
                event_type="CONNECTION_THRESHOLD_EXCEEDED",
                resource_type="CONNECTIONS",
                resource_value=pct,
                threshold_value=thresh,
                severity=sev,
                message=f"Active connections at {pct:.1f}% ({active_count}/{max_count})",
                dedup_key=f"CONN_THRESH:{sev}",
            )
        return None

    def check_quota_threshold(
        self, user_id: int, used_bytes: int, quota_bytes: int, period_type: str
    ) -> Optional[ResourceEvent]:
        if quota_bytes <= 0:
            return None
        pct = (used_bytes / quota_bytes) * 100.0
        thresh = float(getattr(self.config, "resource_alert_quota_pct", 85.0))
        if pct >= thresh:
            sev = "CRITICAL" if pct >= 100.0 else "WARNING"
            return self.record_alert(
                event_type="QUOTA_THRESHOLD_EXCEEDED",
                resource_type=f"QUOTA_{period_type}",
                resource_value=pct,
                threshold_value=thresh,
                severity=sev,
                message=f"User {user_id} {period_type} quota at {pct:.1f}% ({used_bytes}/{quota_bytes} bytes)",
                user_id=user_id,
                dedup_key=f"QUOTA_THRESH:{user_id}:{period_type}:{sev}",
            )
        return None

    def get_recent_alerts(self, limit: int = 200, severity: Optional[str] = None) -> List[ResourceEvent]:
        return self._repo.get_recent(limit=limit, severity=severity)
