"""Repository pattern implementation for database operations."""
import logging
from typing import List, Optional
from datetime import datetime, timezone

from database.database import DatabaseManager
from database.models import (
    Device, DeviceAddress, DeviceObservation, DeviceHistoryEntry, NetworkEvent,
    Connection, NetworkLog, Transfer, Setting, ChatMessage,
    Role, Permission, Group, GroupPolicy, Member, MemberResourcePolicy,
    MemberBlock, AuditLog, Session,
    ConnectionSession, ResourcePolicy, UserPermissionOverride,
    TransferUsageLog, UserResourceUsage, ResourceEvent,
)
from network.network_utils import parse_ip_address

logger = logging.getLogger(__name__)


def _infer_address_meta(ip_address: str, ip_version: Optional[int] = None,
                        scope_id: str = "") -> tuple:
    """Infer (normalized_ip, ip_version, scope_id, address_type) from ip_address."""
    parsed = parse_ip_address(ip_address)
    if parsed:
        return (
            parsed.normalized,
            parsed.version,
            scope_id or parsed.scope_id or "",
            parsed.address_type,
        )
    ver = ip_version if ip_version in (4, 6) else (6 if ':' in (ip_address or '') else 4)
    return (ip_address, ver, scope_id or "", "private")


class DeviceRepository:
    """Repository for device CRUD operations."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def upsert(self, device: Device) -> int:
        """Insert or update a device and its corresponding device_addresses entry.

        Args:
            device: Device object to save.

        Returns:
            Row ID of the device.
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        norm_ip, ver, scope_id, addr_type = _infer_address_meta(
            device.ip_address, device.ip_version, device.scope_id
        )
        device.ip_address = norm_ip
        device.ip_version = ver
        device.scope_id = scope_id

        last_resp = device.last_successful_response or (now if device.is_online else None)
        last_method = device.last_discovery_method or device.discovery_method

        self.db.execute(
            """INSERT INTO devices (ip_address, ip_version, scope_id, interface_name,
                   display_name, hostname, mac_address, vendor, device_type,
                   status, discovery_method, last_discovery_method,
                   response_time, last_seen, last_successful_response, missed_scans, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(ip_address) DO UPDATE SET
                   ip_version = excluded.ip_version,
                   scope_id = CASE WHEN excluded.scope_id != ''
                       THEN excluded.scope_id ELSE devices.scope_id END,
                   interface_name = CASE WHEN excluded.interface_name != ''
                       THEN excluded.interface_name ELSE devices.interface_name END,
                   display_name = CASE WHEN excluded.display_name != ''
                       THEN excluded.display_name ELSE devices.display_name END,
                   hostname = CASE WHEN excluded.hostname != ''
                       THEN excluded.hostname ELSE devices.hostname END,
                   mac_address = CASE WHEN excluded.mac_address != '' 
                       THEN excluded.mac_address ELSE devices.mac_address END,
                   vendor = CASE WHEN excluded.vendor != ''
                       THEN excluded.vendor ELSE devices.vendor END,
                   device_type = CASE WHEN excluded.device_type != '' AND excluded.device_type != 'Unknown Device'
                       THEN excluded.device_type ELSE COALESCE(devices.device_type, 'Unknown Device') END,
                   status = excluded.status,
                   discovery_method = CASE WHEN excluded.discovery_method != ''
                       THEN excluded.discovery_method ELSE devices.discovery_method END,
                   last_discovery_method = CASE WHEN excluded.last_discovery_method != ''
                       THEN excluded.last_discovery_method ELSE devices.last_discovery_method END,
                   response_time = excluded.response_time,
                   last_seen = excluded.last_seen,
                   last_successful_response = CASE WHEN excluded.last_successful_response IS NOT NULL
                       THEN excluded.last_successful_response ELSE devices.last_successful_response END,
                   missed_scans = excluded.missed_scans,
                   notes = CASE WHEN excluded.notes != '' 
                       THEN excluded.notes ELSE devices.notes END
            """,
            (device.ip_address, device.ip_version, device.scope_id, device.interface_name,
             device.display_name, device.hostname, device.mac_address,
             device.vendor, device.device_type or "Unknown Device",
             device.status, device.discovery_method, last_method,
             device.response_time, now, last_resp, device.missed_scans, device.notes)
        )
        row = self.db.fetch_one("SELECT id FROM devices WHERE ip_address = ?", (device.ip_address,))
        device_id = row['id'] if row else 0

        if device_id:
            self.upsert_address(DeviceAddress(
                device_id=device_id,
                ip_address=device.ip_address,
                ip_version=device.ip_version,
                scope_id=device.scope_id,
                interface_name=device.interface_name,
                address_type=addr_type,
                is_primary=True,
                first_seen=now,
                last_seen=now,
            ))

        return device_id

    def upsert_address(self, addr: DeviceAddress) -> int:
        """Insert or update an address in device_addresses."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = self.db.execute(
            """INSERT INTO device_addresses (
                   device_id, ip_address, ip_version, scope_id, interface_name,
                   address_type, is_primary, first_seen, last_seen
               )
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(device_id, ip_address) DO UPDATE SET
                   ip_version = excluded.ip_version,
                   scope_id = CASE WHEN excluded.scope_id != ''
                       THEN excluded.scope_id ELSE device_addresses.scope_id END,
                   interface_name = CASE WHEN excluded.interface_name != ''
                       THEN excluded.interface_name ELSE device_addresses.interface_name END,
                   address_type = excluded.address_type,
                   is_primary = excluded.is_primary,
                   last_seen = excluded.last_seen
            """,
            (addr.device_id, addr.ip_address, addr.ip_version, addr.scope_id,
             addr.interface_name, addr.address_type, 1 if addr.is_primary else 0,
             addr.first_seen or now, addr.last_seen or now)
        )
        return cursor.lastrowid

    def get_addresses(self, device_id: int) -> List[DeviceAddress]:
        """Get all addresses associated with a device."""
        rows = self.db.fetch_all(
            "SELECT * FROM device_addresses WHERE device_id = ? ORDER BY ip_version, is_primary DESC",
            (device_id,)
        )
        return [
            DeviceAddress(
                id=r['id'],
                device_id=r['device_id'],
                ip_address=r['ip_address'],
                ip_version=r['ip_version'],
                scope_id=r['scope_id'] or '',
                interface_name=r['interface_name'] or '',
                address_type=r['address_type'] or 'private',
                is_primary=bool(r['is_primary']),
                first_seen=r['first_seen'],
                last_seen=r['last_seen'],
            )
            for r in rows
        ]

    def get_by_version(self, ip_version: int) -> List[Device]:
        """Get devices filtered by IP version (4 or 6)."""
        rows = self.db.fetch_all(
            "SELECT * FROM devices WHERE ip_version = ? ORDER BY ip_address",
            (ip_version,)
        )
        return [self._row_to_device(row) for row in rows]

    def count_by_version(self, ip_version: int) -> int:
        """Count devices by IP version (4 or 6)."""
        row = self.db.fetch_one(
            "SELECT COUNT(*) as cnt FROM devices WHERE ip_version = ?",
            (ip_version,)
        )
        return row['cnt'] if row else 0

    def get_all(self) -> List[Device]:
        """Get all devices.

        Returns:
            List of Device objects.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM devices ORDER BY ip_address"
        )
        return [self._row_to_device(row) for row in rows]

    def get_by_status(self, status: str) -> List[Device]:
        """Get devices by status.

        Args:
            status: Device status filter.

        Returns:
            List of Device objects matching status.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM devices WHERE status = ? ORDER BY ip_address",
            (status,)
        )
        return [self._row_to_device(row) for row in rows]

    def get_by_ip(self, ip_address: str) -> Optional[Device]:
        """Get device by IP address.

        Args:
            ip_address: IP address to search.

        Returns:
            Device or None.
        """
        row = self.db.fetch_one(
            "SELECT * FROM devices WHERE ip_address = ?",
            (ip_address,)
        )
        return self._row_to_device(row) if row else None

    def count(self, status: Optional[str] = None) -> int:
        """Count devices, optionally filtered by status.

        Args:
            status: Optional status filter.

        Returns:
            Device count.
        """
        if status:
            row = self.db.fetch_one(
                "SELECT COUNT(*) as cnt FROM devices WHERE status = ?",
                (status,)
            )
        else:
            row = self.db.fetch_one("SELECT COUNT(*) as cnt FROM devices")
        return row['cnt'] if row else 0

    def delete(self, ip_address: str) -> None:
        """Delete a device by IP.

        Args:
            ip_address: IP address of device to delete.
        """
        self.db.execute("DELETE FROM devices WHERE ip_address = ?", (ip_address,))

    def set_all_offline(self) -> None:
        """Mark all devices as offline."""
        self.db.execute("UPDATE devices SET status = 'OFFLINE'")

    def update_notes(self, ip_address: str, notes: str) -> None:
        """Update device notes.

        Args:
            ip_address: Device IP.
            notes: Notes text.
        """
        self.db.execute(
            "UPDATE devices SET notes = ? WHERE ip_address = ?",
            (notes, ip_address)
        )

    def get_by_id(self, device_id: int) -> Optional[Device]:
        """Get device by primary key ID."""
        row = self.db.fetch_one("SELECT * FROM devices WHERE id = ?", (device_id,))
        return self._row_to_device(row) if row else None

    def get_by_mac(self, mac_address: str) -> List[Device]:
        """Get devices matching a MAC address (case-insensitive)."""
        if not mac_address:
            return []
        rows = self.db.fetch_all(
            "SELECT * FROM devices WHERE UPPER(mac_address) = UPPER(?)",
            (mac_address,)
        )
        return [self._row_to_device(row) for row in rows]

    def update_classification(self, device_id: int, device_type: str,
                              display_name: Optional[str] = None) -> None:
        """Update administrator-assigned or classified device_type and optional display_name."""
        if display_name is not None:
            self.db.execute(
                "UPDATE devices SET device_type = ?, display_name = ? WHERE id = ?",
                (device_type, display_name, device_id)
            )
        else:
            self.db.execute(
                "UPDATE devices SET device_type = ? WHERE id = ?",
                (device_type, device_id)
            )

    @staticmethod
    def _row_to_device(row) -> Device:
        """Convert a database row to Device model."""
        keys = row.keys()
        ip_addr = row['ip_address']
        ip_ver = row['ip_version'] if 'ip_version' in keys and row['ip_version'] else (6 if ':' in ip_addr else 4)
        return Device(
            id=row['id'],
            ip_address=ip_addr,
            ip_version=ip_ver,
            scope_id=row['scope_id'] if 'scope_id' in keys and row['scope_id'] else '',
            interface_name=row['interface_name'] if 'interface_name' in keys and row['interface_name'] else '',
            display_name=row['display_name'] if 'display_name' in keys and row['display_name'] else '',
            hostname=row['hostname'],
            mac_address=row['mac_address'],
            vendor=row['vendor'] if 'vendor' in keys and row['vendor'] else '',
            device_type=row['device_type'] if 'device_type' in keys and row['device_type'] else 'Unknown Device',
            status=row['status'],
            discovery_method=row['discovery_method'] if 'discovery_method' in keys and row['discovery_method'] else '',
            last_discovery_method=row['last_discovery_method'] if 'last_discovery_method' in keys and row['last_discovery_method'] else '',
            response_time=row['response_time'],
            last_seen=row['last_seen'],
            last_successful_response=row['last_successful_response'] if 'last_successful_response' in keys else None,
            first_discovered=row['first_discovered'],
            missed_scans=row['missed_scans'] if 'missed_scans' in keys and row['missed_scans'] is not None else 0,
            notes=row['notes']
        )


class ConnectionRepository:
    """Repository for connection history."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, connection: Connection) -> int:
        """Add a connection record.

        Args:
            connection: Connection to save.

        Returns:
            Row ID.
        """
        ip_ver = connection.ip_version
        if ip_ver not in (4, 6):
            ip_ver = 6 if (':' in (connection.remote_address or '') or ':' in (connection.local_address or '')) else 4
        cursor = self.db.execute(
            """INSERT INTO connections (local_address, local_port, remote_address,
                   remote_port, protocol, ip_version, state, pid, process_name)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (connection.local_address, connection.local_port,
             connection.remote_address, connection.remote_port,
             connection.protocol, ip_ver, connection.state,
             connection.pid, connection.process_name)
        )
        return cursor.lastrowid

    def get_recent(self, limit: int = 100) -> List[Connection]:
        """Get recent connections.

        Args:
            limit: Maximum number of records.

        Returns:
            List of Connection objects.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM connections ORDER BY timestamp DESC LIMIT ?",
            (limit,)
        )
        return [self._row_to_connection(row) for row in rows]

    def get_by_protocol(self, protocol: str, limit: int = 100) -> List[Connection]:
        """Get connections filtered by protocol.

        Args:
            protocol: TCP or UDP.
            limit: Maximum records.

        Returns:
            List of Connection objects.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM connections WHERE protocol = ? ORDER BY timestamp DESC LIMIT ?",
            (protocol, limit)
        )
        return [self._row_to_connection(row) for row in rows]

    def clear(self) -> None:
        """Clear all connection history."""
        self.db.execute("DELETE FROM connections")

    @staticmethod
    def _row_to_connection(row) -> Connection:
        keys = row.keys()
        ip_ver = row['ip_version'] if 'ip_version' in keys and row['ip_version'] else 4
        return Connection(
            id=row['id'],
            local_address=row['local_address'],
            local_port=row['local_port'],
            remote_address=row['remote_address'],
            remote_port=row['remote_port'],
            protocol=row['protocol'],
            ip_version=ip_ver,
            state=row['state'],
            pid=row['pid'],
            process_name=row['process_name'],
            timestamp=row['timestamp']
        )


class LogRepository:
    """Repository for application logs."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, log: NetworkLog) -> int:
        """Add a log entry.

        Args:
            log: NetworkLog to save.

        Returns:
            Row ID.
        """
        cursor = self.db.execute(
            "INSERT INTO network_logs (level, module, message) VALUES (?, ?, ?)",
            (log.level, log.module, log.message)
        )
        return cursor.lastrowid

    def get_all(self, level: Optional[str] = None, limit: int = 500) -> List[NetworkLog]:
        """Get log entries with optional level filter.

        Args:
            level: Optional log level filter.
            limit: Maximum number of records.

        Returns:
            List of NetworkLog objects.
        """
        if level and level != "ALL":
            rows = self.db.fetch_all(
                "SELECT * FROM network_logs WHERE level = ? ORDER BY timestamp DESC LIMIT ?",
                (level, limit)
            )
        else:
            rows = self.db.fetch_all(
                "SELECT * FROM network_logs ORDER BY timestamp DESC LIMIT ?",
                (limit,)
            )
        return [self._row_to_log(row) for row in rows]

    def search(self, query: str, limit: int = 100) -> List[NetworkLog]:
        """Search logs by message content.

        Args:
            query: Search string.
            limit: Maximum records.

        Returns:
            Matching NetworkLog objects.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM network_logs WHERE message LIKE ? ORDER BY timestamp DESC LIMIT ?",
            (f"%{query}%", limit)
        )
        return [self._row_to_log(row) for row in rows]

    def get_filtered(
        self,
        level: Optional[str] = None,
        query: Optional[str] = None,
        user_or_module: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 500,
    ) -> List[NetworkLog]:
        """Filter logs by level, keyword, module/user, and date range."""
        sql = "SELECT * FROM network_logs WHERE 1=1"
        params: list = []
        if level and level.upper() not in ("ALL", "ALL LEVELS"):
            sql += " AND level = ?"
            params.append(level.upper())
        if user_or_module and user_or_module.upper() != "ALL":
            sql += " AND (module = ? OR message LIKE ?)"
            params.extend([user_or_module, f"%{user_or_module}%"])
        if query:
            term = f"%{query}%"
            sql += " AND (message LIKE ? OR module LIKE ? OR level LIKE ?)"
            params.extend([term, term, term])
        if start_date:
            sql += " AND date(timestamp) >= date(?)"
            params.append(start_date)
        if end_date:
            sql += " AND date(timestamp) <= date(?)"
            params.append(end_date)
        sql += " ORDER BY timestamp DESC, id DESC LIMIT ?"
        params.append(limit)
        rows = self.db.fetch_all(sql, tuple(params))
        return [self._row_to_log(row) for row in rows]

    def get_modules(self) -> List[str]:
        """Return distinct module names recorded in logs."""
        rows = self.db.fetch_all("SELECT DISTINCT module FROM network_logs ORDER BY module ASC")
        return [str(r["module"]) for r in rows if r["module"]]

    def clear(self) -> None:
        """Clear all logs."""
        self.db.execute("DELETE FROM network_logs")

    def count(self) -> int:
        """Count total log entries."""
        row = self.db.fetch_one("SELECT COUNT(*) as cnt FROM network_logs")
        return row['cnt'] if row else 0

    @staticmethod
    def _row_to_log(row) -> NetworkLog:
        return NetworkLog(
            id=row['id'],
            timestamp=row['timestamp'],
            level=row['level'],
            module=row['module'],
            message=row['message']
        )


class TransferRepository:
    """Repository for file transfer records."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, transfer: Transfer) -> int:
        """Add a transfer record.

        Args:
            transfer: Transfer to save.

        Returns:
            Row ID.
        """
        cursor = self.db.execute(
            """INSERT INTO transfers (filename, file_size, direction, remote_address,
                   remote_port, status, bytes_transferred, speed, error_message)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (transfer.filename, transfer.file_size, transfer.direction,
             transfer.remote_address, transfer.remote_port, transfer.status,
             transfer.bytes_transferred, transfer.speed, transfer.error_message)
        )
        return cursor.lastrowid

    def update_status(self, transfer_id: int, status: str,
                      bytes_transferred: int = 0, speed: float = 0.0,
                      error_message: str = "") -> None:
        """Update transfer status.

        Args:
            transfer_id: ID of the transfer.
            status: New status.
            bytes_transferred: Bytes transferred so far.
            speed: Transfer speed.
            error_message: Error message if failed.
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.execute(
            """UPDATE transfers SET status = ?, bytes_transferred = ?,
                   speed = ?, error_message = ?, end_time = ?
               WHERE id = ?""",
            (status, bytes_transferred, speed, error_message, now, transfer_id)
        )

    def get_all(self, limit: int = 100) -> List[Transfer]:
        """Get recent transfers.

        Returns:
            List of Transfer objects.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM transfers ORDER BY start_time DESC LIMIT ?",
            (limit,)
        )
        return [self._row_to_transfer(row) for row in rows]

    @staticmethod
    def _row_to_transfer(row) -> Transfer:
        return Transfer(
            id=row['id'],
            filename=row['filename'],
            file_size=row['file_size'],
            direction=row['direction'],
            remote_address=row['remote_address'],
            remote_port=row['remote_port'],
            status=row['status'],
            bytes_transferred=row['bytes_transferred'],
            speed=row['speed'],
            start_time=row['start_time'],
            end_time=row['end_time'],
            error_message=row['error_message']
        )


class SettingsRepository:
    """Repository for application settings."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def get(self, key: str, default: str = "") -> str:
        """Get a setting value.

        Args:
            key: Setting key.
            default: Default value if not found.

        Returns:
            Setting value or default.
        """
        row = self.db.fetch_one(
            "SELECT value FROM settings WHERE key = ?", (key,)
        )
        return row['value'] if row else default

    def set(self, key: str, value: str, category: str = "general") -> None:
        """Set a setting value.

        Args:
            key: Setting key.
            value: Setting value.
            category: Setting category.
        """
        self.db.execute(
            """INSERT INTO settings (key, value, category)
               VALUES (?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""",
            (key, value, category)
        )

    def get_by_category(self, category: str) -> List[Setting]:
        """Get all settings in a category.

        Args:
            category: Category name.

        Returns:
            List of Setting objects.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM settings WHERE category = ?", (category,)
        )
        return [Setting(key=row['key'], value=row['value'],
                        category=row['category']) for row in rows]

    def get_all(self) -> dict:
        """Get all settings as a dictionary.

        Returns:
            Dict of key-value settings.
        """
        rows = self.db.fetch_all("SELECT key, value FROM settings")
        return {row['key']: row['value'] for row in rows}

    def delete(self, key: str) -> None:
        """Delete a setting.

        Args:
            key: Setting key to delete.
        """
        self.db.execute("DELETE FROM settings WHERE key = ?", (key,))


class ChatRepository:
    """Repository for chat messages."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, msg: ChatMessage) -> int:
        """Add a chat message.

        Args:
            msg: ChatMessage to save.

        Returns:
            Row ID.
        """
        cursor = self.db.execute(
            """INSERT INTO chat_messages (username, message, ip_address, is_sent)
               VALUES (?, ?, ?, ?)""",
            (msg.username, msg.message, msg.ip_address, 1 if msg.is_sent else 0)
        )
        return cursor.lastrowid

    def get_recent(self, limit: int = 200) -> List[ChatMessage]:
        """Get recent messages.

        Args:
            limit: Maximum messages.

        Returns:
            List of ChatMessage objects.
        """
        rows = self.db.fetch_all(
            "SELECT * FROM chat_messages ORDER BY timestamp ASC LIMIT ?",
            (limit,)
        )
        return [self._row_to_message(row) for row in rows]

    def clear(self) -> None:
        """Clear all chat messages."""
        self.db.execute("DELETE FROM chat_messages")

    @staticmethod
    def _row_to_message(row) -> ChatMessage:
        return ChatMessage(
            id=row['id'],
            username=row['username'],
            message=row['message'],
            ip_address=row['ip_address'],
            timestamp=row['timestamp'],
            is_sent=bool(row['is_sent'])
        )


class RoleRepository:
    """Repository for RBAC roles and permissions."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def get_all(self) -> List[Role]:
        rows = self.db.fetch_all("SELECT * FROM roles ORDER BY id ASC")
        return [Role(id=r['id'], name=r['name'], description=r['description']) for r in rows]

    def get_by_id(self, role_id: int) -> Optional[Role]:
        row = self.db.fetch_one("SELECT * FROM roles WHERE id = ?", (role_id,))
        if not row:
            return None
        return Role(id=row['id'], name=row['name'], description=row['description'])

    def get_permissions(self, role_id: int) -> List[str]:
        rows = self.db.fetch_all("""
            SELECT p.permission_key 
            FROM permissions p
            JOIN role_permissions rp ON p.id = rp.permission_id
            WHERE rp.role_id = ?
        """, (role_id,))
        return [r['permission_key'] for r in rows]

    def has_permission(self, role_id: int, permission_key: str) -> bool:
        row = self.db.fetch_one("""
            SELECT COUNT(*) as cnt
            FROM permissions p
            JOIN role_permissions rp ON p.id = rp.permission_id
            WHERE rp.role_id = ? AND p.permission_key = ?
        """, (role_id, permission_key))
        return (row['cnt'] > 0) if row else False


class MemberRepository:
    """Repository for member management and status."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def create(self, member: Member) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = self.db.execute("""
            INSERT INTO members (username, display_name, password_hash, salt, role_id, group_id, status, last_ip, last_hostname, created_at, last_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            member.username, member.display_name or member.username, member.password_hash,
            member.salt, member.role_id, member.group_id, member.status,
            member.last_ip, member.last_hostname, member.created_at or now, member.last_seen or now
        ))
        return cursor.lastrowid

    def update(self, member: Member) -> None:
        self.db.execute("""
            UPDATE members 
            SET display_name = ?, role_id = ?, group_id = ?, status = ?, last_ip = ?, last_hostname = ?, last_seen = ?
            WHERE id = ?
        """, (
            member.display_name, member.role_id, member.group_id, member.status,
            member.last_ip, member.last_hostname, member.last_seen, member.id
        ))

    def update_password(self, member_id: int, password_hash: str, salt: str) -> None:
        self.db.execute(
            "UPDATE members SET password_hash = ?, salt = ? WHERE id = ?",
            (password_hash, salt, member_id)
        )

    def update_status(self, member_id: int, status: str, last_ip: str = "", last_hostname: str = "") -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if last_ip:
            self.db.execute("""
                UPDATE members 
                SET status = ?, last_ip = ?, last_hostname = ?, last_seen = ?
                WHERE id = ?
            """, (status, last_ip, last_hostname, now, member_id))
        else:
            self.db.execute(
                "UPDATE members SET status = ?, last_seen = ? WHERE id = ?",
                (status, now, member_id)
            )

    def update_role(self, member_id: int, role_id: int) -> None:
        self.db.execute("UPDATE members SET role_id = ? WHERE id = ?", (role_id, member_id))

    def update_group(self, member_id: int, group_id: int) -> None:
        self.db.execute("UPDATE members SET group_id = ? WHERE id = ?", (group_id, member_id))

    def delete(self, member_id: int) -> bool:
        """Delete a member record safely (sessions & blocks cascade/clean)."""
        member = self.get_by_id(member_id)
        if not member:
            return False
        if member.username == "admin":
            return False
        self.db.execute("DELETE FROM sessions WHERE member_id = ?", (member_id,))
        self.db.execute("DELETE FROM member_blocks WHERE member_id = ?", (member_id,))
        self.db.execute("DELETE FROM member_resource_policies WHERE member_id = ?", (member_id,))
        cursor = self.db.execute("DELETE FROM members WHERE id = ?", (member_id,))
        return cursor.rowcount > 0

    def get_by_id(self, member_id: int) -> Optional[Member]:
        row = self.db.fetch_one("""
            SELECT m.*, r.name as role_name, g.name as group_name
            FROM members m
            LEFT JOIN roles r ON m.role_id = r.id
            LEFT JOIN groups g ON m.group_id = g.id
            WHERE m.id = ?
        """, (member_id,))
        if not row:
            return None
        return self._row_to_member(row)

    def get_by_username(self, username: str) -> Optional[Member]:
        row = self.db.fetch_one("""
            SELECT m.*, r.name as role_name, g.name as group_name
            FROM members m
            LEFT JOIN roles r ON m.role_id = r.id
            LEFT JOIN groups g ON m.group_id = g.id
            WHERE m.username = ?
        """, (username,))
        if not row:
            return None
        return self._row_to_member(row)

    def get_all(self, search: Optional[str] = None, status: Optional[str] = None) -> List[Member]:
        query = """
            SELECT m.*, r.name as role_name, g.name as group_name
            FROM members m
            LEFT JOIN roles r ON m.role_id = r.id
            LEFT JOIN groups g ON m.group_id = g.id
            WHERE 1=1
        """
        params = []
        if status:
            query += " AND m.status = ?"
            params.append(status)
        if search:
            query += " AND (m.username LIKE ? OR m.display_name LIKE ? OR m.last_ip LIKE ?)"
            term = f"%{search}%"
            params.extend([term, term, term])
        query += " ORDER BY m.id ASC"

        rows = self.db.fetch_all(query, tuple(params))
        members = [self._row_to_member(row) for row in rows]

        # Populate dynamic blocked & chat restriction flags
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for m in members:
            # Check block
            block_row = self.db.fetch_one("""
                SELECT id FROM member_blocks
                WHERE member_id = ? AND active = 1
                AND (expires_at IS NULL OR expires_at > ?)
            """, (m.id, now))
            m.is_blocked = (block_row is not None)

            # Check chat permission from effective policy
            policy_row = self.db.fetch_one("""
                SELECT allow_chat FROM member_resource_policies WHERE member_id = ?
            """, (m.id,))
            if policy_row is not None:
                m.is_chat_banned = (policy_row['allow_chat'] == 0)
            else:
                grp_row = self.db.fetch_one("""
                    SELECT allow_chat FROM group_policies WHERE group_id = ?
                """, (m.group_id,))
                m.is_chat_banned = (grp_row is not None and grp_row['allow_chat'] == 0)

        return members

    def count(self, status: Optional[str] = None) -> int:
        if status:
            row = self.db.fetch_one("SELECT COUNT(*) as cnt FROM members WHERE status = ?", (status,))
        else:
            row = self.db.fetch_one("SELECT COUNT(*) as cnt FROM members")
        return row['cnt'] if row else 0

    def count_blocked(self) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row = self.db.fetch_one("""
            SELECT COUNT(DISTINCT member_id) as cnt FROM member_blocks
            WHERE active = 1 AND (expires_at IS NULL OR expires_at > ?)
        """, (now,))
        return row['cnt'] if row else 0

    def count_chat_restricted(self) -> int:
        row = self.db.fetch_one("""
            SELECT COUNT(*) as cnt FROM (
                SELECT m.id FROM members m
                LEFT JOIN member_resource_policies p ON m.id = p.member_id
                LEFT JOIN group_policies gp ON m.group_id = gp.group_id
                WHERE COALESCE(p.allow_chat, gp.allow_chat, 1) = 0
            )
        """)
        return row['cnt'] if row else 0

    @staticmethod
    def _row_to_member(row) -> Member:
        return Member(
            id=row['id'],
            username=row['username'],
            display_name=row['display_name'] or row['username'],
            password_hash=row['password_hash'],
            salt=row['salt'],
            role_id=row['role_id'],
            group_id=row['group_id'],
            status=row['status'],
            last_ip=row['last_ip'] or "",
            last_hostname=row['last_hostname'] or "",
            created_at=row['created_at'],
            last_seen=row['last_seen'],
            role_name=row['role_name'] if 'role_name' in row.keys() and row['role_name'] else "Member",
            group_name=row['group_name'] if 'group_name' in row.keys() and row['group_name'] else "Members",
        )


class ResourcePolicyRepository:
    """Repository for individual member and group resource policies."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def get_for_member(self, member_id: int) -> Optional[MemberResourcePolicy]:
        row = self.db.fetch_one(
            "SELECT * FROM member_resource_policies WHERE member_id = ?",
            (member_id,)
        )
        if not row:
            return None
        return MemberResourcePolicy(
            id=row['id'],
            member_id=row['member_id'],
            max_connections=row['max_connections'],
            max_concurrent_transfers=row['max_concurrent_transfers'],
            max_file_size=row['max_file_size'],
            max_transfer_rate=row['max_transfer_rate'],
            allow_chat=bool(row['allow_chat']),
            allow_file_send=bool(row['allow_file_send']),
            allow_file_receive=bool(row['allow_file_receive']),
            allow_tcp_client=bool(row['allow_tcp_client']),
            allow_tcp_server=bool(row['allow_tcp_server']),
            allow_udp=bool(row['allow_udp']),
            session_timeout=row['session_timeout'],
            updated_at=row['updated_at'],
            updated_by=row['updated_by']
        )

    def upsert_for_member(self, policy: MemberResourcePolicy) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.execute("""
            INSERT INTO member_resource_policies 
            (member_id, max_connections, max_concurrent_transfers, max_file_size, max_transfer_rate,
             allow_chat, allow_file_send, allow_file_receive, allow_tcp_client, allow_tcp_server, allow_udp,
             session_timeout, updated_at, updated_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(member_id) DO UPDATE SET
                max_connections = excluded.max_connections,
                max_concurrent_transfers = excluded.max_concurrent_transfers,
                max_file_size = excluded.max_file_size,
                max_transfer_rate = excluded.max_transfer_rate,
                allow_chat = excluded.allow_chat,
                allow_file_send = excluded.allow_file_send,
                allow_file_receive = excluded.allow_file_receive,
                allow_tcp_client = excluded.allow_tcp_client,
                allow_tcp_server = excluded.allow_tcp_server,
                allow_udp = excluded.allow_udp,
                session_timeout = excluded.session_timeout,
                updated_at = excluded.updated_at,
                updated_by = excluded.updated_by
        """, (
            policy.member_id, policy.max_connections, policy.max_concurrent_transfers,
            policy.max_file_size, policy.max_transfer_rate,
            1 if policy.allow_chat else 0,
            1 if policy.allow_file_send else 0,
            1 if policy.allow_file_receive else 0,
            1 if policy.allow_tcp_client else 0,
            1 if policy.allow_tcp_server else 0,
            1 if policy.allow_udp else 0,
            policy.session_timeout, now, policy.updated_by
        ))

    def delete_for_member(self, member_id: int) -> None:
        self.db.execute("DELETE FROM member_resource_policies WHERE member_id = ?", (member_id,))

    def get_for_group(self, group_id: int) -> Optional[GroupPolicy]:
        row = self.db.fetch_one("SELECT * FROM group_policies WHERE group_id = ?", (group_id,))
        if not row:
            return None
        return GroupPolicy(
            id=row['id'],
            group_id=row['group_id'],
            max_connections=row['max_connections'],
            max_concurrent_transfers=row['max_concurrent_transfers'],
            max_file_size=row['max_file_size'],
            max_transfer_rate=row['max_transfer_rate'],
            allow_chat=bool(row['allow_chat']),
            allow_file_send=bool(row['allow_file_send']),
            allow_file_receive=bool(row['allow_file_receive']),
            allow_tcp_client=bool(row['allow_tcp_client']),
            allow_tcp_server=bool(row['allow_tcp_server']),
            allow_udp=bool(row['allow_udp']),
            session_timeout=row['session_timeout']
        )

    def upsert_for_group(self, policy: GroupPolicy) -> None:
        self.db.execute("""
            INSERT INTO group_policies
            (group_id, max_connections, max_concurrent_transfers, max_file_size, max_transfer_rate,
             allow_chat, allow_file_send, allow_file_receive, allow_tcp_client, allow_tcp_server, allow_udp, session_timeout)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_id) DO UPDATE SET
                max_connections = excluded.max_connections,
                max_concurrent_transfers = excluded.max_concurrent_transfers,
                max_file_size = excluded.max_file_size,
                max_transfer_rate = excluded.max_transfer_rate,
                allow_chat = excluded.allow_chat,
                allow_file_send = excluded.allow_file_send,
                allow_file_receive = excluded.allow_file_receive,
                allow_tcp_client = excluded.allow_tcp_client,
                allow_tcp_server = excluded.allow_tcp_server,
                allow_udp = excluded.allow_udp,
                session_timeout = excluded.session_timeout
        """, (
            policy.group_id, policy.max_connections, policy.max_concurrent_transfers,
            policy.max_file_size, policy.max_transfer_rate,
            1 if policy.allow_chat else 0,
            1 if policy.allow_file_send else 0,
            1 if policy.allow_file_receive else 0,
            1 if policy.allow_tcp_client else 0,
            1 if policy.allow_tcp_server else 0,
            1 if policy.allow_udp else 0,
            policy.session_timeout
        ))

    def get_all_groups(self) -> List[Group]:
        rows = self.db.fetch_all("SELECT * FROM groups ORDER BY id ASC")
        return [Group(id=r['id'], name=r['name'], description=r['description']) for r in rows]

    def get_effective_policy(self, member_id: int) -> MemberResourcePolicy:
        """Resolve policy by priority: Member Override -> Group Policy -> Default."""
        mem_pol = self.get_for_member(member_id)
        if mem_pol:
            return mem_pol

        # Lookup group
        row = self.db.fetch_one("SELECT group_id FROM members WHERE id = ?", (member_id,))
        group_id = row['group_id'] if row else 2
        grp_pol = self.get_for_group(group_id)
        if grp_pol:
            return MemberResourcePolicy(
                member_id=member_id,
                max_connections=grp_pol.max_connections,
                max_concurrent_transfers=grp_pol.max_concurrent_transfers,
                max_file_size=grp_pol.max_file_size,
                max_transfer_rate=grp_pol.max_transfer_rate,
                allow_chat=grp_pol.allow_chat,
                allow_file_send=grp_pol.allow_file_send,
                allow_file_receive=grp_pol.allow_file_receive,
                allow_tcp_client=grp_pol.allow_tcp_client,
                allow_tcp_server=grp_pol.allow_tcp_server,
                allow_udp=grp_pol.allow_udp,
                session_timeout=grp_pol.session_timeout,
                updated_by="GROUP_DEFAULT"
            )

        return MemberResourcePolicy(member_id=member_id, updated_by="SYSTEM_DEFAULT")


class BlockRepository:
    """Repository for managing application and member blocks."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add_block(self, block: MemberBlock) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = self.db.execute("""
            INSERT INTO member_blocks (member_id, block_type, reason, created_by, created_at, expires_at, active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (
            block.member_id, block.block_type, block.reason,
            block.created_by, block.created_at or now, block.expires_at
        ))
        return cursor.lastrowid

    def unblock(self, member_id: int) -> None:
        self.db.execute("UPDATE member_blocks SET active = 0 WHERE member_id = ?", (member_id,))

    def is_member_blocked(self, member_id: int) -> bool:
        """Check if member has an active block, expiring temporary blocks if needed."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Expire past temporary blocks
        self.db.execute("""
            UPDATE member_blocks SET active = 0
            WHERE member_id = ? AND active = 1 AND block_type = 'TEMPORARY' AND expires_at <= ?
        """, (member_id, now))

        row = self.db.fetch_one("""
            SELECT id FROM member_blocks
            WHERE member_id = ? AND active = 1
        """, (member_id,))
        return (row is not None)

    def get_active_block(self, member_id: int) -> Optional[MemberBlock]:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.execute("""
            UPDATE member_blocks SET active = 0
            WHERE member_id = ? AND active = 1 AND block_type = 'TEMPORARY' AND expires_at <= ?
        """, (member_id, now))

        row = self.db.fetch_one("""
            SELECT * FROM member_blocks
            WHERE member_id = ? AND active = 1
            ORDER BY id DESC LIMIT 1
        """, (member_id,))
        if not row:
            return None
        return MemberBlock(
            id=row['id'],
            member_id=row['member_id'],
            block_type=row['block_type'],
            reason=row['reason'],
            created_by=row['created_by'],
            created_at=row['created_at'],
            expires_at=row['expires_at'],
            active=bool(row['active'])
        )

    def get_all_blocks(self, active_only: bool = True) -> List[MemberBlock]:
        if active_only:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.db.execute("""
                UPDATE member_blocks SET active = 0
                WHERE active = 1 AND block_type = 'TEMPORARY' AND expires_at <= ?
            """, (now,))
            rows = self.db.fetch_all("SELECT * FROM member_blocks WHERE active = 1 ORDER BY id DESC")
        else:
            rows = self.db.fetch_all("SELECT * FROM member_blocks ORDER BY id DESC")

        return [
            MemberBlock(
                id=r['id'],
                member_id=r['member_id'],
                block_type=r['block_type'],
                reason=r['reason'],
                created_by=r['created_by'],
                created_at=r['created_at'],
                expires_at=r['expires_at'],
                active=bool(r['active'])
            ) for r in rows
        ]


class AuditRepository:
    """Repository for administrator audit logs."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, log: AuditLog) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = self.db.execute("""
            INSERT INTO audit_logs (actor_name, target_name, action, old_value, new_value, reason, result, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            log.actor_name, log.target_name, log.action,
            log.old_value, log.new_value, log.reason, log.result,
            log.created_at or now
        ))
        return cursor.lastrowid

    def get_recent(self, limit: int = 100, action: Optional[str] = None,
                   search: Optional[str] = None) -> List[AuditLog]:
        query = "SELECT * FROM audit_logs WHERE 1=1"
        params = []
        if action and action != "All":
            query += " AND action = ?"
            params.append(action)
        if search:
            query += " AND (actor_name LIKE ? OR target_name LIKE ? OR reason LIKE ? OR action LIKE ?)"
            term = f"%{search}%"
            params.extend([term, term, term, term])
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        rows = self.db.fetch_all(query, tuple(params))
        return [
            AuditLog(
                id=r['id'],
                actor_name=r['actor_name'],
                target_name=r['target_name'],
                action=r['action'],
                old_value=r['old_value'] or "",
                new_value=r['new_value'] or "",
                reason=r['reason'] or "",
                result=r['result'] or "SUCCESS",
                created_at=r['created_at']
            ) for r in rows
        ]

    def count(self) -> int:
        row = self.db.fetch_one("SELECT COUNT(*) as cnt FROM audit_logs")
        return row['cnt'] if row else 0


class SessionRepository:
    """Repository for user authentication tokens."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def create(self, token: str, member_id: int, expires_at: str) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.execute("""
            INSERT INTO sessions (token, member_id, created_at, expires_at)
            VALUES (?, ?, ?, ?)
        """, (token, member_id, now, expires_at))

    def get(self, token: str) -> Optional[Session]:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row = self.db.fetch_one("""
            SELECT s.*, m.username
            FROM sessions s
            JOIN members m ON s.member_id = m.id
            WHERE s.token = ? AND s.expires_at > ?
        """, (token, now))
        if not row:
            return None
        return Session(
            token=row['token'],
            member_id=row['member_id'],
            username=row['username'],
            created_at=row['created_at'],
            expires_at=row['expires_at']
        )

    def delete(self, token: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def delete_for_member(self, member_id: int) -> None:
        self.db.execute("DELETE FROM sessions WHERE member_id = ?", (member_id,))


# ─── Phase 03: Observations, History, Events & OUI Vendors ──────────────

class DeviceObservationRepository:
    """Repository for persisting device discovery observations."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, obs: DeviceObservation) -> int:
        now = obs.observed_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = self.db.execute(
            """INSERT INTO device_observations (
                   device_id, ip_address, ip_version, discovery_method,
                   observation_status, latency_ms, open_ports, observed_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (obs.device_id, obs.ip_address, obs.ip_version, obs.discovery_method,
             obs.observation_status, obs.latency_ms, obs.open_ports, now)
        )
        return cursor.lastrowid

    def get_by_device(self, device_id: int, limit: int = 50) -> List[DeviceObservation]:
        rows = self.db.fetch_all(
            "SELECT * FROM device_observations WHERE device_id = ? ORDER BY observed_at DESC, id DESC LIMIT ?",
            (device_id, limit)
        )
        return [
            DeviceObservation(
                id=r['id'],
                device_id=r['device_id'],
                ip_address=r['ip_address'],
                ip_version=r['ip_version'],
                discovery_method=r['discovery_method'],
                observation_status=r['observation_status'],
                latency_ms=r['latency_ms'],
                open_ports=r['open_ports'] or '',
                observed_at=r['observed_at'],
            )
            for r in rows
        ]


class DeviceHistoryRepository:
    """Repository for device lifecycle and change history."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, entry: DeviceHistoryEntry) -> int:
        now = entry.created_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = self.db.execute(
            """INSERT INTO device_history (
                   device_id, event_type, old_value, new_value, description, created_at
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (entry.device_id, entry.event_type, entry.old_value,
             entry.new_value, entry.description, now)
        )
        return cursor.lastrowid

    def get_latest_by_type(self, device_id: int, event_type: str) -> Optional[DeviceHistoryEntry]:
        row = self.db.fetch_one(
            """SELECT * FROM device_history
               WHERE device_id = ? AND event_type = ?
               ORDER BY created_at DESC, id DESC LIMIT 1""",
            (device_id, event_type)
        )
        return self._row_to_entry(row) if row else None

    def get_by_device(self, device_id: int, start_date: Optional[str] = None,
                      end_date: Optional[str] = None, limit: int = 200) -> List[DeviceHistoryEntry]:
        query = "SELECT * FROM device_history WHERE device_id = ?"
        params: list = [device_id]
        if start_date:
            query += " AND created_at >= ?"
            params.append(start_date)
        if end_date:
            query += " AND created_at <= ?"
            params.append(end_date)
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(limit)
        rows = self.db.fetch_all(query, tuple(params))
        return [self._row_to_entry(r) for r in rows]

    @staticmethod
    def _row_to_entry(r) -> DeviceHistoryEntry:
        return DeviceHistoryEntry(
            id=r['id'],
            device_id=r['device_id'],
            event_type=r['event_type'],
            old_value=r['old_value'] or '',
            new_value=r['new_value'] or '',
            description=r['description'] or '',
            created_at=r['created_at'],
        )


class NetworkEventRepository:
    """Repository for network change detection events and alerts."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, event: NetworkEvent) -> int:
        now = event.created_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor = self.db.execute(
            """INSERT INTO network_events (
                   device_id, device_label, event_type, severity,
                   title, description, is_read, dedup_key, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (event.device_id, event.device_label, event.event_type, event.severity,
             event.title, event.description, 1 if event.is_read else 0,
             event.dedup_key, now)
        )
        return cursor.lastrowid

    def find_recent_by_dedup_key(self, dedup_key: str, since_timestamp: str) -> Optional[NetworkEvent]:
        if not dedup_key:
            return None
        row = self.db.fetch_one(
            """SELECT * FROM network_events
               WHERE dedup_key = ? AND created_at >= ?
               ORDER BY created_at DESC, id DESC LIMIT 1""",
            (dedup_key, since_timestamp)
        )
        return self._row_to_event(row) if row else None

    def get_all(self, severity: Optional[str] = None, event_type: Optional[str] = None,
                device_id: Optional[int] = None, unread_only: bool = False,
                search: str = "", limit: int = 300) -> List[NetworkEvent]:
        query = "SELECT * FROM network_events WHERE 1=1"
        params: list = []
        if severity and severity != "ALL":
            query += " AND severity = ?"
            params.append(severity)
        if event_type and event_type != "ALL":
            query += " AND event_type = ?"
            params.append(event_type)
        if device_id is not None:
            query += " AND device_id = ?"
            params.append(device_id)
        if unread_only:
            query += " AND is_read = 0"
        if search:
            like = f"%{search}%"
            query += " AND (title LIKE ? OR description LIKE ? OR device_label LIKE ?)"
            params.extend([like, like, like])
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(limit)
        rows = self.db.fetch_all(query, tuple(params))
        return [self._row_to_event(r) for r in rows]

    def mark_read(self, event_id: int) -> None:
        self.db.execute("UPDATE network_events SET is_read = 1 WHERE id = ?", (event_id,))

    def mark_all_read(self) -> None:
        self.db.execute("UPDATE network_events SET is_read = 1 WHERE is_read = 0")

    def count_unread(self) -> int:
        row = self.db.fetch_one("SELECT COUNT(*) as cnt FROM network_events WHERE is_read = 0")
        return row['cnt'] if row else 0

    @staticmethod
    def _row_to_event(r) -> NetworkEvent:
        return NetworkEvent(
            id=r['id'],
            device_id=r['device_id'],
            device_label=r['device_label'] or '',
            event_type=r['event_type'],
            severity=r['severity'],
            title=r['title'],
            description=r['description'] or '',
            is_read=bool(r['is_read']),
            dedup_key=r['dedup_key'] or '',
            created_at=r['created_at'],
        )


class OUIVendorRepository:
    """Repository for administrator-managed MAC OUI vendor entries."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def upsert(self, mac_prefix: str, vendor_name: str) -> None:
        prefix = mac_prefix.upper().replace('-', ':').strip()[:8]
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.execute(
            """INSERT INTO oui_vendors (mac_prefix, vendor_name, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(mac_prefix) DO UPDATE SET
                   vendor_name = excluded.vendor_name,
                   updated_at = excluded.updated_at""",
            (prefix, vendor_name.strip(), now)
        )

    def get(self, mac_prefix: str) -> Optional[str]:
        prefix = mac_prefix.upper().replace('-', ':').strip()[:8]
        row = self.db.fetch_one(
            "SELECT vendor_name FROM oui_vendors WHERE mac_prefix = ?", (prefix,)
        )
        return row['vendor_name'] if row else None

    def get_all(self) -> dict:
        rows = self.db.fetch_all("SELECT mac_prefix, vendor_name FROM oui_vendors")
        return {r['mac_prefix']: r['vendor_name'] for r in rows}




# ─── Phase 04: Resource Management & Access Control Repositories ──────────────

def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ConnectionSessionRepository:
    """Repository for managed connection sessions and rejection records."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def create(self, session: ConnectionSession) -> int:
        now = _utc_now()
        cursor = self.db.execute(
            """INSERT INTO connection_sessions
               (session_key, user_id, username, device_id, connection_type, protocol,
                ip_version, local_address, remote_address, local_port, remote_port,
                started_at, last_activity, ended_at, status, rejection_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session.session_key,
                session.user_id,
                session.username,
                session.device_id,
                session.connection_type,
                session.protocol,
                session.ip_version,
                session.local_address,
                session.remote_address,
                session.local_port,
                session.remote_port,
                session.started_at or now,
                session.last_activity or now,
                session.ended_at,
                session.status,
                session.rejection_reason,
            ),
        )
        return cursor.lastrowid

    def update_status(self, session_key: str, status: str, ended_at: Optional[str] = None) -> None:
        now = _utc_now()
        self.db.execute(
            """UPDATE connection_sessions
               SET status = ?, last_activity = ?, ended_at = COALESCE(?, ended_at)
               WHERE session_key = ?""",
            (status, now, ended_at or (now if status != "ACTIVE" else None), session_key),
        )

    def touch_activity(self, session_key: str) -> None:
        self.db.execute(
            "UPDATE connection_sessions SET last_activity = ? WHERE session_key = ? AND status = 'ACTIVE'",
            (_utc_now(), session_key),
        )

    def get_active(
        self,
        user_id: Optional[int] = None,
        protocol: Optional[str] = None,
        ip_version: Optional[int] = None,
    ) -> List[ConnectionSession]:
        query = "SELECT * FROM connection_sessions WHERE status = 'ACTIVE'"
        params: list = []
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        if protocol and protocol != "ALL":
            query += " AND protocol = ?"
            params.append(protocol)
        if ip_version in (4, 6):
            query += " AND ip_version = ?"
            params.append(ip_version)
        query += " ORDER BY started_at DESC"
        return [self._row_to_session(r) for r in self.db.fetch_all(query, tuple(params))]

    def get_recent(self, status: Optional[str] = None, limit: int = 200) -> List[ConnectionSession]:
        query = "SELECT * FROM connection_sessions WHERE 1=1"
        params: list = []
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY started_at DESC, id DESC LIMIT ?"
        params.append(limit)
        return [self._row_to_session(r) for r in self.db.fetch_all(query, tuple(params))]

    def count_rejected(self) -> int:
        row = self.db.fetch_one("SELECT COUNT(*) as cnt FROM connection_sessions WHERE status = 'REJECTED'")
        return row["cnt"] if row else 0

    @staticmethod
    def _row_to_session(r) -> ConnectionSession:
        return ConnectionSession(
            id=r["id"],
            session_key=r["session_key"],
            user_id=r["user_id"],
            username=r["username"] or "",
            device_id=r["device_id"],
            connection_type=r["connection_type"],
            protocol=r["protocol"],
            ip_version=r["ip_version"],
            local_address=r["local_address"] or "",
            remote_address=r["remote_address"] or "",
            local_port=r["local_port"] or 0,
            remote_port=r["remote_port"] or 0,
            started_at=r["started_at"],
            last_activity=r["last_activity"],
            ended_at=r["ended_at"],
            status=r["status"],
            rejection_reason=r["rejection_reason"] or "",
        )


class UnifiedResourcePolicyRepository:
    """Repository for unified Phase 04 resource policies (GLOBAL, ROLE, USER, DEVICE)."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def upsert(self, policy: ResourcePolicy) -> int:
        now = _utc_now()
        if policy.id is not None:
            self.db.execute(
                """UPDATE resource_policies
                   SET policy_name = ?, policy_type = ?, scope_type = ?, scope_id = ?,
                       configuration_json = ?, is_enabled = ?, updated_at = ?
                   WHERE id = ?""",
                (
                    policy.policy_name,
                    policy.policy_type,
                    policy.scope_type,
                    policy.scope_id,
                    policy.configuration_json,
                    1 if policy.is_enabled else 0,
                    now,
                    policy.id,
                ),
            )
            return policy.id

        cursor = self.db.execute(
            """INSERT INTO resource_policies
               (policy_name, policy_type, scope_type, scope_id, configuration_json,
                is_enabled, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(policy_name) DO UPDATE SET
                   policy_type = excluded.policy_type,
                   scope_type = excluded.scope_type,
                   scope_id = excluded.scope_id,
                   configuration_json = excluded.configuration_json,
                   is_enabled = excluded.is_enabled,
                   updated_at = excluded.updated_at""",
            (
                policy.policy_name,
                policy.policy_type,
                policy.scope_type,
                policy.scope_id,
                policy.configuration_json,
                1 if policy.is_enabled else 0,
                policy.created_at or now,
                now,
            ),
        )
        return cursor.lastrowid

    def get_all(self, enabled_only: bool = False) -> List[ResourcePolicy]:
        query = "SELECT * FROM resource_policies"
        if enabled_only:
            query += " WHERE is_enabled = 1"
        query += " ORDER BY id ASC"
        return [self._row_to_policy(r) for r in self.db.fetch_all(query)]

    def get_by_id(self, policy_id: int) -> Optional[ResourcePolicy]:
        row = self.db.fetch_one("SELECT * FROM resource_policies WHERE id = ?", (policy_id,))
        return self._row_to_policy(row) if row else None

    def set_enabled(self, policy_id: int, enabled: bool) -> None:
        self.db.execute(
            "UPDATE resource_policies SET is_enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, _utc_now(), policy_id),
        )

    def delete(self, policy_id: int) -> None:
        self.db.execute("DELETE FROM resource_policies WHERE id = ?", (policy_id,))

    @staticmethod
    def _row_to_policy(r) -> ResourcePolicy:
        return ResourcePolicy(
            id=r["id"],
            policy_name=r["policy_name"],
            policy_type=r["policy_type"],
            scope_type=r["scope_type"],
            scope_id=r["scope_id"],
            configuration_json=r["configuration_json"] or "{}",
            is_enabled=bool(r["is_enabled"]),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )


class UserPermissionRepository:
    """Repository for explicit ALLOW/DENY permission overrides on roles or users."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def set_override(
        self,
        permission_key: str,
        effect: str,
        role_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> int:
        now = _utc_now()
        if user_id is not None:
            self.db.execute(
                "DELETE FROM user_permissions WHERE user_id = ? AND permission_key = ?",
                (user_id, permission_key),
            )
        elif role_id is not None:
            self.db.execute(
                "DELETE FROM user_permissions WHERE role_id = ? AND user_id IS NULL AND permission_key = ?",
                (role_id, permission_key),
            )
        cursor = self.db.execute(
            """INSERT INTO user_permissions (role_id, user_id, permission_key, effect, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (role_id, user_id, permission_key, effect.upper(), now, now),
        )
        return cursor.lastrowid

    def clear_override(
        self,
        permission_key: str,
        role_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> None:
        if user_id is not None:
            self.db.execute(
                "DELETE FROM user_permissions WHERE user_id = ? AND permission_key = ?",
                (user_id, permission_key),
            )
        elif role_id is not None:
            self.db.execute(
                "DELETE FROM user_permissions WHERE role_id = ? AND user_id IS NULL AND permission_key = ?",
                (role_id, permission_key),
            )

    def get_for_user(self, user_id: int) -> List[UserPermissionOverride]:
        rows = self.db.fetch_all(
            "SELECT * FROM user_permissions WHERE user_id = ?", (user_id,)
        )
        return [self._row_to_override(r) for r in rows]

    def get_for_role(self, role_id: int) -> List[UserPermissionOverride]:
        rows = self.db.fetch_all(
            "SELECT * FROM user_permissions WHERE role_id = ? AND user_id IS NULL", (role_id,)
        )
        return [self._row_to_override(r) for r in rows]

    def get_role_base_permissions(self, role_id: int) -> List[str]:
        rows = self.db.fetch_all(
            """SELECT p.permission_key
               FROM permissions p
               JOIN role_permissions rp ON p.id = rp.permission_id
               WHERE rp.role_id = ?""",
            (role_id,),
        )
        return [r["permission_key"] for r in rows]

    def grant_role_base_permission(self, role_id: int, permission_key: str) -> None:
        perm = self.db.fetch_one("SELECT id FROM permissions WHERE permission_key = ?", (permission_key,))
        if perm:
            self.db.execute(
                "INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)",
                (role_id, perm["id"]),
            )

    def revoke_role_base_permission(self, role_id: int, permission_key: str) -> None:
        perm = self.db.fetch_one("SELECT id FROM permissions WHERE permission_key = ?", (permission_key,))
        if perm:
            self.db.execute(
                "DELETE FROM role_permissions WHERE role_id = ? AND permission_id = ?",
                (role_id, perm["id"]),
            )

    @staticmethod
    def _row_to_override(r) -> UserPermissionOverride:
        return UserPermissionOverride(
            id=r["id"],
            role_id=r["role_id"],
            user_id=r["user_id"],
            permission_key=r["permission_key"],
            effect=r["effect"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )


class TransferUsageRepository:
    """Repository for individual file transfer byte accounting logs."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, log: TransferUsageLog) -> int:
        now = _utc_now()
        cursor = self.db.execute(
            """INSERT INTO transfer_usage_logs
               (user_id, transfer_id, filename, direction, declared_bytes,
                transferred_bytes, peak_speed_bps, avg_speed_bps, started_at,
                completed_at, status, rejection_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                log.user_id,
                log.transfer_id,
                log.filename,
                log.direction,
                log.declared_bytes,
                log.transferred_bytes,
                log.peak_speed_bps,
                log.avg_speed_bps,
                log.started_at or now,
                log.completed_at,
                log.status,
                log.rejection_reason,
            ),
        )
        return cursor.lastrowid

    def update_completion(
        self,
        log_id: int,
        transferred_bytes: int,
        status: str,
        peak_speed_bps: float = 0.0,
        avg_speed_bps: float = 0.0,
        rejection_reason: str = "",
    ) -> None:
        self.db.execute(
            """UPDATE transfer_usage_logs
               SET transferred_bytes = ?, status = ?, peak_speed_bps = ?,
                   avg_speed_bps = ?, completed_at = ?, rejection_reason = ?
               WHERE id = ?""",
            (
                transferred_bytes,
                status,
                peak_speed_bps,
                avg_speed_bps,
                _utc_now(),
                rejection_reason,
                log_id,
            ),
        )

    def get_range(
        self,
        start_utc: Optional[str] = None,
        end_utc: Optional[str] = None,
        user_id: Optional[int] = None,
        limit: int = 500,
    ) -> List[TransferUsageLog]:
        query = "SELECT * FROM transfer_usage_logs WHERE 1=1"
        params: list = []
        if user_id is not None:
            query += " AND user_id = ?"
            params.append(user_id)
        if start_utc:
            query += " AND started_at >= ?"
            params.append(start_utc)
        if end_utc:
            query += " AND started_at <= ?"
            params.append(end_utc)
        query += " ORDER BY started_at DESC, id DESC LIMIT ?"
        params.append(limit)
        return [self._row_to_log(r) for r in self.db.fetch_all(query, tuple(params))]

    @staticmethod
    def _row_to_log(r) -> TransferUsageLog:
        return TransferUsageLog(
            id=r["id"],
            user_id=r["user_id"],
            transfer_id=r["transfer_id"],
            filename=r["filename"] or "",
            direction=r["direction"],
            declared_bytes=r["declared_bytes"] or 0,
            transferred_bytes=r["transferred_bytes"] or 0,
            peak_speed_bps=r["peak_speed_bps"] or 0.0,
            avg_speed_bps=r["avg_speed_bps"] or 0.0,
            started_at=r["started_at"],
            completed_at=r["completed_at"],
            status=r["status"],
            rejection_reason=r["rejection_reason"] or "",
        )


class ResourceUsageRepository:
    """Repository for persistent per-user daily/weekly/monthly upload/download quotas."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add_bytes(
        self,
        user_id: int,
        period_type: str,
        period_start: str,
        uploaded_delta: int = 0,
        downloaded_delta: int = 0,
    ) -> None:
        now = _utc_now()
        self.db.execute(
            """INSERT INTO user_resource_usage
               (user_id, period_type, period_start, uploaded_bytes, downloaded_bytes, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id, period_type, period_start) DO UPDATE SET
                   uploaded_bytes = uploaded_bytes + excluded.uploaded_bytes,
                   downloaded_bytes = downloaded_bytes + excluded.downloaded_bytes,
                   updated_at = excluded.updated_at""",
            (user_id, period_type, period_start, max(0, uploaded_delta), max(0, downloaded_delta), now),
        )

    def get_usage(self, user_id: int, period_type: str, period_start: str) -> UserResourceUsage:
        row = self.db.fetch_one(
            """SELECT * FROM user_resource_usage
               WHERE user_id = ? AND period_type = ? AND period_start = ?""",
            (user_id, period_type, period_start),
        )
        if not row:
            return UserResourceUsage(
                user_id=user_id,
                period_type=period_type,
                period_start=period_start,
                uploaded_bytes=0,
                downloaded_bytes=0,
            )
        return UserResourceUsage(
            id=row["id"],
            user_id=row["user_id"],
            period_type=row["period_type"],
            period_start=row["period_start"],
            uploaded_bytes=row["uploaded_bytes"],
            downloaded_bytes=row["downloaded_bytes"],
            updated_at=row["updated_at"],
        )


class ResourceEventRepository:
    """Repository for resource threshold and policy violation events."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(self, event: ResourceEvent) -> int:
        now = event.created_at or _utc_now()
        cursor = self.db.execute(
            """INSERT INTO resource_events
               (user_id, event_type, resource_type, resource_value,
                threshold_value, severity, message, dedup_key, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event.user_id,
                event.event_type,
                event.resource_type,
                event.resource_value,
                event.threshold_value,
                event.severity,
                event.message,
                event.dedup_key,
                now,
            ),
        )
        return cursor.lastrowid

    def find_recent_by_dedup_key(self, dedup_key: str, since_utc: str) -> Optional[ResourceEvent]:
        row = self.db.fetch_one(
            """SELECT * FROM resource_events
               WHERE dedup_key = ? AND created_at >= ?
               ORDER BY id DESC LIMIT 1""",
            (dedup_key, since_utc),
        )
        return self._row_to_event(row) if row else None

    def get_recent(self, limit: int = 200, severity: Optional[str] = None) -> List[ResourceEvent]:
        query = "SELECT * FROM resource_events WHERE 1=1"
        params: list = []
        if severity and severity != "ALL":
            query += " AND severity = ?"
            params.append(severity)
        query += " ORDER BY created_at DESC, id DESC LIMIT ?"
        params.append(limit)
        return [self._row_to_event(r) for r in self.db.fetch_all(query, tuple(params))]

    @staticmethod
    def _row_to_event(r) -> ResourceEvent:
        return ResourceEvent(
            id=r["id"],
            user_id=r["user_id"],
            event_type=r["event_type"],
            resource_type=r["resource_type"],
            resource_value=r["resource_value"],
            threshold_value=r["threshold_value"],
            severity=r["severity"],
            message=r["message"] or "",
            dedup_key=r["dedup_key"] or "",
            created_at=r["created_at"],
        )


def _normalize_ip(ip_address: str) -> str:
    """Normalize IP strings (including IPv4-mapped IPv6 like ::ffff:192.168.1.15 -> 192.168.1.15)."""
    raw = (ip_address or "").strip().strip("[]")
    if not raw:
        return ""
    try:
        import ipaddress
        parsed = ipaddress.ip_address(raw)
        if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(parsed)
    except ValueError:
        return raw


class DeviceBlockRepository:
    """Repository for application-level device/IP blocks."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def block_device(
        self,
        ip_address: str,
        mac_address: str = "",
        device_id: Optional[int] = None,
        reason: str = "",
        blocked_by: str = "admin",
    ) -> int:
        clean_ip = _normalize_ip(ip_address)
        # Deactivate prior active blocks for same IP to avoid duplicates
        self.db.execute(
            "UPDATE device_blocks SET is_active = 0, unblocked_at = datetime('now') WHERE ip_address = ? AND is_active = 1",
            (clean_ip,),
        )
        cursor = self.db.execute(
            """INSERT INTO device_blocks (device_id, ip_address, mac_address, reason, blocked_by, is_active)
               VALUES (?, ?, ?, ?, ?, 1)""",
            (device_id, clean_ip, mac_address or "", reason or "Administrative device block", blocked_by),
        )
        return cursor.lastrowid

    def unblock_device(self, ip_address: str) -> bool:
        clean_ip = _normalize_ip(ip_address)
        cursor = self.db.execute(
            "UPDATE device_blocks SET is_active = 0, unblocked_at = datetime('now') WHERE ip_address = ? AND is_active = 1",
            (clean_ip,),
        )
        return cursor.rowcount > 0

    def is_ip_blocked(self, ip_address: str) -> bool:
        clean_ip = _normalize_ip(ip_address)
        if not clean_ip:
            return False
        row = self.db.fetch_one(
            "SELECT id FROM device_blocks WHERE ip_address = ? AND is_active = 1 LIMIT 1",
            (clean_ip,),
        )
        return row is not None

    def get_active_blocks(self) -> List[dict]:
        rows = self.db.fetch_all(
            "SELECT * FROM device_blocks WHERE is_active = 1 ORDER BY created_at DESC, id DESC"
        )
        return [dict(r) for r in rows]


class TrafficHistoryRepository:
    """Repository for persisting sampled network traffic throughput statistics."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def add(
        self,
        interface_name: str,
        download_bps: float,
        upload_bps: float,
        bytes_recv: int,
        bytes_sent: int,
    ) -> int:
        cursor = self.db.execute(
            """INSERT INTO traffic_history
               (interface_name, download_bps, upload_bps, bytes_recv, bytes_sent)
               VALUES (?, ?, ?, ?, ?)""",
            (interface_name or "All", float(download_bps), float(upload_bps), int(bytes_recv), int(bytes_sent)),
        )
        return cursor.lastrowid

    def get_recent(self, limit: int = 200, interface_name: Optional[str] = None) -> List[dict]:
        if interface_name and interface_name != "All":
            rows = self.db.fetch_all(
                "SELECT * FROM traffic_history WHERE interface_name = ? ORDER BY id DESC LIMIT ?",
                (interface_name, limit),
            )
        else:
            rows = self.db.fetch_all(
                "SELECT * FROM traffic_history ORDER BY id DESC LIMIT ?",
                (limit,),
            )
        return [dict(r) for r in rows]

    def clear(self) -> None:
        self.db.execute("DELETE FROM traffic_history")


class DeviceResourceQuotaRepository:
    """Repository for per-device resource allocations (MB quota, bandwidth, permissions)."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def upsert(
        self,
        device_id: Optional[int],
        ip_address: str,
        mac_address: str = "",
        allocated_quota_mb: float = 0.0,
        max_file_size_mb: float = 0.0,
        max_bandwidth_kbps: int = 0,
        max_connections: int = 0,
        allow_chat: bool = True,
        allow_file_send: bool = True,
        allow_file_receive: bool = True,
        allow_tcp: bool = True,
        allow_udp: bool = True,
        updated_by: str = "admin",
    ) -> dict:
        existing = (
            self.get_by_device_id(device_id) if device_id is not None else self.get_by_ip(ip_address)
        )
        if existing is None and ip_address:
            existing = self.get_by_ip(ip_address)

        params = (
            device_id,
            ip_address,
            mac_address or "",
            float(allocated_quota_mb),
            float(max_file_size_mb),
            int(max_bandwidth_kbps),
            int(max_connections),
            1 if allow_chat else 0,
            1 if allow_file_send else 0,
            1 if allow_file_receive else 0,
            1 if allow_tcp else 0,
            1 if allow_udp else 0,
            updated_by or "admin",
        )
        if existing is not None:
            self.db.execute(
                """UPDATE device_resource_quotas
                   SET device_id = COALESCE(?, device_id),
                       ip_address = ?,
                       mac_address = ?,
                       allocated_quota_mb = ?,
                       max_file_size_mb = ?,
                       max_bandwidth_kbps = ?,
                       max_connections = ?,
                       allow_chat = ?,
                       allow_file_send = ?,
                       allow_file_receive = ?,
                       allow_tcp = ?,
                       allow_udp = ?,
                       updated_by = ?,
                       updated_at = datetime('now')
                   WHERE id = ?""",
                params + (existing["id"],),
            )
            return self.get_by_ip(ip_address) or dict(existing)

        self.db.execute(
            """INSERT INTO device_resource_quotas
               (device_id, ip_address, mac_address, allocated_quota_mb, max_file_size_mb,
                max_bandwidth_kbps, max_connections, allow_chat, allow_file_send,
                allow_file_receive, allow_tcp, allow_udp, updated_by, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
            params,
        )
        return self.get_by_ip(ip_address) or {}

    def get_by_device_id(self, device_id: int) -> Optional[dict]:
        row = self.db.fetch_one(
            "SELECT * FROM device_resource_quotas WHERE device_id = ?",
            (device_id,),
        )
        return dict(row) if row else None

    def get_by_ip(self, ip_address: str) -> Optional[dict]:
        clean_ip = _normalize_ip(ip_address)
        if not clean_ip:
            return None
        row = self.db.fetch_one(
            "SELECT * FROM device_resource_quotas WHERE ip_address = ? ORDER BY id DESC LIMIT 1",
            (clean_ip,),
        )
        return dict(row) if row else None

    def get_all(self) -> List[dict]:
        rows = self.db.fetch_all("SELECT * FROM device_resource_quotas ORDER BY ip_address ASC")
        return [dict(r) for r in rows]

    def add_used_bytes(self, ip_address: str, delta_bytes: int) -> None:
        clean_ip = _normalize_ip(ip_address)
        if not clean_ip or delta_bytes <= 0:
            return
        self.db.execute(
            """UPDATE device_resource_quotas
               SET used_bytes = used_bytes + ?, updated_at = datetime('now')
               WHERE ip_address = ?""",
            (int(delta_bytes), clean_ip),
        )

    def reset_usage(self, device_id: int) -> bool:
        cursor = self.db.execute(
            "UPDATE device_resource_quotas SET used_bytes = 0, updated_at = datetime('now') WHERE device_id = ?",
            (device_id,),
        )
        return cursor.rowcount > 0

    def delete(self, device_id: int) -> bool:
        cursor = self.db.execute(
            "DELETE FROM device_resource_quotas WHERE device_id = ?",
            (device_id,),
        )
        return cursor.rowcount > 0
