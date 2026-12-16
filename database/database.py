"""Database manager for SQLite operations."""
import sqlite3
import threading
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages SQLite database connections and schema initialization."""

    _instance: Optional['DatabaseManager'] = None
    _lock = threading.Lock()

    def __init__(self, db_path: str):
        """Initialize database manager.

        Args:
            db_path: Path to the SQLite database file.
        """
        self.db_path = db_path
        self._local = threading.local()
        self._ensure_directory()
        self._init_database()

    @classmethod
    def get_instance(cls, db_path: Optional[str] = None) -> 'DatabaseManager':
        """Get or create singleton instance.

        Args:
            db_path: Path to database file (required on first call).

        Returns:
            DatabaseManager singleton instance.
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    if db_path is None:
                        raise ValueError("db_path required for first initialization")
                    cls._instance = cls(db_path)
        return cls._instance

    def _ensure_directory(self) -> None:
        """Create database directory if it doesn't exist."""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

    def get_connection(self) -> sqlite3.Connection:
        """Get a thread-local database connection.

        Returns:
            sqlite3.Connection for the current thread.
        """
        if not hasattr(self._local, 'connection') or self._local.connection is None:
            self._local.connection = sqlite3.connect(
                self.db_path,
                timeout=10.0,
                check_same_thread=False
            )
            self._local.connection.row_factory = sqlite3.Row
            self._local.connection.execute("PRAGMA journal_mode=WAL")
            self._local.connection.execute("PRAGMA foreign_keys=ON")
        return self._local.connection

    def _init_database(self) -> None:
        """Initialize database schema."""
        conn = self.get_connection()
        cursor = conn.cursor()

        cursor.executescript("""
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip_address TEXT NOT NULL,
                hostname TEXT DEFAULT '',
                mac_address TEXT DEFAULT '',
                status TEXT DEFAULT 'UNKNOWN',
                response_time REAL,
                last_seen TEXT,
                first_discovered TEXT DEFAULT (datetime('now', 'localtime')),
                notes TEXT DEFAULT '',
                UNIQUE(ip_address)
            );

            CREATE TABLE IF NOT EXISTS connections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_address TEXT NOT NULL,
                local_port INTEGER NOT NULL,
                remote_address TEXT DEFAULT '',
                remote_port INTEGER DEFAULT 0,
                protocol TEXT DEFAULT 'TCP',
                state TEXT DEFAULT 'UNKNOWN',
                pid INTEGER,
                process_name TEXT DEFAULT '',
                timestamp TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS network_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT DEFAULT (datetime('now', 'localtime')),
                level TEXT DEFAULT 'INFO',
                module TEXT DEFAULT '',
                message TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS transfers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                file_size INTEGER DEFAULT 0,
                direction TEXT DEFAULT 'SEND',
                remote_address TEXT DEFAULT '',
                remote_port INTEGER DEFAULT 0,
                status TEXT DEFAULT 'PENDING',
                bytes_transferred INTEGER DEFAULT 0,
                speed REAL DEFAULT 0.0,
                start_time TEXT DEFAULT (datetime('now', 'localtime')),
                end_time TEXT,
                error_message TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                category TEXT DEFAULT 'general'
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                message TEXT NOT NULL,
                ip_address TEXT DEFAULT '',
                timestamp TEXT DEFAULT (datetime('now', 'localtime')),
                is_sent INTEGER DEFAULT 0
            );

            -- ─── LAN Administrator & Access Control ──────────────
            CREATE TABLE IF NOT EXISTS roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                description TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                permission_key TEXT UNIQUE NOT NULL,
                description TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS role_permissions (
                role_id INTEGER NOT NULL,
                permission_id INTEGER NOT NULL,
                PRIMARY KEY (role_id, permission_id),
                FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE CASCADE,
                FOREIGN KEY (permission_id) REFERENCES permissions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                description TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS group_policies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER UNIQUE NOT NULL,
                max_connections INTEGER DEFAULT 5,
                max_concurrent_transfers INTEGER DEFAULT 2,
                max_file_size INTEGER DEFAULT 52428800,
                max_transfer_rate INTEGER DEFAULT 0,
                allow_chat INTEGER DEFAULT 1,
                allow_file_send INTEGER DEFAULT 1,
                allow_file_receive INTEGER DEFAULT 1,
                allow_tcp_client INTEGER DEFAULT 1,
                allow_tcp_server INTEGER DEFAULT 0,
                allow_udp INTEGER DEFAULT 1,
                session_timeout INTEGER DEFAULT 3600,
                FOREIGN KEY (group_id) REFERENCES groups(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                display_name TEXT DEFAULT '',
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                role_id INTEGER DEFAULT 2,
                group_id INTEGER DEFAULT 2,
                status TEXT DEFAULT 'OFFLINE',
                last_ip TEXT DEFAULT '',
                last_hostname TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                last_seen TEXT,
                FOREIGN KEY (role_id) REFERENCES roles(id),
                FOREIGN KEY (group_id) REFERENCES groups(id)
            );

            CREATE TABLE IF NOT EXISTS member_resource_policies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER UNIQUE NOT NULL,
                max_connections INTEGER DEFAULT 5,
                max_concurrent_transfers INTEGER DEFAULT 2,
                max_file_size INTEGER DEFAULT 52428800,
                max_transfer_rate INTEGER DEFAULT 0,
                allow_chat INTEGER DEFAULT 1,
                allow_file_send INTEGER DEFAULT 1,
                allow_file_receive INTEGER DEFAULT 1,
                allow_tcp_client INTEGER DEFAULT 1,
                allow_tcp_server INTEGER DEFAULT 0,
                allow_udp INTEGER DEFAULT 1,
                session_timeout INTEGER DEFAULT 3600,
                updated_at TEXT DEFAULT (datetime('now', 'localtime')),
                updated_by TEXT DEFAULT 'SYSTEM',
                FOREIGN KEY (member_id) REFERENCES members(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS member_blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                member_id INTEGER NOT NULL,
                block_type TEXT DEFAULT 'PERMANENT',
                reason TEXT DEFAULT '',
                created_by TEXT DEFAULT 'Administrator',
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                expires_at TEXT,
                active INTEGER DEFAULT 1,
                FOREIGN KEY (member_id) REFERENCES members(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_name TEXT DEFAULT 'SYSTEM',
                target_name TEXT DEFAULT '',
                action TEXT NOT NULL,
                old_value TEXT DEFAULT '',
                new_value TEXT DEFAULT '',
                reason TEXT DEFAULT '',
                result TEXT DEFAULT 'SUCCESS',
                created_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                member_id INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                expires_at TEXT NOT NULL,
                FOREIGN KEY (member_id) REFERENCES members(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS device_addresses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER NOT NULL,
                ip_address TEXT NOT NULL,
                ip_version INTEGER NOT NULL DEFAULT 4,
                scope_id TEXT DEFAULT '',
                interface_name TEXT DEFAULT '',
                address_type TEXT DEFAULT 'private',
                is_primary INTEGER DEFAULT 1,
                first_seen TEXT DEFAULT (datetime('now', 'localtime')),
                last_seen TEXT DEFAULT (datetime('now', 'localtime')),
                UNIQUE(device_id, ip_address),
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS device_observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER NOT NULL,
                ip_address TEXT NOT NULL,
                ip_version INTEGER NOT NULL DEFAULT 4,
                discovery_method TEXT NOT NULL,
                observation_status TEXT NOT NULL DEFAULT 'UNKNOWN',
                latency_ms REAL,
                open_ports TEXT DEFAULT '',
                observed_at TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS device_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                old_value TEXT DEFAULT '',
                new_value TEXT DEFAULT '',
                description TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS network_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER,
                device_label TEXT DEFAULT '',
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'INFO',
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                is_read INTEGER DEFAULT 0,
                dedup_key TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS oui_vendors (
                mac_prefix TEXT PRIMARY KEY,
                vendor_name TEXT NOT NULL,
                updated_at TEXT DEFAULT (datetime('now', 'localtime'))
            );

            -- Indexes for performance
            CREATE INDEX IF NOT EXISTS idx_devices_status ON devices(status);
            CREATE INDEX IF NOT EXISTS idx_devices_ip ON devices(ip_address);
            CREATE INDEX IF NOT EXISTS idx_device_addresses_device_id ON device_addresses(device_id);
            CREATE INDEX IF NOT EXISTS idx_device_addresses_ip ON device_addresses(ip_address);
            CREATE INDEX IF NOT EXISTS idx_device_addresses_version ON device_addresses(ip_version);
            CREATE INDEX IF NOT EXISTS idx_device_obs_device_id ON device_observations(device_id);
            CREATE INDEX IF NOT EXISTS idx_device_obs_time ON device_observations(observed_at);
            CREATE INDEX IF NOT EXISTS idx_device_history_device_id ON device_history(device_id);
            CREATE INDEX IF NOT EXISTS idx_device_history_time ON device_history(created_at);
            CREATE INDEX IF NOT EXISTS idx_network_events_severity ON network_events(severity);
            CREATE INDEX IF NOT EXISTS idx_network_events_read ON network_events(is_read);
            CREATE INDEX IF NOT EXISTS idx_network_events_dedup ON network_events(dedup_key);
            CREATE INDEX IF NOT EXISTS idx_network_events_time ON network_events(created_at);
            CREATE INDEX IF NOT EXISTS idx_connections_timestamp ON connections(timestamp);
            CREATE INDEX IF NOT EXISTS idx_logs_level ON network_logs(level);
            CREATE INDEX IF NOT EXISTS idx_logs_timestamp ON network_logs(timestamp);
            CREATE INDEX IF NOT EXISTS idx_transfers_status ON transfers(status);
            CREATE INDEX IF NOT EXISTS idx_members_username ON members(username);
            CREATE INDEX IF NOT EXISTS idx_members_status ON members(status);
            CREATE INDEX IF NOT EXISTS idx_member_blocks_member_id ON member_blocks(member_id);
            CREATE INDEX IF NOT EXISTS idx_member_blocks_active ON member_blocks(active);
            CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs(created_at);
            CREATE INDEX IF NOT EXISTS idx_audit_logs_action ON audit_logs(action);
            CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(token);

            -- ─── Phase 04: Resource Management & Access Control ──────────
            CREATE TABLE IF NOT EXISTS connection_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_key TEXT UNIQUE NOT NULL,
                user_id INTEGER,
                username TEXT DEFAULT '',
                device_id INTEGER,
                connection_type TEXT NOT NULL,
                protocol TEXT NOT NULL DEFAULT 'TCP',
                ip_version INTEGER NOT NULL DEFAULT 4,
                local_address TEXT DEFAULT '',
                remote_address TEXT DEFAULT '',
                local_port INTEGER DEFAULT 0,
                remote_port INTEGER DEFAULT 0,
                started_at TEXT NOT NULL,
                last_activity TEXT NOT NULL,
                ended_at TEXT,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                rejection_reason TEXT DEFAULT '',
                FOREIGN KEY (user_id) REFERENCES members(id) ON DELETE SET NULL,
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS resource_policies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                policy_name TEXT UNIQUE NOT NULL,
                policy_type TEXT NOT NULL,
                scope_type TEXT NOT NULL DEFAULT 'GLOBAL',
                scope_id INTEGER,
                configuration_json TEXT NOT NULL DEFAULT '{}',
                is_enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role_id INTEGER,
                user_id INTEGER,
                permission_key TEXT NOT NULL,
                effect TEXT NOT NULL DEFAULT 'ALLOW',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES members(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS transfer_usage_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                transfer_id INTEGER,
                filename TEXT DEFAULT '',
                direction TEXT NOT NULL DEFAULT 'UPLOAD',
                declared_bytes INTEGER DEFAULT 0,
                transferred_bytes INTEGER DEFAULT 0,
                peak_speed_bps REAL DEFAULT 0.0,
                avg_speed_bps REAL DEFAULT 0.0,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                status TEXT NOT NULL DEFAULT 'PENDING',
                rejection_reason TEXT DEFAULT '',
                FOREIGN KEY (user_id) REFERENCES members(id) ON DELETE SET NULL,
                FOREIGN KEY (transfer_id) REFERENCES transfers(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS user_resource_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                period_type TEXT NOT NULL,
                period_start TEXT NOT NULL,
                uploaded_bytes INTEGER NOT NULL DEFAULT 0,
                downloaded_bytes INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, period_type, period_start),
                FOREIGN KEY (user_id) REFERENCES members(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS resource_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                event_type TEXT NOT NULL,
                resource_type TEXT NOT NULL,
                resource_value REAL DEFAULT 0.0,
                threshold_value REAL DEFAULT 0.0,
                severity TEXT NOT NULL DEFAULT 'WARNING',
                message TEXT DEFAULT '',
                dedup_key TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES members(id) ON DELETE SET NULL
            );

            CREATE INDEX IF NOT EXISTS idx_conn_sessions_status ON connection_sessions(status);
            CREATE INDEX IF NOT EXISTS idx_conn_sessions_user ON connection_sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_conn_sessions_proto ON connection_sessions(protocol);
            CREATE INDEX IF NOT EXISTS idx_res_policies_scope ON resource_policies(scope_type, scope_id);
            CREATE INDEX IF NOT EXISTS idx_user_perms_role ON user_permissions(role_id, permission_key);
            CREATE INDEX IF NOT EXISTS idx_user_perms_user ON user_permissions(user_id, permission_key);
            CREATE INDEX IF NOT EXISTS idx_transfer_usage_user ON transfer_usage_logs(user_id, started_at);
            CREATE INDEX IF NOT EXISTS idx_user_res_usage_key ON user_resource_usage(user_id, period_type, period_start);
            CREATE INDEX IF NOT EXISTS idx_resource_events_dedup ON resource_events(dedup_key, created_at);

            -- ─── Phase 06: Device Blocking & Traffic History ─────────────
            CREATE TABLE IF NOT EXISTS device_blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER,
                ip_address TEXT NOT NULL,
                mac_address TEXT DEFAULT '',
                reason TEXT DEFAULT '',
                blocked_by TEXT DEFAULT 'admin',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT DEFAULT (datetime('now')),
                unblocked_at TEXT,
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS traffic_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                interface_name TEXT DEFAULT 'All',
                download_bps REAL DEFAULT 0.0,
                upload_bps REAL DEFAULT 0.0,
                bytes_recv INTEGER DEFAULT 0,
                bytes_sent INTEGER DEFAULT 0,
                recorded_at TEXT DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_device_blocks_ip_active ON device_blocks(ip_address, is_active);
            CREATE INDEX IF NOT EXISTS idx_traffic_history_time ON traffic_history(recorded_at);

            CREATE TABLE IF NOT EXISTS device_resource_quotas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER UNIQUE,
                ip_address TEXT NOT NULL,
                mac_address TEXT DEFAULT '',
                allocated_quota_mb REAL NOT NULL DEFAULT 0.0,
                used_bytes INTEGER NOT NULL DEFAULT 0,
                max_file_size_mb REAL NOT NULL DEFAULT 0.0,
                max_bandwidth_kbps INTEGER NOT NULL DEFAULT 0,
                max_connections INTEGER NOT NULL DEFAULT 0,
                allow_chat INTEGER NOT NULL DEFAULT 1,
                allow_file_send INTEGER NOT NULL DEFAULT 1,
                allow_file_receive INTEGER NOT NULL DEFAULT 1,
                allow_tcp INTEGER NOT NULL DEFAULT 1,
                allow_udp INTEGER NOT NULL DEFAULT 1,
                updated_by TEXT DEFAULT 'admin',
                updated_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_dev_quota_ip ON device_resource_quotas(ip_address);
        """)

        # Safe dual-stack, Phase 03, & Phase 04 schema migrations for existing databases
        self._migrate_dual_stack(cursor)
        self._migrate_phase3(cursor)
        self._migrate_phase4(cursor)
        self._migrate_phase6(cursor)

        # Seed default roles, permissions, groups, and admin account
        self._seed_default_data(cursor)

        conn.commit()
        logger.info("Database initialized successfully at %s", self.db_path)

    def _migrate_dual_stack(self, cursor: sqlite3.Cursor) -> None:
        """Safely migrate existing tables for Dual-Stack IPv4/IPv6 support without data loss."""
        cursor.execute("PRAGMA table_info(devices)")
        device_cols = {row[1] for row in cursor.fetchall()}

        migrations_devices = [
            ("ip_version", "INTEGER DEFAULT 4"),
            ("scope_id", "TEXT DEFAULT ''"),
            ("interface_name", "TEXT DEFAULT ''"),
            ("discovery_method", "TEXT DEFAULT ''"),
        ]
        for col_name, col_def in migrations_devices:
            if col_name not in device_cols:
                cursor.execute(f"ALTER TABLE devices ADD COLUMN {col_name} {col_def}")

        cursor.execute("PRAGMA table_info(connections)")
        conn_cols = {row[1] for row in cursor.fetchall()}
        if "ip_version" not in conn_cols:
            cursor.execute("ALTER TABLE connections ADD COLUMN ip_version INTEGER DEFAULT 4")

        # Create index on devices(ip_version) after ensuring column exists
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_devices_ip_version ON devices(ip_version)")

        # Ensure existing IPv6 rows (if any) have ip_version=6
        cursor.execute(
            "UPDATE devices SET ip_version = 6 WHERE ip_address LIKE '%:%' AND (ip_version IS NULL OR ip_version = 4)"
        )

        # Backfill device_addresses for existing devices safely
        cursor.execute("""
            INSERT OR IGNORE INTO device_addresses (
                device_id, ip_address, ip_version, scope_id, interface_name,
                address_type, is_primary, first_seen, last_seen
            )
            SELECT
                id,
                ip_address,
                COALESCE(ip_version, CASE WHEN ip_address LIKE '%:%' THEN 6 ELSE 4 END),
                COALESCE(scope_id, ''),
                COALESCE(interface_name, ''),
                CASE
                    WHEN ip_address LIKE 'fe80:%' OR ip_address LIKE '169.254.%' THEN 'link_local'
                    WHEN ip_address IN ('127.0.0.1', '::1') THEN 'loopback'
                    ELSE 'private'
                END,
                1,
                COALESCE(first_discovered, datetime('now', 'localtime')),
                COALESCE(last_seen, datetime('now', 'localtime'))
            FROM devices
        """)

    def _migrate_phase3(self, cursor: sqlite3.Cursor) -> None:
        """Safely migrate devices table for Phase 03 identification, classification & lifecycle."""
        cursor.execute("PRAGMA table_info(devices)")
        device_cols = {row[1] for row in cursor.fetchall()}

        phase3_cols = [
            ("display_name", "TEXT DEFAULT ''"),
            ("vendor", "TEXT DEFAULT ''"),
            ("device_type", "TEXT DEFAULT 'Unknown Device'"),
            ("last_successful_response", "TEXT"),
            ("last_discovery_method", "TEXT DEFAULT ''"),
            ("missed_scans", "INTEGER DEFAULT 0"),
        ]
        needs_migration = any(col not in device_cols for col, _ in phase3_cols)
        if needs_migration and Path(self.db_path).exists() and Path(self.db_path).stat().st_size > 0:
            try:
                import shutil
                backup_file = f"{self.db_path}.pre_phase3.bak"
                if not Path(backup_file).exists():
                    shutil.copy2(self.db_path, backup_file)
            except Exception as e:
                logger.debug("Pre-migration backup skipped: %s", e)

        for col_name, col_def in phase3_cols:
            if col_name not in device_cols:
                cursor.execute(f"ALTER TABLE devices ADD COLUMN {col_name} {col_def}")

        cursor.execute("CREATE INDEX IF NOT EXISTS idx_devices_type ON devices(device_type)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_devices_mac ON devices(mac_address)")

    def _migrate_phase4(self, cursor: sqlite3.Cursor) -> None:
        """Safely migrate existing databases for Phase 04 resource management."""
        import shutil
        if self.db_path != ":memory:" and Path(self.db_path).exists():
            cursor.execute("SELECT COUNT(*) FROM resource_policies")
            if cursor.fetchone()[0] == 0:
                cursor.execute("SELECT COUNT(*) FROM members")
                if cursor.fetchone()[0] > 0:
                    bak_path = f"{self.db_path}.pre_phase4.bak"
                    if not Path(bak_path).exists():
                        try:
                            shutil.copy2(self.db_path, bak_path)
                        except OSError as exc:
                            logger.warning("Could not create pre-Phase 04 backup: %s", exc)

    def _migrate_phase6(self, cursor: sqlite3.Cursor) -> None:
        """Ensure Phase 06 device_blocks and traffic_history tables exist."""
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS device_blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER,
                ip_address TEXT NOT NULL,
                mac_address TEXT DEFAULT '',
                reason TEXT DEFAULT '',
                blocked_by TEXT DEFAULT 'admin',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT DEFAULT (datetime('now')),
                unblocked_at TEXT,
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE SET NULL
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS traffic_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                interface_name TEXT DEFAULT 'All',
                download_bps REAL DEFAULT 0.0,
                upload_bps REAL DEFAULT 0.0,
                bytes_recv INTEGER DEFAULT 0,
                bytes_sent INTEGER DEFAULT 0,
                recorded_at TEXT DEFAULT (datetime('now'))
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_device_blocks_ip_active ON device_blocks(ip_address, is_active)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_traffic_history_time ON traffic_history(recorded_at)")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS device_resource_quotas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id INTEGER UNIQUE,
                ip_address TEXT NOT NULL,
                mac_address TEXT DEFAULT '',
                allocated_quota_mb REAL NOT NULL DEFAULT 0.0,
                used_bytes INTEGER NOT NULL DEFAULT 0,
                max_file_size_mb REAL NOT NULL DEFAULT 0.0,
                max_bandwidth_kbps INTEGER NOT NULL DEFAULT 0,
                max_connections INTEGER NOT NULL DEFAULT 0,
                allow_chat INTEGER NOT NULL DEFAULT 1,
                allow_file_send INTEGER NOT NULL DEFAULT 1,
                allow_file_receive INTEGER NOT NULL DEFAULT 1,
                allow_tcp INTEGER NOT NULL DEFAULT 1,
                allow_udp INTEGER NOT NULL DEFAULT 1,
                updated_by TEXT DEFAULT 'admin',
                updated_at TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (device_id) REFERENCES devices(id) ON DELETE CASCADE
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_dev_quota_ip ON device_resource_quotas(ip_address)")

    def _seed_default_data(self, cursor: sqlite3.Cursor) -> None:
        """Seed initial roles, permissions, groups, and default accounts if not present."""
        import hashlib
        import secrets

        # 1. Roles
        cursor.execute("INSERT OR IGNORE INTO roles (id, name, description) VALUES (1, 'Administrator', 'Full control over LAN and members')")
        cursor.execute("INSERT OR IGNORE INTO roles (id, name, description) VALUES (2, 'Member', 'Standard LAN participant')")
        cursor.execute("INSERT OR IGNORE INTO roles (id, name, description) VALUES (3, 'Network Manager', 'Device discovery, connection management, diagnostics, and resource monitoring')")

        # 2. Permissions (existing 1-10 + Phase 04 granular service permissions 11-21)
        permissions = [
            (1, 'admin.dashboard', 'Access LAN Admin Dashboard'),
            (2, 'member.manage', 'Manage members, edit roles, and revoke access'),
            (3, 'resource.configure', 'Configure resource allocation policies'),
            (4, 'chat.moderate', 'Ban or unban chat, mute members'),
            (5, 'member.block', 'Block or unblock members from application services'),
            (6, 'audit.view', 'View administrator audit logs'),
            (7, 'chat.use', 'Participate in LAN chat'),
            (8, 'file.transfer', 'Send and receive files'),
            (9, 'tcp.use', 'Use TCP client services'),
            (10, 'udp.use', 'Use UDP messaging services'),
            (11, 'network.tcp.use', 'Use TCP client/server communication'),
            (12, 'network.udp.use', 'Use UDP communication'),
            (13, 'network.chat.use', 'Participate in LAN Chat'),
            (14, 'file.upload', 'Upload / send files'),
            (15, 'file.download', 'Download / receive files'),
            (16, 'device.discovery', 'Run LAN device discovery'),
            (17, 'network.diagnostics', 'Run ping, DNS, and port diagnostics'),
            (18, 'connection.manage', 'View and disconnect active connections'),
            (19, 'resource.view', 'View resource usage and monitoring'),
            (20, 'device.manage', 'Edit/classify/block devices'),
            (21, 'admin.resource.manage', 'Manage resource policies, quotas, and permissions'),
        ]
        cursor.executemany("INSERT OR IGNORE INTO permissions (id, permission_key, description) VALUES (?, ?, ?)", permissions)

        # 3. Role Permissions
        # Admin gets all (1 to 21)
        admin_perms = [(1, p_id) for p_id in range(1, 22)]
        cursor.executemany("INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)", admin_perms)
        # Member gets standard LAN permissions (7 to 10 + 11 to 17)
        member_perms = [(2, p_id) for p_id in (7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17)]
        cursor.executemany("INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)", member_perms)
        # Network Manager gets discovery, diagnostics, connection management, resource monitoring, device management
        netmgr_perms = [(3, p_id) for p_id in (11, 12, 16, 17, 18, 19, 20)]
        cursor.executemany("INSERT OR IGNORE INTO role_permissions (role_id, permission_id) VALUES (?, ?)", netmgr_perms)

        # 4. Groups & Group Policies
        groups = [
            (1, 'Administrators', 'System and network administrators'),
            (2, 'Members', 'Standard trusted LAN users'),
            (3, 'Guests', 'Guest network users with restricted file sharing'),
            (4, 'Restricted', 'Restricted users with muted chat and no file transfer'),
        ]
        cursor.executemany("INSERT OR IGNORE INTO groups (id, name, description) VALUES (?, ?, ?)", groups)

        group_policies = [
            # group_id, max_conns, max_transfers, max_file_size, max_rate, allow_chat, allow_send, allow_recv, allow_tcp, allow_tcp_srv, allow_udp, timeout
            (1, 20, 10, 1073741824, 0, 1, 1, 1, 1, 1, 1, 86400), # Administrators: 1GB file, 20 conns
            (2, 5, 2, 52428800, 0, 1, 1, 1, 1, 0, 1, 3600),     # Members: 50MB file, 5 conns
            (3, 2, 1, 10485760, 0, 1, 0, 1, 1, 0, 1, 1800),     # Guests: 10MB file, receive only
            (4, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 600),             # Restricted: no chat, no files
        ]
        cursor.executemany("""
            INSERT OR IGNORE INTO group_policies
            (group_id, max_connections, max_concurrent_transfers, max_file_size, max_transfer_rate,
             allow_chat, allow_file_send, allow_file_receive, allow_tcp_client, allow_tcp_server, allow_udp, session_timeout)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, group_policies)

        # 5. Default Accounts (admin / admin123 and user1 / user123)
        cursor.execute("SELECT COUNT(*) as cnt FROM members WHERE username = 'admin'")
        if cursor.fetchone()[0] == 0:
            salt_admin = secrets.token_hex(16)
            hash_admin = hashlib.pbkdf2_hmac('sha256', b'admin123', salt_admin.encode('utf-8'), 100000).hex()
            cursor.execute("""
                INSERT INTO members (id, username, display_name, password_hash, salt, role_id, group_id, status)
                VALUES (1, 'admin', 'Administrator', ?, ?, 1, 1, 'OFFLINE')
            """, (hash_admin, salt_admin))
            # Seed admin policy
            cursor.execute("""
                INSERT OR IGNORE INTO member_resource_policies
                (member_id, max_connections, max_concurrent_transfers, max_file_size, max_transfer_rate,
                 allow_chat, allow_file_send, allow_file_receive, allow_tcp_client, allow_tcp_server, allow_udp, session_timeout, updated_by)
                VALUES (1, 20, 10, 1073741824, 0, 1, 1, 1, 1, 1, 1, 86400, 'SYSTEM')
            """)

        cursor.execute("SELECT COUNT(*) as cnt FROM members WHERE username = 'user1'")
        if cursor.fetchone()[0] == 0:
            salt_user = secrets.token_hex(16)
            hash_user = hashlib.pbkdf2_hmac('sha256', b'user123', salt_user.encode('utf-8'), 100000).hex()
            cursor.execute("""
                INSERT INTO members (id, username, display_name, password_hash, salt, role_id, group_id, status)
                VALUES (2, 'user1', 'LAN User 1', ?, ?, 2, 2, 'OFFLINE')
            """, (hash_user, salt_user))
            # Seed user policy
            cursor.execute("""
                INSERT OR IGNORE INTO member_resource_policies
                (member_id, max_connections, max_concurrent_transfers, max_file_size, max_transfer_rate,
                 allow_chat, allow_file_send, allow_file_receive, allow_tcp_client, allow_tcp_server, allow_udp, session_timeout, updated_by)
                VALUES (2, 5, 2, 52428800, 0, 1, 1, 1, 1, 0, 1, 3600, 'SYSTEM')
            """)


    def execute(self, query: str, params: tuple = ()) -> sqlite3.Cursor:
        """Execute a query with parameters.

        Args:
            query: SQL query string.
            params: Query parameters.

        Returns:
            sqlite3.Cursor with results.
        """
        conn = self.get_connection()
        try:
            cursor = conn.execute(query, params)
            conn.commit()
            return cursor
        except sqlite3.Error as e:
            logger.error("Database error: %s | Query: %s", e, query)
            raise

    def execute_many(self, query: str, params_list: list) -> None:
        """Execute a query with multiple parameter sets.

        Args:
            query: SQL query string.
            params_list: List of parameter tuples.
        """
        conn = self.get_connection()
        try:
            conn.executemany(query, params_list)
            conn.commit()
        except sqlite3.Error as e:
            logger.error("Database error (executemany): %s", e)
            raise

    def fetch_one(self, query: str, params: tuple = ()) -> Optional[sqlite3.Row]:
        """Fetch a single row.

        Args:
            query: SQL query string.
            params: Query parameters.

        Returns:
            sqlite3.Row or None.
        """
        conn = self.get_connection()
        try:
            cursor = conn.execute(query, params)
            return cursor.fetchone()
        except sqlite3.Error as e:
            logger.error("Database error (fetch_one): %s", e)
            raise

    def fetch_all(self, query: str, params: tuple = ()) -> list:
        """Fetch all rows.

        Args:
            query: SQL query string.
            params: Query parameters.

        Returns:
            List of sqlite3.Row objects.
        """
        conn = self.get_connection()
        try:
            cursor = conn.execute(query, params)
            return cursor.fetchall()
        except sqlite3.Error as e:
            logger.error("Database error (fetch_all): %s", e)
            raise

    def close(self) -> None:
        """Close the thread-local database connection."""
        if hasattr(self._local, 'connection') and self._local.connection:
            self._local.connection.close()
            self._local.connection = None

    def backup(self, backup_path: str) -> bool:
        """Create a database backup.

        Args:
            backup_path: Path for the backup file.

        Returns:
            True if backup was successful.
        """
        try:
            import shutil
            conn = self.get_connection()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.commit()
            shutil.copy2(self.db_path, backup_path)
            logger.info("Database backed up to %s", backup_path)
            return True
        except Exception as e:
            logger.error("Database backup failed: %s", e)
            return False

    def restore(self, backup_path: str) -> bool:
        """Safely restore SQLite database from a validated backup file.

        Creates a pre-restore safety backup before replacing the active DB,
        and runs migrations so restored older schemas stay compatible.
        """
        import os
        import shutil

        src = Path(backup_path)
        if not src.is_file():
            logger.error("Restore failed: backup file not found: %s", backup_path)
            return False

        # Validate SQLite integrity before replacing current database
        check_conn = None
        try:
            check_conn = sqlite3.connect(str(src), timeout=5.0)
            res = check_conn.execute("PRAGMA integrity_check").fetchone()
            if not res or str(res[0]).lower() != "ok":
                logger.error("Restore rejected: backup failed integrity check (%s)", res)
                return False
        except Exception as e:
            logger.error("Restore rejected: invalid SQLite backup (%s): %s", backup_path, e)
            return False
        finally:
            if check_conn is not None:
                try:
                    check_conn.close()
                except Exception:
                    pass

        try:
            db_file = Path(self.db_path)
            self.close()

            if db_file.exists():
                pre_restore = Path(f"{self.db_path}.pre_restore.bak")
                shutil.copy2(str(db_file), str(pre_restore))

            for suffix in ("-wal", "-shm"):
                sidecar = Path(f"{self.db_path}{suffix}")
                if sidecar.exists():
                    try:
                        os.remove(sidecar)
                    except OSError:
                        pass

            shutil.copy2(str(src), str(db_file))
            self._init_database()
            logger.info("Database restored successfully from %s", backup_path)
            return True
        except Exception as e:
            logger.error("Database restore failed: %s", e)
            return False
