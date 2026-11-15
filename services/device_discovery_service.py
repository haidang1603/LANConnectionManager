"""
services/device_discovery_service.py - Unified discovery orchestration service:
normalizes and merges DiscoveryObservations, performs conservative device identity
matching, runs vendor/type classification, persists observations & history, and
triggers network change detection.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Iterable, List, Optional, Tuple

from app.config import AppConfig
from app.constants import DeviceStatus, ObservationStatus
from database.database import DatabaseManager as Database
from database.models import Device, DeviceObservation, DiscoveryObservation
from database.repository import DeviceObservationRepository, DeviceRepository
from network.network_utils import get_ip_version, normalize_ip_address
from services.device_history_service import DeviceHistoryService
from services.device_identification_service import (
    DeviceIdentificationService,
    is_randomized_mac,
    normalize_mac,
)
from services.network_change_service import NetworkChangeDetectionService
from services.network_event_service import NetworkEventService


_STATUS_PRIORITY = {
    ObservationStatus.REACHABLE.value: 4,
    ObservationStatus.OBSERVED.value: 3,
    ObservationStatus.UNKNOWN.value: 2,
    ObservationStatus.STALE.value: 1,
    ObservationStatus.UNREACHABLE.value: 0,
}


class DeviceDiscoveryService:
    """Coordinates discovery observation merging, persistence, identification, and change detection."""

    def __init__(
        self,
        db: Database,
        config: Optional[AppConfig] = None,
        identification_service: Optional[DeviceIdentificationService] = None,
        history_service: Optional[DeviceHistoryService] = None,
        event_service: Optional[NetworkEventService] = None,
        change_service: Optional[NetworkChangeDetectionService] = None,
    ):
        self._db = db
        self._config = config or AppConfig()
        self._device_repo = DeviceRepository(db)
        self._obs_repo = DeviceObservationRepository(db)
        self._id_service = identification_service or DeviceIdentificationService(db)
        self._history_service = history_service or DeviceHistoryService(db)
        self._event_service = event_service or NetworkEventService(db, config=self._config)
        self._change_service = change_service or NetworkChangeDetectionService(
            db,
            event_service=self._event_service,
            history_service=self._history_service,
            config=self._config,
        )

    @property
    def identification_service(self) -> DeviceIdentificationService:
        return self._id_service

    @property
    def history_service(self) -> DeviceHistoryService:
        return self._history_service

    @property
    def event_service(self) -> NetworkEventService:
        return self._event_service

    @property
    def change_service(self) -> NetworkChangeDetectionService:
        return self._change_service

    @staticmethod
    def merge_observations(observations: List[DiscoveryObservation]) -> List[DiscoveryObservation]:
        """Merge duplicate observations for the same normalized IP address."""
        merged: Dict[str, DiscoveryObservation] = {}
        for obs in observations:
            norm_ip = normalize_ip_address(obs.ip_address) or obs.ip_address.strip()
            if not norm_ip:
                continue
            obs.ip_address = norm_ip
            obs.ip_version = obs.ip_version or get_ip_version(norm_ip) or 4
            obs.mac_address = normalize_mac(obs.mac_address) if obs.mac_address else ""

            if norm_ip not in merged:
                merged[norm_ip] = DiscoveryObservation(
                    ip_address=norm_ip,
                    ip_version=obs.ip_version,
                    scope_id=obs.scope_id or "",
                    mac_address=obs.mac_address,
                    hostname=obs.hostname or "",
                    interface_name=obs.interface_name or "",
                    discovery_method=obs.discovery_method or "",
                    observation_status=obs.observation_status or ObservationStatus.UNKNOWN.value,
                    latency_ms=obs.latency_ms,
                    open_ports=sorted(set(obs.open_ports or [])),
                    timestamp=obs.timestamp or datetime.now().isoformat(),
                )
                continue

            cur = merged[norm_ip]
            if obs.mac_address and not cur.mac_address:
                cur.mac_address = obs.mac_address
            if obs.hostname and not cur.hostname:
                cur.hostname = obs.hostname
            if obs.interface_name and not cur.interface_name:
                cur.interface_name = obs.interface_name
            if obs.scope_id and not cur.scope_id:
                cur.scope_id = obs.scope_id

            methods = [m.strip() for m in (cur.discovery_method, obs.discovery_method) if m and m.strip()]
            combined_parts: List[str] = []
            for m in methods:
                for part in m.split("+"):
                    p = part.strip()
                    if p and p not in combined_parts:
                        combined_parts.append(p)
            cur.discovery_method = " + ".join(combined_parts)

            if _STATUS_PRIORITY.get(obs.observation_status, 0) > _STATUS_PRIORITY.get(cur.observation_status, 0):
                cur.observation_status = obs.observation_status

            if obs.latency_ms is not None:
                if cur.latency_ms is None or obs.latency_ms < cur.latency_ms:
                    cur.latency_ms = obs.latency_ms

            cur.open_ports = sorted(set(cur.open_ports) | set(obs.open_ports or []))

        return list(merged.values())

    def _map_observation_to_device_status(self, observation_status: str, is_blocked: bool) -> str:
        if is_blocked:
            return "BLOCKED"
        if observation_status == ObservationStatus.REACHABLE.value:
            return DeviceStatus.ONLINE.value
        if observation_status == ObservationStatus.OBSERVED.value:
            return DeviceStatus.OBSERVED.value
        if observation_status == ObservationStatus.STALE.value:
            return DeviceStatus.STALE.value
        if observation_status == ObservationStatus.UNREACHABLE.value:
            return DeviceStatus.OFFLINE.value
        return DeviceStatus.UNKNOWN.value

    def process_observation(
        self,
        obs: DiscoveryObservation,
        is_gateway: bool = False,
    ) -> Tuple[Device, bool]:
        """Persist a normalized observation, match/update the Device, classify it,
        and record history & change-detection events.

        Returns `(device, is_new)`.
        """
        norm_ip = normalize_ip_address(obs.ip_address) or obs.ip_address.strip()
        ip_version = obs.ip_version or get_ip_version(norm_ip) or 4
        norm_mac = normalize_mac(obs.mac_address) if obs.mac_address else ""

        # Conservative identity matching: exact IP first, then non-randomized MAC
        existing = self._device_repo.get_by_ip(norm_ip)
        if existing is None and norm_mac and not is_randomized_mac(norm_mac):
            mac_matches = self._device_repo.get_by_mac(norm_mac)
            existing = mac_matches[0] if mac_matches else None

        is_new = existing is None
        prev_snapshot: Optional[Device] = None
        if existing is not None:
            prev_snapshot = Device(
                id=existing.id,
                ip_address=existing.ip_address,
                ip_version=existing.ip_version,
                mac_address=existing.mac_address,
                hostname=existing.hostname,
                display_name=existing.display_name,
                vendor=existing.vendor,
                device_type=existing.device_type,
                status=existing.status,
                response_time=existing.response_time,
                missed_scans=existing.missed_scans,
            )

        now = obs.timestamp or datetime.now().isoformat()
        target_mac = norm_mac or (existing.mac_address if existing else "")
        target_host = obs.hostname or (existing.hostname if existing else "")
        vendor = self._id_service.lookup_vendor(target_mac) or (existing.vendor if existing else "")
        device_type = self._id_service.classify_device(
            hostname=target_host,
            vendor=vendor,
            open_ports=obs.open_ports,
            current_type=existing.device_type if existing else None,
            is_gateway=is_gateway,
        )

        is_blocked = existing is not None and existing.status == "BLOCKED"
        new_status = self._map_observation_to_device_status(obs.observation_status, is_blocked)
        is_active = obs.observation_status in (
            ObservationStatus.REACHABLE.value,
            ObservationStatus.OBSERVED.value,
        )

        device = Device(
            id=existing.id if existing else None,
            ip_address=norm_ip,
            ip_version=ip_version,
            scope_id=obs.scope_id or (existing.scope_id if existing else ""),
            interface_name=obs.interface_name or (existing.interface_name if existing else ""),
            display_name=existing.display_name if existing else "",
            hostname=target_host,
            mac_address=target_mac,
            vendor=vendor,
            device_type=device_type,
            status=new_status,
            discovery_method=obs.discovery_method or (existing.discovery_method if existing else ""),
            last_discovery_method=obs.discovery_method or (existing.last_discovery_method if existing else ""),
            response_time=obs.latency_ms if obs.latency_ms is not None else (existing.response_time if existing else None),
            first_discovered=existing.first_discovered if existing and existing.first_discovered else now,
            last_seen=now,
            last_successful_response=now if obs.observation_status == ObservationStatus.REACHABLE.value else (existing.last_successful_response if existing else ""),
            missed_scans=0 if is_active else (existing.missed_scans if existing else 0),
            notes=existing.notes if existing else "",
        )
        device_id = self._device_repo.upsert(device)
        device.id = device_id

        # Persist raw observation record
        self._obs_repo.add(
            DeviceObservation(
                device_id=device_id,
                ip_address=norm_ip,
                ip_version=ip_version,
                discovery_method=obs.discovery_method or "",
                observation_status=obs.observation_status or ObservationStatus.UNKNOWN.value,
                latency_ms=obs.latency_ms,
                open_ports=",".join(str(p) for p in sorted(set(obs.open_ports or []))),
                observed_at=now,
            )
        )

        # Record history
        if is_new:
            self._history_service.record_first_discovered(device_id, norm_ip, obs.discovery_method)
        elif prev_snapshot is not None:
            if prev_snapshot.status != device.status:
                self._history_service.record_status_change(
                    device_id,
                    prev_snapshot.status,
                    device.status,
                    details=f"Method: {obs.discovery_method or 'scan'}",
                )
            if prev_snapshot.ip_address and device.ip_address and prev_snapshot.ip_address != device.ip_address:
                self._history_service.record_ip_change(device_id, prev_snapshot.ip_address, device.ip_address)
            if prev_snapshot.hostname and device.hostname and prev_snapshot.hostname != device.hostname:
                self._history_service.record_hostname_change(device_id, prev_snapshot.hostname, device.hostname)
            if prev_snapshot.mac_address and device.mac_address and prev_snapshot.mac_address != device.mac_address:
                self._history_service.record_mac_change(device_id, prev_snapshot.mac_address, device.mac_address)

        # Change detection & alerts
        self._change_service.evaluate_device_observation(
            previous_device=prev_snapshot,
            updated_device=device,
            observation=obs,
            is_new=is_new,
        )
        return device, is_new

    def process_batch(
        self,
        observations: List[DiscoveryObservation],
        gateway_ips: Optional[Iterable[str]] = None,
        finalize_missed: bool = False,
    ) -> List[Device]:
        """Merge a batch of observations, persist all of them, and optionally
        evaluate missed devices against the stale threshold.
        """
        gw_set = {normalize_ip_address(ip) for ip in (gateway_ips or []) if ip}
        merged = self.merge_observations(observations)
        devices: List[Device] = []
        seen_ids = set()
        for obs in merged:
            is_gw = normalize_ip_address(obs.ip_address) in gw_set
            dev, _ = self.process_observation(obs, is_gateway=is_gw)
            devices.append(dev)
            if dev.id is not None:
                seen_ids.add(dev.id)

        if finalize_missed:
            self._change_service.evaluate_missed_devices(seen_ids)
        return devices

    def finalize_scan(self, seen_device_ids: Iterable[int], stale_threshold: Optional[int] = None) -> Dict[str, int]:
        return self._change_service.evaluate_missed_devices(
            seen_device_ids=seen_device_ids,
            stale_threshold=stale_threshold,
        )
