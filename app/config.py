"""App configuration module."""
import os
import sys
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


# Base directories: persist data/ and logs/ next to the .exe when frozen with PyInstaller
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    RESOURCE_DIR = BASE_DIR

DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"

# Ensure directories exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class AppConfig:
    """Application configuration with defaults."""

    # Application
    app_name: str = "LAN Connection Manager"
    app_version: str = "1.0.0"

    # Database
    db_path: str = str(DATA_DIR / "lan_manager.db")

    # Network defaults
    default_scan_timeout: float = 1.0
    default_tcp_port: int = 5000
    default_udp_port: int = 5001
    default_chat_port: int = 5002
    default_file_transfer_port: int = 5003
    scan_thread_count: int = 50
    scan_interval: int = 300  # seconds

    # Phase 03: Advanced Discovery & Monitoring defaults
    discovery_interval: int = 300  # seconds
    probe_timeout: float = 1.0
    max_concurrent_probes: int = 50
    device_stale_threshold: int = 3  # consecutive missed scans before STALE/UNREACHABLE
    event_dedup_window: int = 300  # seconds
    default_tcp_probe_ports: tuple = (22, 53, 80, 443, 445, 3389)

    # Phase 04: Resource Management & Access Control defaults
    max_global_connections: int = 100
    max_global_tcp_connections: int = 60
    max_global_udp_sessions: int = 30
    max_global_file_transfers: int = 10
    max_global_chat_sessions: int = 30
    default_user_max_connections: int = 5
    default_user_max_tcp_connections: int = 4
    default_user_max_transfers: int = 2
    default_user_max_service_sessions: int = 5
    default_max_upload_size: int = 50 * 1024 * 1024  # 50 MiB
    default_max_download_size: int = 100 * 1024 * 1024  # 100 MiB
    default_global_transfer_rate_bps: int = 0  # 0 = unlimited (decimal B/s)
    default_user_transfer_rate_bps: int = 0  # 0 = unlimited (decimal B/s)
    default_daily_quota_bytes: int = 500 * 1000 * 1000  # 500 MB decimal
    default_weekly_quota_bytes: int = 2 * 1000 * 1000 * 1000  # 2 GB decimal
    default_monthly_quota_bytes: int = 10 * 1000 * 1000 * 1000  # 10 GB decimal
    default_session_timeout_seconds: int = 3600
    resource_alert_connection_pct: float = 80.0
    resource_alert_quota_pct: float = 85.0
    resource_alert_dedup_window: int = 300  # seconds

    # Socket
    socket_buffer_size: int = 4096
    file_chunk_size: int = 8192
    socket_timeout: float = 5.0
    max_clients: int = 20

    # Traffic monitor
    monitor_interval: float = 1.0  # seconds

    # Logging
    log_level: str = "INFO"
    log_file: str = str(LOGS_DIR / "app.log")
    max_log_size: int = 5 * 1024 * 1024  # 5MB
    log_backup_count: int = 3

    # UI
    window_width: int = 1280
    window_height: int = 800
    theme: str = "dark"  # "dark" or "light"

    # LAN Chat
    chat_username: str = ""
    chat_discovery_port: int = 5010

    def to_dict(self) -> dict:
        """Convert config to dictionary."""
        return {
            k: v for k, v in self.__dict__.items()
            if not k.startswith('_')
        }

    @classmethod
    def from_dict(cls, data: dict) -> 'AppConfig':
        """Create config from dictionary."""
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)


# Global config instance
config = AppConfig()
