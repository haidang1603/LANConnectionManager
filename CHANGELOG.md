# Changelog

## [Phase 07 — Per-Device Resource Allocation & Chat Speech Moderation] - 2026-12-16

### Added
- **Per-Device Resource Allocation & Permissions** (`database/database.py`, `database/repository.py`, `services/device_resource_service.py`, `ui/dialogs/device_details_dialog.py`, `ui/devices_page.py`, `network/socket_manager.py`): Added `device_resource_quotas` persistence, `DeviceResourceService` (MB quota, max file size MB, bandwidth KB/s, max connections, and granular Chat/File Send/File Receive/TCP/UDP permissions with `admin.resource.manage` RBAC), Tab 6 `"Resource Allocation"` in `DeviceDetailsDialog` plus `"Allocate Resources"` action on `DevicesPage`, and live enforcement in `FileTransferServer` and `LANChatServer`.
- **Chat Inappropriate Speech Filter & Moderation** (`services/chat_moderation_service.py`, `network/socket_manager.py`, `ui/connections_page.py`, `ui/main_window.py`, `app/i18n.py`): Added forbidden-word detection (`check_message_content`, `set_forbidden_words`) and auto-moderation (`WARN` / `MUTE` / `BLOCK`), RBAC-protected `moderate_inappropriate_speech` (`MUTE`, `BLOCK`, `DELETE`) protecting the primary `admin`, and live **Mute**, **Block**, **Delete User**, and **Speech Filter** controls in `ConnectionsPage`.
- **Tests**: Added `tests/test_phase7_device_quota_and_moderation.py` covering device quota RBAC/runtime enforcement, `FileTransferServer` MB quota limits, `ChatModerationService` speech filtering/moderation, `LANChatServer` auto-blocking, and Phase 07 UI controls.

## [Phase 05 & 06 — Modern UI/UX, Bilingual EN/VI, & 12-Module Completeness] - 2026-12-16

### Added
- **Modern UI/UX Redesign** (`ui/themes/tokens.py`, `ui/themes/icons.py`, `ui/themes/theme_manager.py`, `ui/components.py`, `ui/header.py`): Light/Dark theme tokens with hot-reload QSS compilation, inline SVG vector icon engine, collapsible `AppSidebar`, 17 theme-aware reusable components, and `QPainter` sparkline charts.
- **Bilingual English / Vietnamese UI** (`app/i18n.py`): Live `EN` / `VI` language switching in `AppHeader` and `SettingsPage` across all application pages and controls.
- **Session Sign-In / Sign-Out & User CRUD** (`main.py`, `ui/dialogs/admin_dialogs.py`, `services/member_service.py`, `ui/admin_page.py`): Startup `LoginDialog` (`LCM_SKIP_LOGIN=1` env override for headless tooling), `AppHeader` Sign Out/Switch Account flow, role-gated admin nav, plus `edit_member`, `set_member_disabled`, and `delete_member`.
- **Application-Level Device Blocking** (`services/block_service.py`, `database/repository.py`, `ui/devices_page.py`, `network/socket_manager.py`): Persistent `device_blocks` table + socket enforcement blocking Chat/File Transfer from blocked device IPs.
- **File Transfer Queue, Pause/Resume & SHA-256 Integrity** (`network/socket_manager.py`, `ui/connections_page.py`): Multi-file queue selection, Pause/Resume/Cancel controls, streaming SHA-256 verification, and `TransferRepository` history table.
- **LAN Chat Presence, History & Active Connection Duration** (`network/socket_manager.py`, `ui/connections_page.py`): Live `users_updated` online peer list, configurable SQLite chat history persistence, background message toast alerts, and connection `Duration` column.
- **Traffic History, Dashboard Services, Logs Filters & Full Settings** (`ui/monitor_page.py`, `ui/dashboard.py`, `ui/logs_page.py`, `ui/settings_page.py`, `database/database.py`): `traffic_history` persistence, Dashboard active transfers/service badges/recent devices table, Logs date/module filtering, and 4-tab Settings with validated `DatabaseManager.restore()` and System Health Check.
- **Tests**: Added `tests/test_phase5_ui.py` and `tests/test_phase6_completeness.py`.

## [Phase 04 — Advanced Resource Management & Access Control] - 2026-11-15

### Added
- **Connection Limit Management** (`services/connection_limit_service.py`): Thread-safe global & per-user connection reservation (`acquire_session`, `release_session`, `terminate_session`, `cleanup_stale_sessions`) backed by `connection_sessions`.
- **File Transfer Controls** (`services/transfer_rate_limit_service.py`, `services/transfer_quota_service.py`, `network/socket_manager.py`): Token-bucket rate limiting (decimal `B/s`, `KB/s`, `MB/s`), persistent daily/weekly/monthly upload/download quotas (`user_resource_usage`, `transfer_usage_logs`), actual received byte verification, and path traversal protection.
- **Granular Service RBAC & Unified Policies** (`services/permission_service.py`, `services/resource_policy_service.py`): Added `Network Manager` role, Phase 04 `network.*` / `file.*` / `admin.resource.manage` permissions, explicit `ALLOW`/`DENY` overrides (`user_permissions`), unified `resource_policies` (`USER > ROLE > GLOBAL`), and enforcement in `TCPClient`, `UDPManager`, and `FileTransferServer`.
- **Resource Monitoring & Admin Dashboard** (`services/resource_usage_service.py`, `services/resource_alert_service.py`, `ui/resource_admin_panel.py`, `ui/admin_page.py`): Added resource overview KPIs, historical transfer reports (`today`, `7d`, `30d`), connection/transfer/policy/user panels, and deduplicated threshold alerts (`resource_events`).
- **Database Migration, Tests & Documentation**: Added safe `.pre_phase4.bak` migration (`database/database.py`), `tests/test_phase4.py`, and `docs/PHASE4_RESOURCE_ADMIN_GUIDE.md`.

## [Phase 03 — Advanced Device Discovery & Network Monitoring] - 2026-11-15

### Added
- **Multi-Method Discovery Engine** (`network/ping.py`, `network/scanner.py`, `services/device_discovery_service.py`): Added ICMP/ICMPv6 retry & packet-loss measurement, configurable TCP port probing (`22, 53, 80, 443, 445, 3389`), `DiscoveryObservation` normalization/merging, and conservative device identity matching.
- **Device Identification & Classification** (`services/device_identification_service.py`): Added offline MAC OUI lookup, `oui_vendors` SQLite overrides, randomized/locally-administered MAC detection, and evidence-based device type classification.
- **Device History & Change Detection** (`services/device_history_service.py`, `services/network_change_service.py`, `services/network_event_service.py`): Added `device_observations`, `device_history`, and `network_events` tables, stale-threshold evaluation (`STALE` before `OFFLINE`), event deduplication, and safe `.pre_phase3.bak` database migration.
- **Topology Visualization, Alert Center & Device Details UI** (`ui/topology_page.py`, `ui/alerts_page.py`, `ui/dialogs/device_details_dialog.py`, `ui/devices_page.py`, `ui/dashboard.py`, `ui/main_window.py`): Added interactive `QGraphicsView` topology graph, Alert Center page, 5-tab Device Details dialog, and Phase 03 dashboard KPIs.
- **Tests & Documentation**: Added `tests/test_phase3.py` and `docs/PHASE3_MONITORING_GUIDE.md`.

## [Phase 02 — Dual-Stack Networking] - 2026-11-15

### Added
- **IPv6 Core Support** (`network/network_utils.py`, `utils/validators.py`): Added `parse_ip_address`, `get_ip_version`, `normalize_ip_address`, `is_ipv4`, `is_ipv6`, `is_link_local`, `format_ip_port`, `build_sockaddr`, `resolve_dns_records`, `resolve_socket_addresses`, `connect_dual_stack`, `create_server_socket`, and `get_neighbor_cache` (ARP + IPv6 NDP).
- **Dual-Stack Device Scanner** (`network/scanner.py`, `ui/devices_page.py`): Added IPv6 NDP Neighbor Cache discovery, ICMPv6 verification, TCP probe fallback, single-target/hostname A+AAAA scanning, IP Version column/filter, and Discovery Method column.
- **Dual-Stack Connection Manager** (`network/socket_manager.py`, `network/connection.py`, `ui/connections_page.py`): Upgraded `TCPServer`, `TCPClient`, `UDPManager`, `FileTransferServer`, `FileTransferClient`, `LANChatServer`, and `LANChatClient` with `Auto (Dual-Stack)`, `IPv4`, and `IPv6` support.
- **Dual-Stack Network Utilities** (`ui/utilities_page.py`, `network/ping.py`): Added `ping_detailed()`, `tcp_probe()`, and the new **Utilities** page (Ping IPv4/IPv6, DNS A/AAAA Lookup, TCP Port Check, Local Interfaces & Dual-Stack Diagnostics).
- **Database Migration** (`database/database.py`, `database/models.py`, `database/repository.py`, `services/device_service.py`): Added `device_addresses` table and non-destructive migrations for `devices` and `connections`.
- **Tests & Documentation**: Added `tests/test_dual_stack.py` and `docs/DUAL_STACK_GUIDE.md`.
