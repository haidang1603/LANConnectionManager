"""
services/network_change_service.py - Network change detection, stale-threshold
evaluation, and event generation for Phase 03.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Set

from app.config import AppConfig
from app.constants import DeviceStatus, EventSeverity
from database.database import DatabaseManager as Database
from database.models import Device, DiscoveryObservation, NetworkEvent
from database.repository import DeviceRepository
from services.device_history_service import DeviceHistoryService
from services.network_event_service import NetworkEventService


_ACTIVE_STATUSES = {
    DeviceStatus.ONLINE.value,
    DeviceStatus.REACHABLE.value,
    DeviceStatus.OBSERVED.value,
}
_DOWN_STATUSES = {
    DeviceStatus.OFFLINE.value,
    DeviceStatus.UNREACHABLE.value,
    DeviceStatus.STALE.value,
}


class NetworkChangeDetectionService:
    """Detects network/device state changes and emits deduplicated events."""

    def __init__(
        self,
        db: Database,
        event_service: Optional[NetworkEventService] = None,
        history_service: Optional[DeviceHistoryService] = None,
        config: Optional[AppConfig] = None,
    ):
        self._db = db
        self._device_repo = DeviceRepository(db)
        self._config = config or AppConfig()
        self._event_service = event_service or NetworkEventService(db, config=self._config)
        self._history_service = history_service or DeviceHistoryService(db)
        self._last_interfaces: Dict[str, bool] = {}
        self._last_gateways: Set[str] = set()

    def evaluate_device_observation(
        self,
        previous_device: Optional[Device],
        updated_device: Device,
        observation: Optional[DiscoveryObservation] = None,
        is_new: bool = False,
    ) -> List[NetworkEvent]:
        """Compare previous and updated device state and emit change events."""
        events: List[NetworkEvent] = []
        method = observation.discovery_method if observation else updated_device.last_discovery_method

        if is_new or previous_device is None:
            ev = self._event_service.create_event(
                event_type="NEW_DEVICE",
                severity=EventSeverity.INFO.value,
                device_id=updated_device.id,
                ip_address=updated_device.ip_address,
                message=f"New device discovered: {updated_device.ip_address}",
                details=f"Hostname: {updated_device.hostname or 'Unknown'}, Method: {method or 'scan'}",
                dedup_key=f"NEW_DEVICE:{updated_device.id or updated_device.ip_address}",
            )
            if ev:
                events.append(ev)
            return events

        # Recovery check
        if previous_device.status in _DOWN_STATUSES and updated_device.status in _ACTIVE_STATUSES:
            ev = self._event_service.create_event(
                event_type="DEVICE_RECOVERED",
                severity=EventSeverity.INFO.value,
                device_id=updated_device.id,
                ip_address=updated_device.ip_address,
                message=f"Device recovered: {updated_device.ip_address} ({updated_device.status})",
                details=f"Previous status: {previous_device.status}, Method: {method or 'scan'}",
                dedup_key=f"DEVICE_RECOVERED:{updated_device.id}:{updated_device.status}",
            )
            if ev:
                events.append(ev)

        # IP change
        if (
            previous_device.ip_address
            and updated_device.ip_address
            and previous_device.ip_address != updated_device.ip_address
        ):
            ev = self._event_service.create_event(
                event_type="IP_CHANGED",
                severity=EventSeverity.WARNING.value,
                device_id=updated_device.id,
                ip_address=updated_device.ip_address,
                message=f"Device IP changed: {previous_device.ip_address} -> {updated_device.ip_address}",
                details=f"MAC: {updated_device.mac_address or 'Unknown'}",
                dedup_key=f"IP_CHANGED:{updated_device.id}:{updated_device.ip_address}",
            )
            if ev:
                events.append(ev)

        # MAC change (potential spoofing or NIC replacement)
        if (
            previous_device.mac_address
            and updated_device.mac_address
            and previous_device.mac_address.upper() != updated_device.mac_address.upper()
        ):
            ev = self._event_service.create_event(
                event_type="MAC_CHANGED",
                severity=EventSeverity.CRITICAL.value,
                device_id=updated_device.id,
                ip_address=updated_device.ip_address,
                message=(
                    f"MAC address changed for {updated_device.ip_address}: "
                    f"{previous_device.mac_address} -> {updated_device.mac_address}"
                ),
                details="Possible NIC replacement or ARP/NDP spoofing.",
                dedup_key=f"MAC_CHANGED:{updated_device.id}:{updated_device.mac_address}",
            )
            if ev:
                events.append(ev)

        # Hostname change
        if (
            previous_device.hostname
            and updated_device.hostname
            and previous_device.hostname != updated_device.hostname
        ):
            ev = self._event_service.create_event(
                event_type="HOSTNAME_CHANGED",
                severity=EventSeverity.INFO.value,
                device_id=updated_device.id,
                ip_address=updated_device.ip_address,
                message=(
                    f"Hostname changed for {updated_device.ip_address}: "
                    f"{previous_device.hostname} -> {updated_device.hostname}"
                ),
                dedup_key=f"HOSTNAME_CHANGED:{updated_device.id}:{updated_device.hostname}",
            )
            if ev:
                events.append(ev)

        return events

    def evaluate_missed_devices(
        self,
        seen_device_ids: Iterable[int],
        stale_threshold: Optional[int] = None,
    ) -> Dict[str, int]:
        """Mark devices not seen in the latest scan as STALE or OFFLINE based on threshold.

        A single missed probe does not immediately mark a device OFFLINE when
        `device_stale_threshold` > 1; instead it transitions to `STALE` first.
        """
        seen = set(seen_device_ids)
        threshold = max(
            1,
            int(
                stale_threshold
                if stale_threshold is not None
                else getattr(self._config, "device_stale_threshold", 2)
            ),
        )
        stale_count = 0
        offline_count = 0

        for device in self._device_repo.get_all():
            if device.id is None or device.id in seen:
                continue
            if device.status == "BLOCKED":
                continue

            old_status = device.status
            device.missed_scans = int(device.missed_scans or 0) + 1

            if device.missed_scans < threshold:
                new_status = DeviceStatus.STALE.value
                stale_count += 1
            else:
                new_status = DeviceStatus.OFFLINE.value
                offline_count += 1

            if new_status != old_status or device.missed_scans > 0:
                device.status = new_status
                self._device_repo.upsert(device)

            if new_status != old_status:
                self._history_service.record_status_change(
                    device_id=device.id,
                    old_status=old_status,
                    new_status=new_status,
                    details=f"Missed {device.missed_scans} consecutive scan(s) (threshold={threshold})",
                )
                if new_status == DeviceStatus.STALE.value:
                    self._event_service.create_event(
                        event_type="DEVICE_STALE",
                        severity=EventSeverity.WARNING.value,
                        device_id=device.id,
                        ip_address=device.ip_address,
                        message=f"Device became stale: {device.ip_address}",
                        details=f"Missed {device.missed_scans} scan(s); threshold is {threshold}.",
                        dedup_key=f"DEVICE_STALE:{device.id}",
                    )
                elif new_status == DeviceStatus.OFFLINE.value and old_status in (_ACTIVE_STATUSES | {DeviceStatus.STALE.value}):
                    self._event_service.create_event(
                        event_type="DEVICE_UNREACHABLE",
                        severity=EventSeverity.WARNING.value,
                        device_id=device.id,
                        ip_address=device.ip_address,
                        message=f"Device unreachable: {device.ip_address}",
                        details=f"Missed {device.missed_scans} consecutive scan(s).",
                        dedup_key=f"DEVICE_UNREACHABLE:{device.id}",
                    )

        return {"stale": stale_count, "offline": offline_count}

    def evaluate_interface_and_gateway_changes(
        self,
        interfaces: List[dict],
        gateways: List[dict],
    ) -> List[NetworkEvent]:
        """Detect local interface up/down transitions and default gateway changes."""
        events: List[NetworkEvent] = []
        current_ifaces: Dict[str, bool] = {}
        for iface in interfaces:
            name = iface.get("name") or ""
            if not name:
                continue
            is_up = bool(iface.get("is_up", True))
            current_ifaces[name] = is_up
            if name in self._last_interfaces and self._last_interfaces[name] != is_up:
                ev_type = "INTERFACE_UP" if is_up else "INTERFACE_DOWN"
                sev = EventSeverity.INFO.value if is_up else EventSeverity.WARNING.value
                ev = self._event_service.create_event(
                    event_type=ev_type,
                    severity=sev,
                    message=f"Network interface {name} is {'UP' if is_up else 'DOWN'}",
                    dedup_key=f"{ev_type}:{name}",
                )
                if ev:
                    events.append(ev)
        self._last_interfaces = current_ifaces

        current_gws: Set[str] = set()
        if isinstance(gateways, dict):
            for fam, gw_ip in gateways.items():
                if gw_ip:
                    current_gws.add(f"{gw_ip}@{fam}")
        else:
            for gw in gateways:
                if isinstance(gw, dict) and gw.get("gateway"):
                    current_gws.add(f"{gw.get('gateway', '')}@{gw.get('interface', '')}")
        if self._last_gateways and current_gws != self._last_gateways:
            ev = self._event_service.create_event(
                event_type="GATEWAY_CHANGED",
                severity=EventSeverity.WARNING.value,
                message="Default gateway configuration changed",
                details=f"Previous: {sorted(self._last_gateways)} -> Current: {sorted(current_gws)}",
                dedup_key="GATEWAY_CHANGED:" + ",".join(sorted(current_gws)),
            )
            if ev:
                events.append(ev)
        self._last_gateways = current_gws
        return events

    def record_discovery_failure(self, reason: str, target: str = "") -> Optional[NetworkEvent]:
        return self._event_service.create_event(
            event_type="DISCOVERY_FAILED",
            severity=EventSeverity.WARNING.value,
            ip_address=target,
            message=f"Discovery operation failed{f' for {target}' if target else ''}: {reason}",
            dedup_key=f"DISCOVERY_FAILED:{target}:{reason[:40]}",
        )
