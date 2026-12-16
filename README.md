# 🌐 LAN Connection Manager

A comprehensive desktop application for managing and monitoring Local Area Network (LAN) connections, built with **Python** and **PySide6**.

![Python](https://img.shields.io/badge/Python-3.11+-blue)
![PySide6](https://img.shields.io/badge/PySide6-6.5+-green)
![License](https://img.shields.io/badge/License-MIT-yellow)

---

## 📋 Features

### 🏠 Dashboard
- Network overview (interface, Dual-Stack status, IPv4, IPv6, subnet, gateway, CIDR)
- Real-time statistics (IPv4/IPv6 devices, connections, traffic speed)
- Auto-refresh every 5 seconds

### 💻 Device Scanner & Identification (Phase 03)
- Multi-method Dual-Stack discovery combining ICMP/ICMPv6 (with retries & packet loss), IPv4 ARP cache, IPv6 NDP Neighbor Cache, and configurable TCP port probing (`22, 53, 80, 443, 445, 3389`)
- Offline MAC OUI vendor lookup (with admin-updatable `oui_vendors` table and randomized/LAA MAC detection)
- Evidence-based device classification (`Computer`, `Server`, `Router`, `Switch`, `Printer`, `Mobile Device`, `IoT Device`, `Unknown Device`)
- Device Details modal (`ui/dialogs/device_details_dialog.py`) with Overview, Network Addresses, Discovery Information, History, Events, and **Resource Allocation** tabs (plus `Allocate Resources` action on the Devices page to set per-device **MB quota**, max file size, bandwidth cap, and Chat/File/TCP/UDP permissions)
- Stale-threshold tracking (`STALE` before `OFFLINE` on missed probes) and deduplicated device history

### 🕸 Network Topology & 🔔 Alert Center (Phase 03)
- Interactive PySide6 `QGraphicsView` Network Topology (`ui/topology_page.py`) with zoom, pan, fit-to-view, IPv4/IPv6 & Device Type filters, and grounded relationship mapping (`Local Interface`, `Default Gateway`, `Same Subnet`, `Observed Neighbor`, `Known Connection`, `Unknown Relationship`)
- Alert Center (`ui/alerts_page.py`) with severity (`INFO`, `WARNING`, `CRITICAL`), event type, unread filters, search, and deduplicated network change events

### 🔐 Advanced Resource Management & Access Control (Phase 04)
- Thread-safe global & per-user connection limits (`ConnectionLimitService`, `connection_sessions`) with atomic reservation and stale session cleanup
- File transfer size limits, Token-Bucket bandwidth rate limiting (decimal `B/s`, `KB/s`, `MB/s`), persistent daily/weekly/monthly quotas (`TransferQuotaService`), and path traversal protection
- Granular service RBAC (`PermissionService`: `network.tcp.use`, `network.udp.use`, `file.upload`, `file.download`, `admin.resource.manage`, etc.) with explicit `ALLOW`/`DENY` overrides and deny-by-default
- Unified resource policy engine (`ResourcePolicyService`), real-time usage aggregation & historical reports (`ResourceUsageService`), threshold alerts (`ResourceAlertService`), and the **Resource & Access Control** tab in LAN Admin (`ui/resource_admin_panel.py`)

### 🧰 Dual-Stack Network Utilities
- ICMP/ICMPv6 Ping with latency (min/avg/max) and packet loss
- DNS A & AAAA record lookup
- TCP Port Checker (IPv4 & IPv6: OPEN / CLOSED / FILTERED)
- Local network interface inventory (IPv4, IPv6, link-local, gateways) & Dual-Stack Diagnostics

### 🔗 Connection Manager
- View all active TCP/UDP connections (via `psutil`)
- Process name and PID resolution
- Filter by protocol (TCP/UDP)
- Search and sort

### 🖥️ TCP Server/Client
- Multi-client TCP server (ThreadPoolExecutor)
- TCP client with connect/disconnect/send/receive
- Real-time message log
- Server broadcast to all clients

### 📡 UDP Communication
- UDP listener on configurable port
- Send UDP messages to any IP:port
- Message log with timestamps

### 💬 LAN Chat
- TCP-based Dual-Stack messenger for LAN with live Online Users list (`users_updated`)
- Host or join chat rooms with role-based moderation (mute/block/delete user for inappropriate speech), configurable **Speech Filter** forbidden-word rules (`WARN` / `MUTE` / `BLOCK`), rate limits, and blocked device IP rejection
- Optional SQLite chat history persistence (`ChatRepository`) and in-app toast alerts for background messages

### 📁 File Transfer
- Send/receive files over TCP (IPv4 & IPv6) with multi-file queue (`Browse Files` / `Send / Enqueue`)
- Chunked transfer (8KB chunks) with Pause / Resume / Cancel controls, Token-Bucket speed limits, and persistent quotas
- Streaming **SHA-256 integrity verification** on receive, path-traversal protection, and Transfer Queue/History table

### 📊 Network Monitor
- Real-time download/upload speed charts (`QPainter`, Light/Dark theme-synced)
- Per-interface monitoring, packets/bytes counters, and periodic `TrafficHistoryRepository` SQLite snapshots
- Pause/Resume/Clear history controls

### 📋 Logs
- Application event logging (`INFO`/`WARNING`/`ERROR`/`DEBUG`)
- Filter by severity level, **module/user**, **date range**, and keyword search
- Export to text/CSV and clear logs

### ⚙️ Settings & System
- 4 organized tabs: **General & Appearance**, **Network & Scanner**, **File Transfer & Limits**, **Security & System**
- Dark/Light theme switcher, English/Vietnamese (`EN / VI`) language selector, notification toggles, SQLite Backup Snapshot, validated **Database Restore**, Version info, and **System Health Check**

### 🛡️ LAN Administrator & Access Control (NEW)
- **Authentication & Sessions**: Startup `LoginDialog` and Header **Sign Out / Switch Account** flow backed by PBKDF2-HMAC-SHA256 (`MemberService`), role-based navigation visibility, plus Account **Edit**, **Disable/Enable**, and **Delete**.
- **LAN Admin Dashboard**: Real-time KPI metrics, active member counts, active blocks, TCP sockets, LAN throughput, and audit feed.
- **Member Identity, RBAC & Blocking**: Hierarchical policies, chat moderation, member temporary/permanent blocking, plus application-level **Device IP Blocking** (`Block / Unblock` on the Devices page enforced by Chat & File Transfer servers).

### 🎨 Modern UI/UX Redesign & Bilingual Support (Phase 05)
- **Design System & Theme Manager**: Centralized tokens (`ui/themes/tokens.py`), inline vector SVG icon engine (`ui/themes/icons.py`), and `ThemeManager` (`ui/themes/theme_manager.py`) supporting instant **Light / Dark** theme hot-reload with `QSettings` persistence.
- **Reusable Component Library**: `ui/components.py` provides `AppSidebar` (smooth `QPropertyAnimation` collapse/expand), `StatCard`, `StatusBadge`, `SearchBar`, `FilterBar`, `ModernButton`, `ModernLineEdit`, `ModernComboBox`, `ModernTable`, `ProgressCard`, `EmptyState`, `LoadingState`, `ErrorState`, `ConfirmationDialog`, and `NotificationToast`.
- **Global Header**: Category breadcrumbs, live LAN telemetry pill, quick scan & refresh actions, unread alerts shortcut, Light/Dark theme toggle, **`EN / VI` language switcher**, and active user role pill.
- **Bilingual UI (English / Tiếng Việt)**: Live language switching via `app/i18n.py` (`LanguageManager`) from both the Header (`EN` / `VI`) and Settings page without restarting.

---

## 🛠️ Tech Stack

| Technology | Purpose |
|-----------|---------|
| Python 3.11+ | Core language |
| PySide6 | Desktop GUI framework |
| socket | TCP/UDP networking |
| threading / ThreadPoolExecutor | Concurrent operations |
| psutil | System & network monitoring |
| sqlite3 | Local database |
| ipaddress | IP/subnet operations |
| subprocess | System ping |
| logging | Application logging |
| dataclasses | Type-safe data models |

---

## 🏗️ Architecture

**Deployment Model:** Hybrid Desktop Architecture — each workstation runs an independent `LAN Connection Manager` instance with its own local SQLite database (`data/lan_manager.db` in WAL mode) for local monitoring, Dual-Stack discovery, topology, alerts, and logging. Any workstation can act on-demand as a **Host/Server** (`TCPServer :5000`, `UDPManager :5001`, `LANChatServer :5002`, `FileTransferServer :5003`) enforcing member policies, blocks, quotas, and moderation against its local SQLite database, or as a **Client/Peer** connecting directly by `IP:Port`.

**Application Wire Protocols (`network/socket_manager.py`):**
- **LAN Chat (`:5002`):** Newline-Delimited JSON (`NDJSON`, UTF-8 JSON objects terminated by `\n`, message types: `join`, `message`, `policy_notice`, `error`, `kicked`).
- **File Transfer (`:5003`):** 4-byte Big-Endian unsigned int header length (`>I`) + UTF-8 JSON metadata (`filename`, `file_size`, `username`) + 8 KB (`8192 bytes`) binary chunk stream with Token-Bucket rate limiting + `OK` / `REJECTED: <reason>` response.

```
LANConnectionManager/
│
├── main.py                              # Entry point (init local SQLite, logging, MainWindow)
├── requirements.txt                     # Dependencies (PySide6, psutil)
├── README.md
├── CHANGELOG.md
├── .gitignore
│
├── app/                                 # Configuration, constants & i18n
│   ├── config.py                        # Default ports (5000/5001/5002/5003), chunk 8KB, quotas
│   ├── constants.py                     # Status enums, RBAC permissions, NAV_ITEMS, themes
│   └── i18n.py                          # Bilingual English / Vietnamese LanguageManager
│
├── network/                             # Dual-Stack (IPv4 & IPv6) network layer
│   ├── scanner.py                       # LANScanner (QThread + ThreadPoolExecutor, ARP/NDP, ICMP/ICMPv6, TCP Probe)
│   ├── ping.py                          # ICMP/ICMPv6 ping_detailed() & TCP port probing
│   ├── socket_manager.py                # TCPServer/Client, UDPManager, LANChat, FileTransfer
│   ├── connection.py                    # Active TCP/UDP connection monitor (psutil)
│   ├── traffic_monitor.py               # Real-time RX/TX throughput monitor (QThread 1s)
│   └── network_utils.py                 # Dual-Stack socket helpers, DNS A/AAAA, ARP/NDP Neighbor Cache
│
├── database/                            # Local persistence layer (SQLite WAL per workstation)
│   ├── database.py                      # DatabaseManager (Singleton, thread-local connections, migrations)
│   ├── models.py                        # Dataclass models
│   └── repository.py                    # CRUD repositories
│
├── services/                            # Business logic, discovery, RBAC & resource control (20 services)
│   ├── device_service.py                # Device persistence & statistics
│   ├── device_discovery_service.py      # Multi-method discovery observation merging
│   ├── device_identification_service.py # Offline MAC OUI lookup & device classification
│   ├── device_history_service.py        # Device state history & stale evaluation
│   ├── network_change_service.py        # Network change detection
│   ├── network_event_service.py         # Alert Center event storage & deduplication
│   ├── network_topology_service.py      # Grounded LAN topology graph builder
│   ├── connection_service.py            # Active connection & history service
│   ├── connection_limit_service.py      # Thread-safe global & per-user connection limits
│   ├── monitoring_service.py            # Monitoring & log orchestration
│   ├── member_service.py                # Member accounts, PBKDF2-HMAC-SHA256 & sessions
│   ├── permission_service.py            # Granular service RBAC (ALLOW/DENY, deny-by-default)
│   ├── resource_policy_service.py       # Hierarchical resource policy engine (USER > ROLE/GROUP > GLOBAL)
│   ├── transfer_quota_service.py        # Daily/weekly/monthly quotas & path traversal protection
│   ├── transfer_rate_limit_service.py   # Token-bucket bandwidth throttling
│   ├── resource_usage_service.py        # Resource usage aggregation & historical reports
│   ├── resource_alert_service.py        # Resource threshold alerting
│   ├── chat_moderation_service.py       # Chat mute/ban & sliding-window rate limiting (5 msg / 3s)
│   ├── block_service.py                 # Temporary & permanent application-level blocking
│   └── audit_service.py                 # Tamper-resistant administrative audit log
│
├── ui/                                  # PySide6 desktop UI
│   ├── main_window.py, header.py, components.py
│   ├── dashboard.py, devices_page.py, topology_page.py, alerts_page.py
│   ├── connections_page.py, utilities_page.py, monitor_page.py
│   ├── admin_page.py, resource_admin_panel.py, logs_page.py, settings_page.py
│   ├── dialogs/                         # admin_dialogs.py, device_details_dialog.py
│   └── themes/                          # tokens.py, icons.py, theme_manager.py
│
├── utils/                               # Helpers, rotating logger & IPv4/IPv6 validators
│   ├── logger.py, validators.py, helpers.py
│
├── data/                                # Auto-created locally per workstation
│   └── lan_manager.db                   # Local SQLite database
│
├── logs/                                # Auto-created
│   └── app.log                          # Rotating application log
│
└── tests/                               # 9 unittest suites (131 tests)
    ├── test_database.py                 # 22 tests: SQLite schema & CRUD repositories
    ├── test_network.py                  # 32 tests: Validators & network utilities
    ├── test_dual_stack.py               # 14 tests: IPv4/IPv6 TCP, UDP, Chat, File, Ping, NDP, DNS
    ├── test_services.py                 #  8 tests: Services & TCP/UDP integration
    ├── test_lan_admin.py                # 15 tests: RBAC, PBKDF2 auth, moderation, blocking, audit
    ├── test_phase3.py                   # 11 tests: Multi-method discovery, OUI, history, topology
    ├── test_phase4.py                   # 10 tests: Connection limits, quotas, token bucket, path safety
    ├── test_phase5_ui.py                #  9 tests: Design system, ThemeManager, SVG icons, EN/VI i18n
    └── test_ui_redesign.py              # 10 tests: UI components & page navigation
```

---

## 📦 Installation

### Prerequisites
- Python 3.11 or higher
- pip package manager

### Steps

1. **Clone or download the project:**
```bash
cd LANConnectionManager
```

2. **Create virtual environment (recommended):**
```bash
python -m venv venv

# Windows
venv\Scripts\activate

# Linux/Mac
source venv/bin/activate
```

3. **Install dependencies:**
```bash
pip install -r requirements.txt
```

---

## 🚀 Running

```bash
python main.py
```

The application will:
1. Initialize the SQLite database automatically
2. Set up logging (file + console)
3. Load saved settings
4. Display the main window with the Dashboard

---

## 🧪 Running Tests

```bash
# Run all tests
python -m unittest discover tests -v

# Run specific test file
python -m unittest tests.test_network -v
python -m unittest tests.test_database -v
python -m unittest tests.test_services -v
```

---

## 🔥 Firewall Configuration

To enable LAN communication, you may need to allow the application through the firewall.

### Windows - Allow Specific Port

**Do NOT disable the entire firewall.** Instead, open only the ports you need:

```powershell
# Allow TCP port 5000 (for TCP Server)
netsh advfirewall firewall add rule name="LAN Manager TCP" dir=in action=allow protocol=TCP localport=5000

# Allow UDP port 5001
netsh advfirewall firewall add rule name="LAN Manager UDP" dir=in action=allow protocol=UDP localport=5001

# Allow Chat port 5002
netsh advfirewall firewall add rule name="LAN Manager Chat" dir=in action=allow protocol=TCP localport=5002

# Allow File Transfer port 5003
netsh advfirewall firewall add rule name="LAN Manager File" dir=in action=allow protocol=TCP localport=5003
```

To remove the rules later:
```powershell
netsh advfirewall firewall delete rule name="LAN Manager TCP"
netsh advfirewall firewall delete rule name="LAN Manager UDP"
netsh advfirewall firewall delete rule name="LAN Manager Chat"
netsh advfirewall firewall delete rule name="LAN Manager File"
```

### Windows - Allow Python
```powershell
netsh advfirewall firewall add rule name="Python LAN" dir=in action=allow program="C:\Python311\python.exe" enable=yes
```

---

---

## 🔐 Default Credentials & RBAC

When launched for the first time, the database seeds default roles, groups, and standard accounts:

| Username | Password | Role | Group | Description |
|----------|----------|------|-------|-------------|
| `admin` | `admin123` | **Administrator** | Administrators | Full administrative privileges, policy configuration, moderation, audit viewer. |
| `user1` | `user123` | **Member** | Members | Standard LAN user, chat & file transfer permitted within group quotas. |

---

## 🧪 LAN Testing Guide

### Scenario 1: Basic LAN Connectivity Between Two Machines

#### Machine A (Host/Admin) — IP: `192.168.1.10`
1. Start application: `python main.py`
2. Navigate to **Connections → TCP Server** tab
3. Set Port to `5000` and click **Start Server** (`🟢 Running on port 5000`)

#### Machine B (Client/Member) — IP: `192.168.1.11`
1. Start application: `python main.py`
2. Navigate to **Connections → TCP Client** tab
3. Enter Server IP: `192.168.1.10`, Port: `5000`, click **Connect**
4. Send a test message; confirm it arrives in Machine A's server log.

---

### Scenario 2: Chat Moderation & Real-Time Muting

#### Step 1: Establish Chat
1. **Machine A (Admin)**: Go to **Connections → Chat** tab. Enter username `admin`, click **Host Chat** (port 5002).
2. **Machine B (Member)**: Go to **Connections → Chat** tab. Enter username `user1`, IP `192.168.1.10`, click **Join Chat**.
3. Send messages back and forth to confirm communication works normally.

#### Step 2: Administrator Bans Chat
1. **Machine A**: Open **🛡️ LAN Admin → Members** tab.
2. Locate `user1` in the table, click **Chat Action → 🔇 Ban Chat**.
3. **Machine B**: Instantly receives policy notice:
   - Warning banner: *"🔇 Your chat privileges have been revoked by the LAN administrator."*
   - Chat input box and **Send** button are visually disabled.
   - Machine B tries to send via raw socket: the server drops the message and returns `ERROR:MUTED:You are muted by the administrator`.

#### Step 3: Administrator Unbans Chat
1. **Machine A**: Click **🔊 Unban Chat** for `user1`.
2. **Machine B**: Warning banner vanishes, chat input re-enables, and messages can flow again.

---

### Scenario 3: File Transfer Quota Enforcement

#### Step 1: Set File Size Limit
1. **Machine A (Admin)**: Open **🛡️ LAN Admin → Resource Allocation** tab.
2. Select member `user1` and click **Edit Policy**.
3. Check **Override Default Policy**, set **Max File Size** to `1` MB (or uncheck **Allow File Send**), and click **Save Policy**.
4. Go to **Connections → File Transfer** tab and click **Start Receiving** (port 5003).

#### Step 2: Attempt Exceeding Quota
1. **Machine B (Member)**: Go to **Connections → File Transfer** tab.
2. Set **Sender Username**: `user1`.
3. Target IP: `192.168.1.10`, port `5003`.
4. Browse a file larger than 1 MB (e.g., 5 MB video or archive) and click **Send File**.
5. **Machine B** displays error: *"Transfer failed: REJECTED: File size (5.00MB) exceeds allowed limit (1.00MB)"*.
6. Server-side log records quota violation without receiving or storing unauthorized data chunks.

---

### Scenario 4: Member Blocking (Temporary & Permanent)

#### Step 1: Temporary Block
1. **Machine A**: Open **🛡️ LAN Admin → Members** tab, select `user1`, click **🚫 Block**.
2. Select **Temporary Block**, Duration: `5` minutes, Reason: `Testing temporary block`.
3. Confirm block. `user1` status changes to `BLOCKED`.
4. Active chat connection for `user1` is kicked immediately with message *"You have been blocked by administrator"*.
5. If `user1` attempts to rejoin Chat or File Transfer, connection is refused immediately.
6. The block automatically expires after 5 minutes, restoring member access without manual intervention.

#### Step 2: Permanent Block & Server Restart Verification
1. **Machine A**: Select `user1`, click **🚫 Block**, select **Permanent Block**, Reason: `Policy violation test`.
2. Restart Machine A's application: close and rerun `python main.py`.
3. Open **🛡️ LAN Admin → Members**: `user1` remains in `BLOCKED` status (persisted in SQLite database `data/lan_manager.db`).
4. Machine B is still rejected when trying to authenticate or connect.
5. **Machine A**: Click **✅ Unblock** to restore access.

---

### Scenario 5: Audit Log Verification
1. Open **🛡️ LAN Admin → Audit Logs** tab.
2. Review the chronological trail of all administrative actions:
   - `BLOCK_MEMBER` with duration and reason.
   - `UNBLOCK_MEMBER`.
   - `BAN_CHAT` / `UNBAN_CHAT`.
   - `UPDATE_POLICY` with prior and new values.
3. Test search filter (by actor, target username, or action type) and export logs to `.txt` or `.csv`.

---

## 🔒 Security Scope & Architectural Boundaries

> [!IMPORTANT]
> **Application-Level vs OS Firewall Boundary:**
> This system administers connections **strictly within the scope of the LAN Connection Manager application** (application-level access control, authenticated sessions, rate limiting, and server-side socket protocol filtering).
> It does **not** modify operating system firewall rules, alter router routing tables, or claim to intercept external network traffic outside the application's bound listening ports.

---

## 🔧 Troubleshooting

| Problem | Solution |
|---------|----------|
| **Port already in use** | Change to a different port number |
| **Connection refused** | Check firewall, ensure server is running on target machine |
| **Connection timeout** | Verify both machines are on the same LAN subnet |
| **Access denied (connections)** | Run as Administrator for `psutil.net_connections()` |
| **Scan finds no devices** | Check network adapter is connected, try manual IP range |
| **MAC address shows N/A** | Normal for some devices; ARP table may not have entry |
| **UI freezes** | Should not happen (all operations run in background threads) |
| **Database error** | Delete `data/lan_manager.db` and restart (auto-recreated) |

---

## 📝 Notes

- The application works **entirely offline** — no internet connection required
- All data is stored locally in SQLite (`data/lan_manager.db`)
- Logs are stored in `logs/app.log` with automatic rotation (5MB max)
- The application only scans **private/LAN IP ranges** by design
- Running as Administrator may be required for some features (active connections, MAC resolution)

---

## 📄 License

This project is for educational purposes (Networking Programming course).

