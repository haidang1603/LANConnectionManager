"""
services/device_history_service.py - Device lifecycle & history tracking with
deduplication to prevent repetitive history spam across consecutive scans.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from database.database import DatabaseManager as Database
from database.models import DeviceHistoryEntry
from database.repository import DeviceHistoryRepository


class DeviceHistoryService:
    """Records meaningful device state transitions and queries device history."""

    def __init__(self, db: Database):
        self._repo = DeviceHistoryRepository(db)

    def record_event(
        self,
        device_id: int,
        event_type: str,
        old_value: str = "",
        new_value: str = "",
        details: str = "",
        deduplicate: bool = True,
    ) -> Optional[int]:
        """Record a history entry, skipping duplicates if the latest matching event
        already recorded the same new_value (and old_value for state transitions).
        """
        if not device_id:
            return None

        if deduplicate:
            latest = self._repo.get_latest_by_type(device_id, event_type)
            if latest is not None:
                if event_type == "FIRST_DISCOVERED":
                    return None
                if (latest.new_value or "") == (new_value or "") and (latest.old_value or "") == (old_value or ""):
                    return None

        entry = DeviceHistoryEntry(
            device_id=device_id,
            event_type=event_type,
            old_value=old_value or "",
            new_value=new_value or "",
            description=details or "",
            created_at=datetime.now().isoformat(),
        )
        return self._repo.add(entry)

    def record_first_discovered(self, device_id: int, ip_address: str, method: str = "") -> Optional[int]:
        return self.record_event(
            device_id=device_id,
            event_type="FIRST_DISCOVERED",
            old_value="",
            new_value=ip_address,
            details=f"Discovered via {method}" if method else "Initial discovery",
            deduplicate=True,
        )

    def record_status_change(
        self,
        device_id: int,
        old_status: str,
        new_status: str,
        details: str = "",
    ) -> Optional[int]:
        if (old_status or "") == (new_status or ""):
            return None
        return self.record_event(
            device_id=device_id,
            event_type="STATUS_CHANGE",
            old_value=old_status or "",
            new_value=new_status or "",
            details=details,
            deduplicate=True,
        )

    def record_ip_change(self, device_id: int, old_ip: str, new_ip: str) -> Optional[int]:
        if not new_ip or old_ip == new_ip:
            return None
        return self.record_event(
            device_id=device_id,
            event_type="IP_CHANGE",
            old_value=old_ip or "",
            new_value=new_ip,
            details=f"Primary IP changed from {old_ip or 'none'} to {new_ip}",
            deduplicate=True,
        )

    def record_hostname_change(self, device_id: int, old_host: str, new_host: str) -> Optional[int]:
        if not new_host or old_host == new_host:
            return None
        return self.record_event(
            device_id=device_id,
            event_type="HOSTNAME_CHANGE",
            old_value=old_host or "",
            new_value=new_host,
            details=f"Hostname updated from {old_host or 'none'} to {new_host}",
            deduplicate=True,
        )

    def record_mac_change(self, device_id: int, old_mac: str, new_mac: str) -> Optional[int]:
        if not new_mac or old_mac == new_mac:
            return None
        return self.record_event(
            device_id=device_id,
            event_type="MAC_CHANGE",
            old_value=old_mac or "",
            new_value=new_mac,
            details=f"MAC address changed from {old_mac or 'none'} to {new_mac}",
            deduplicate=True,
        )

    def get_device_history(
        self,
        device_id: int,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 200,
    ) -> List[DeviceHistoryEntry]:
        return self._repo.get_by_device(
            device_id=device_id,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )
