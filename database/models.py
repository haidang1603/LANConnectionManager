"""Data models using dataclasses for type-safe code."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List


@dataclass
class Device:
    """Represents a network device."""
    id: Optional[int] = None
    ip_address: str = ""
    ip_version: int = 4
    scope_id: str = ""
    interface_name: str = ""
    display_name: str = ""
    hostname: str = ""
    mac_address: str = ""
    vendor: str = ""
    device_type: str = "Unknown Device"
    status: str = "UNKNOWN"
    discovery_method: str = ""
    last_discovery_method: str = ""
    response_time: Optional[float] = None
    last_seen: Optional[str] = None
    last_successful_response: Optional[str] = None
    first_discovered: Optional[str] = None
    missed_scans: int = 0
    notes: str = ""

    @property
    def is_online(self) -> bool:
        return self.status in ("ONLINE", "REACHABLE", "OBSERVED")


@dataclass
class DiscoveryObservation:
    """Normalized observation produced by one or more discovery methods."""
    ip_address: str = ""
    ip_version: int = 4
    scope_id: str = ""
    mac_address: str = ""
    hostname: str = ""
    interface_name: str = ""
    discovery_method: str = ""
    observation_status: str = "UNKNOWN"  # OBSERVED, REACHABLE, UNREACHABLE, STALE, UNKNOWN
    latency_ms: Optional[float] = None
    open_ports: List[int] = field(default_factory=list)
    timestamp: Optional[str] = None


@dataclass
class DeviceObservation:
    """Persisted device observation record."""
    id: Optional[int] = None
    device_id: int = 0
    ip_address: str = ""
    ip_version: int = 4
    discovery_method: str = ""
    observation_status: str = "UNKNOWN"
    latency_ms: Optional[float] = None
    open_ports: str = ""
    observed_at: Optional[str] = None


@dataclass
class DeviceHistoryEntry:
    """Historical lifecycle/change record for a device."""
    id: Optional[int] = None
    device_id: int = 0
    event_type: str = ""
    old_value: str = ""
    new_value: str = ""
    description: str = ""
    created_at: Optional[str] = None


@dataclass
class NetworkEvent:
    """Network change detection alert/event."""
    id: Optional[int] = None
    device_id: Optional[int] = None
    device_label: str = ""
    event_type: str = ""
    severity: str = "INFO"  # INFO, WARNING, CRITICAL
    title: str = ""
    description: str = ""
    is_read: bool = False
    dedup_key: str = ""
    created_at: Optional[str] = None


@dataclass
class DeviceAddress:
    """Represents an IPv4 or IPv6 address associated with a device."""
    id: Optional[int] = None
    device_id: int = 0
    ip_address: str = ""
    ip_version: int = 4
    scope_id: str = ""
    interface_name: str = ""
    address_type: str = "private"
    is_primary: bool = True
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None


@dataclass
class Connection:
    """Represents a network connection record."""
    id: Optional[int] = None
    local_address: str = ""
    local_port: int = 0
    remote_address: str = ""
    remote_port: int = 0
    protocol: str = "TCP"
    ip_version: int = 4
    state: str = "UNKNOWN"
    pid: Optional[int] = None
    process_name: str = ""
    timestamp: Optional[str] = None


@dataclass
class NetworkLog:
    """Represents a log entry."""
    id: Optional[int] = None
    timestamp: Optional[str] = None
    level: str = "INFO"
    module: str = ""
    message: str = ""


@dataclass
class Transfer:
    """Represents a file transfer record."""
    id: Optional[int] = None
    filename: str = ""
    file_size: int = 0
    direction: str = "SEND"  # SEND or RECEIVE
    remote_address: str = ""
    remote_port: int = 0
    status: str = "PENDING"
    bytes_transferred: int = 0
    speed: float = 0.0
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    error_message: str = ""


@dataclass
class Setting:
    """Represents an application setting."""
    key: str = ""
    value: str = ""
    category: str = "general"


@dataclass
class ChatMessage:
    """Represents a chat message."""
    id: Optional[int] = None
    username: str = ""
    message: str = ""
    ip_address: str = ""
    timestamp: Optional[str] = None
    is_sent: bool = False


@dataclass
class DeviceInfo:
    """Extended device info for display."""
    ip_address: str = ""
    hostname: str = ""
    mac_address: str = ""
    status: str = "UNKNOWN"
    response_time: Optional[float] = None
    vendor: str = ""
    os_guess: str = ""


@dataclass
class TrafficStats:
    """Traffic statistics snapshot."""
    bytes_sent: int = 0
    bytes_recv: int = 0
    packets_sent: int = 0
    packets_recv: int = 0
    download_speed: float = 0.0
    upload_speed: float = 0.0
    timestamp: float = 0.0


@dataclass
class Role:
    """Represents a user role in RBAC."""
    id: Optional[int] = None
    name: str = ""
    description: str = ""


@dataclass
class Permission:
    """Represents a specific action permission."""
    id: Optional[int] = None
    permission_key: str = ""
    description: str = ""


@dataclass
class Group:
    """Represents a member policy group."""
    id: Optional[int] = None
    name: str = ""
    description: str = ""


@dataclass
class GroupPolicy:
    """Default resource and permission policy for a group."""
    id: Optional[int] = None
    group_id: int = 0
    max_connections: int = 5
    max_concurrent_transfers: int = 2
    max_file_size: int = 52428800  # 50 MB
    max_transfer_rate: int = 0     # 0 = unlimited (bytes/sec)
    allow_chat: bool = True
    allow_file_send: bool = True
    allow_file_receive: bool = True
    allow_tcp_client: bool = True
    allow_tcp_server: bool = False
    allow_udp: bool = True
    session_timeout: int = 3600    # seconds


@dataclass
class Member:
    """Represents an application member."""
    id: Optional[int] = None
    username: str = ""
    display_name: str = ""
    password_hash: str = ""
    salt: str = ""
    role_id: int = 2  # 1: Administrator, 2: Member
    group_id: int = 2  # 1: Administrators, 2: Members
    status: str = "OFFLINE"  # ONLINE, OFFLINE, BLOCKED
    last_ip: str = ""
    last_hostname: str = ""
    created_at: Optional[str] = None
    last_seen: Optional[str] = None
    role_name: str = "Member"
    group_name: str = "Members"
    is_blocked: bool = False
    is_chat_banned: bool = False


@dataclass
class MemberResourcePolicy:
    """Resource and service policy for an individual member."""
    id: Optional[int] = None
    member_id: int = 0
    max_connections: int = 5
    max_concurrent_transfers: int = 2
    max_file_size: int = 52428800  # 50 MB
    max_transfer_rate: int = 0     # 0 = unlimited (bytes/sec)
    allow_chat: bool = True
    allow_file_send: bool = True
    allow_file_receive: bool = True
    allow_tcp_client: bool = True
    allow_tcp_server: bool = False
    allow_udp: bool = True
    session_timeout: int = 3600
    updated_at: Optional[str] = None
    updated_by: str = "SYSTEM"


@dataclass
class MemberBlock:
    """Block entry for a member (Temporary or Permanent)."""
    id: Optional[int] = None
    member_id: int = 0
    block_type: str = "PERMANENT"  # PERMANENT or TEMPORARY
    reason: str = ""
    created_by: str = "Administrator"
    created_at: Optional[str] = None
    expires_at: Optional[str] = None
    active: bool = True


@dataclass
class AuditLog:
    """Audit log entry for administrator and security events."""
    id: Optional[int] = None
    actor_name: str = "SYSTEM"
    target_name: str = ""
    action: str = ""
    old_value: str = ""
    new_value: str = ""
    reason: str = ""
    result: str = "SUCCESS"
    created_at: Optional[str] = None


@dataclass
class Session:
    """Active user authentication session."""
    token: str = ""
    member_id: int = 0
    username: str = ""
    created_at: Optional[str] = None
    expires_at: Optional[str] = None


# ─── Phase 04: Advanced Resource Management & Access Control Models ──────────

@dataclass
class ConnectionSession:
    """Managed application connection session for limit tracking and lifecycle."""
    id: Optional[int] = None
    session_key: str = ""
    user_id: Optional[int] = None
    username: str = ""
    device_id: Optional[int] = None
    connection_type: str = "TCP_CLIENT"  # TCP_CLIENT, TCP_SERVER, UDP, FILE_TRANSFER, LAN_CHAT
    protocol: str = "TCP"  # TCP, UDP
    ip_version: int = 4
    local_address: str = ""
    remote_address: str = ""
    local_port: int = 0
    remote_port: int = 0
    started_at: Optional[str] = None
    last_activity: Optional[str] = None
    ended_at: Optional[str] = None
    status: str = "ACTIVE"  # ACTIVE, CLOSED, TIMED_OUT, REJECTED, TERMINATED
    rejection_reason: str = ""


@dataclass
class ResourcePolicy:
    """Unified Phase 04 resource policy (CONNECTION, FILE_TRANSFER, BANDWIDTH, QUOTA, SERVICE_ACCESS, SESSION_TIMEOUT)."""
    id: Optional[int] = None
    policy_name: str = ""
    policy_type: str = "CONNECTION"
    scope_type: str = "GLOBAL"  # GLOBAL, ROLE, USER, DEVICE
    scope_id: Optional[int] = None
    configuration_json: str = "{}"
    is_enabled: bool = True
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class UserPermissionOverride:
    """Explicit ALLOW / DENY permission override for a role or user."""
    id: Optional[int] = None
    role_id: Optional[int] = None
    user_id: Optional[int] = None
    permission_key: str = ""
    effect: str = "ALLOW"  # ALLOW or DENY
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class TransferUsageLog:
    """Actual recorded file transfer byte accounting log."""
    id: Optional[int] = None
    user_id: Optional[int] = None
    transfer_id: Optional[int] = None
    filename: str = ""
    direction: str = "UPLOAD"  # UPLOAD or DOWNLOAD
    declared_bytes: int = 0
    transferred_bytes: int = 0
    peak_speed_bps: float = 0.0
    avg_speed_bps: float = 0.0
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    status: str = "PENDING"
    rejection_reason: str = ""


@dataclass
class UserResourceUsage:
    """Aggregated upload/download byte usage per user and quota period (UTC)."""
    id: Optional[int] = None
    user_id: int = 0
    period_type: str = "DAILY"  # DAILY, WEEKLY, MONTHLY
    period_start: str = ""  # UTC ISO date/period key
    uploaded_bytes: int = 0
    downloaded_bytes: int = 0
    updated_at: Optional[str] = None


@dataclass
class ResourceEvent:
    """Resource threshold / policy violation event."""
    id: Optional[int] = None
    user_id: Optional[int] = None
    event_type: str = ""
    resource_type: str = ""
    resource_value: float = 0.0
    threshold_value: float = 0.0
    severity: str = "WARNING"
    message: str = ""
    dedup_key: str = ""
    created_at: Optional[str] = None

