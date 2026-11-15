"""
services/network_event_service.py - Network event persistence, deduplication,
unread alert tracking, and optional audit log integration.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Callable, List, Optional

from app.config import AppConfig
from app.constants import EventSeverity
from database.database import DatabaseManager as Database
from database.models import NetworkEvent
from database.repository import NetworkEventRepository


class NetworkEventService:
    """Manages network events and notifications with deduplication."""

    def __init__(
        self,
        db: Database,
        config: Optional[AppConfig] = None,
        on_event_created: Optional[Callable[[NetworkEvent], None]] = None,
    ):
        self._repo = NetworkEventRepository(db)
        self._config = config or AppConfig()
        self._on_event_created = on_event_created

    def create_event(
        self,
        event_type: str,
        message: str,
        severity: str = EventSeverity.INFO.value,
        device_id: Optional[int] = None,
        ip_address: str = "",
        details: str = "",
        dedup_key: str = "",
        dedup_window_seconds: Optional[int] = None,
    ) -> Optional[NetworkEvent]:
        """Persist a new network event unless an identical dedup_key occurred recently."""
        window = (
            dedup_window_seconds
            if dedup_window_seconds is not None
            else int(getattr(self._config, "event_dedup_window", 300))
        )
        key = dedup_key or f"{event_type}:{device_id or ip_address or 'global'}"

        if window > 0:
            since = (datetime.now() - timedelta(seconds=window)).isoformat()
            existing = self._repo.find_recent_by_dedup_key(key, since)
            if existing is not None:
                return None

        event = NetworkEvent(
            device_id=device_id,
            device_label=ip_address or "",
            event_type=event_type,
            severity=severity,
            title=message,
            description=details or "",
            is_read=False,
            dedup_key=key,
            created_at=datetime.now().isoformat(),
        )
        event.id = self._repo.add(event)
        if self._on_event_created is not None:
            try:
                self._on_event_created(event)
            except Exception:
                pass
        return event

    def get_events(
        self,
        severity: Optional[str] = None,
        event_type: Optional[str] = None,
        device_id: Optional[int] = None,
        unread_only: bool = False,
        search: str = "",
        limit: int = 300,
    ) -> List[NetworkEvent]:
        return self._repo.get_all(
            severity=severity,
            event_type=event_type,
            device_id=device_id,
            unread_only=unread_only,
            search=search,
            limit=limit,
        )

    def mark_read(self, event_id: int) -> None:
        self._repo.mark_read(event_id)

    def mark_all_read(self) -> None:
        self._repo.mark_all_read()

    def count_unread(self) -> int:
        return self._repo.count_unread()
