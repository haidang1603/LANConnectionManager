"""Device management service."""
import logging
from typing import List, Optional

from database.database import DatabaseManager
from database.repository import DeviceRepository
from database.models import Device

logger = logging.getLogger(__name__)


class DeviceService:
    """Business logic for device management."""

    def __init__(self, db: DatabaseManager):
        self.repo = DeviceRepository(db)

    def save_device(self, device: Device) -> int:
        """Save or update a discovered device.

        Args:
            device: Device to save.

        Returns:
            Row ID.
        """
        device_id = self.repo.upsert(device)
        logger.info("Device saved: %s (%s) - %s",
                     device.ip_address, device.hostname, device.status)
        return device_id

    def save_devices(self, devices: List[Device]) -> None:
        """Save multiple devices from a scan using batch upsert.

        Args:
            devices: List of Device objects.
        """
        if not devices:
            return

        from datetime import datetime
        from database.repository import _infer_address_meta
        from database.models import DeviceAddress
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        query = """INSERT INTO devices (ip_address, ip_version, scope_id, interface_name,
                       hostname, mac_address, status, discovery_method,
                       response_time, last_seen, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(ip_address) DO UPDATE SET
                       ip_version = excluded.ip_version,
                       scope_id = CASE WHEN excluded.scope_id != ''
                           THEN excluded.scope_id ELSE devices.scope_id END,
                       interface_name = CASE WHEN excluded.interface_name != ''
                           THEN excluded.interface_name ELSE devices.interface_name END,
                       hostname = CASE WHEN excluded.hostname != ''
                           THEN excluded.hostname ELSE devices.hostname END,
                       mac_address = CASE WHEN excluded.mac_address != '' 
                           THEN excluded.mac_address ELSE devices.mac_address END,
                       status = excluded.status,
                       discovery_method = CASE WHEN excluded.discovery_method != ''
                           THEN excluded.discovery_method ELSE devices.discovery_method END,
                       response_time = excluded.response_time,
                       last_seen = excluded.last_seen,
                       notes = CASE WHEN excluded.notes != '' 
                           THEN excluded.notes ELSE devices.notes END
                """

        params_list = []
        addr_meta_list = []
        for d in devices:
            norm_ip, ver, scope_id, addr_type = _infer_address_meta(
                d.ip_address, d.ip_version, d.scope_id
            )
            d.ip_address = norm_ip
            d.ip_version = ver
            d.scope_id = scope_id
            params_list.append((
                d.ip_address, d.ip_version, d.scope_id, d.interface_name,
                d.hostname, d.mac_address, d.status, d.discovery_method,
                d.response_time, now, d.notes
            ))
            addr_meta_list.append((d, addr_type))

        try:
            self.repo.db.execute_many(query, params_list)
            # Also sync device_addresses table
            for d, addr_type in addr_meta_list:
                row = self.repo.db.fetch_one(
                    "SELECT id FROM devices WHERE ip_address = ?", (d.ip_address,)
                )
                if row:
                    self.repo.upsert_address(DeviceAddress(
                        device_id=row['id'],
                        ip_address=d.ip_address,
                        ip_version=d.ip_version,
                        scope_id=d.scope_id,
                        interface_name=d.interface_name,
                        address_type=addr_type,
                        is_primary=True,
                        first_seen=now,
                        last_seen=now,
                    ))
            logger.info("Batch saved %d devices", len(devices))
        except Exception as e:
            logger.error("Error batch saving devices: %s", e)
            # Fallback to individual upserts
            for device in devices:
                try:
                    self.repo.upsert(device)
                except Exception as err:
                    logger.error("Error saving device %s: %s",
                                 device.ip_address, err)

    def get_all_devices(self) -> List[Device]:
        """Get all known devices."""
        return self.repo.get_all()

    def get_devices_by_version(self, ip_version: int) -> List[Device]:
        """Get all known devices for a specific IP version (4 or 6)."""
        return self.repo.get_by_version(ip_version)

    def get_device_addresses(self, device_id: int) -> list:
        """Get all addresses associated with a device."""
        return self.repo.get_addresses(device_id)

    def get_online_devices(self) -> List[Device]:
        """Get all online devices."""
        return self.repo.get_by_status("ONLINE")

    def get_offline_devices(self) -> List[Device]:
        """Get all offline devices."""
        return self.repo.get_by_status("OFFLINE")

    def get_device(self, ip: str) -> Optional[Device]:
        """Get a device by IP."""
        return self.repo.get_by_ip(ip)

    def get_statistics(self) -> dict:
        """Get device statistics including IPv4/IPv6 counts.

        Returns:
            Dict with total, online, offline, ipv4, ipv6 counts.
        """
        return {
            'total': self.repo.count(),
            'online': self.repo.count("ONLINE"),
            'offline': self.repo.count("OFFLINE"),
            'ipv4': self.repo.count_by_version(4),
            'ipv6': self.repo.count_by_version(6),
        }

    def delete_device(self, ip: str) -> None:
        """Delete a device."""
        self.repo.delete(ip)
        logger.info("Device deleted: %s", ip)

    def mark_all_offline(self) -> None:
        """Mark all devices as offline (e.g., before a new scan)."""
        self.repo.set_all_offline()

    def update_notes(self, ip: str, notes: str) -> None:
        """Update notes for a device."""
        self.repo.update_notes(ip, notes)
