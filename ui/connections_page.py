"""Connection Manager page with 3-group navigation: Network Connections, LAN Chat, File Transfer."""
from collections import deque
import html
import logging
import os
import time
from typing import Optional

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.i18n import get_language_manager
from network.network_utils import format_ip_port, get_local_ips
from network.socket_manager import (
    FileTransferClient,
    FileTransferServer,
    LANChatClient,
    LANChatServer,
    TCPClient,
    TCPServer,
    UDPManager,
)
from services.connection_service import ConnectionService
from services.monitoring_service import MonitoringService
from ui.components import (
    ConfirmationDialog,
    EmptyState,
    ModernTable,
    SegmentedNavBar,
    StatusBadge,
)
from ui.themes import IconName, ThemeManager, get_icon, get_theme_manager
from utils.helpers import format_bytes, format_speed, get_timestamp
from utils.validators import validate_ip, validate_ip_or_hostname

logger = logging.getLogger(__name__)


class ConnectionsPage(QWidget):
    """Connection Manager organized into 3 primary groups:

    - Network Connections (Active, TCP Server, TCP Client, UDP)
    - LAN Chat
    - File Transfer
    """

    show_toast = Signal(str, str)

    def __init__(
        self,
        connection_service: ConnectionService,
        monitoring_service: MonitoringService,
        db=None,
        parent=None,
    ):
        super().__init__(parent)
        self._conn_service = connection_service
        self._mon_service = monitoring_service
        self.db = db

        self._theme_mgr = get_theme_manager()
        self._lang_mgr = get_language_manager()

        self._conn_first_seen: dict[tuple, float] = {}
        self._file_queue: deque[str] = deque()
        self._file_queue_jobs: deque[tuple[str, str]] = deque()
        self._current_send_file: str = ""
        self._current_send_target: str = ""
        self._chat_file_origin_paths: set[str] = set()
        self._active_transfers: int = 0
        self._chat_unread_count: int = 0
        self._current_actor_name: str = "admin"
        self._current_actor_id: Optional[int] = None

        # Network components (preserved unchanged)
        self._tcp_server = TCPServer()
        self._tcp_client = TCPClient()
        self._udp_manager = UDPManager()
        self._file_server = FileTransferServer()
        self._file_client = FileTransferClient()
        self._chat_server = LANChatServer()
        self._chat_client = LANChatClient()

        # Attach database services if available
        if self.db:
            try:
                from services.audit_service import AuditService
                from services.block_service import BlockManagementService
                from services.chat_moderation_service import ChatModerationService
                from services.connection_limit_service import ConnectionLimitService
                from services.device_resource_service import DeviceResourceService
                from services.member_service import MemberService
                from services.permission_service import PermissionService
                from services.resource_policy_service import ResourcePolicyService

                self._audit_service = AuditService(self.db)
                self._member_service = MemberService(self.db, self._audit_service)
                self._chat_mod_service = ChatModerationService(self.db, self._audit_service)
                self._block_service = BlockManagementService(self.db, self._audit_service)
                self._policy_service = ResourcePolicyService(self.db, self._audit_service)
                self._permission_service = PermissionService(self.db, self._audit_service)
                self._conn_limit_service = ConnectionLimitService(
                    self.db, policy_service=self._policy_service, audit_service=self._audit_service
                )
                self._device_resource_service = DeviceResourceService(self.db, self._audit_service)

                self._tcp_server.attach_services(
                    self.db,
                    block_service=self._block_service,
                    device_resource_service=self._device_resource_service,
                )
                self._tcp_client.attach_services(
                    self.db,
                    user_id=self._current_actor_id,
                    username=self._current_actor_name,
                    conn_limit_service=self._conn_limit_service,
                    policy_service=self._policy_service,
                    permission_service=self._permission_service,
                    device_resource_service=self._device_resource_service,
                )
                self._udp_manager.attach_services(
                    self.db,
                    user_id=self._current_actor_id,
                    username=self._current_actor_name,
                    conn_limit_service=self._conn_limit_service,
                    policy_service=self._policy_service,
                    permission_service=self._permission_service,
                    device_resource_service=self._device_resource_service,
                )
                self._chat_server.attach_services(
                    self.db,
                    self._member_service,
                    self._chat_mod_service,
                    self._block_service,
                    self._audit_service,
                    device_resource_service=self._device_resource_service,
                )
                self._file_server.attach_services(
                    self.db,
                    self._policy_service,
                    self._block_service,
                    self._audit_service,
                    self._member_service,
                    conn_limit_service=self._conn_limit_service,
                    permission_service=self._permission_service,
                    device_resource_service=self._device_resource_service,
                )
            except Exception as e:
                logger.error("Failed to attach services to socket managers: %s", e)

        self._setup_ui()
        self._connect_signals()
        self._load_persisted_state()
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    # ─── Persistence & Public API ────────────────────────────────

    def _load_persisted_state(self) -> None:
        """Load persisted chat history, chat history toggle, and transfer table."""
        if not self.db:
            return
        try:
            from database.repository import ChatRepository, SettingsRepository

            save_hist = str(
                SettingsRepository(self.db).get("chat_save_history", "true")
            ).lower() in ("1", "true", "yes")
            self._chat_save_history_chk.setChecked(save_hist)
            self._chat_server.set_save_history(save_hist)
            if save_hist:
                msgs = ChatRepository(self.db).get_recent(30)
                t = self._theme_mgr.tokens
                for m in msgs:
                    color = t.success if m.is_sent else t.primary
                    self._chat_display.append(
                        f"<b style='color:{color}'>[{html.escape(str(m.timestamp))}] "
                        f"{html.escape(str(m.username))}:</b> {html.escape(str(m.message))}"
                    )
        except Exception as e:
            logger.debug("Failed to load persisted chat state: %s", e)
        self._refresh_transfer_table()

    def get_service_statuses(self) -> dict[str, bool]:
        """Return live running state for core socket services."""
        return {
            "TCP Server": bool(self._tcp_server.is_running),
            "UDP Listener": bool(self._udp_manager.is_running),
            "LAN Chat": bool(self._chat_server.isRunning() or self._chat_client.is_connected),
            "File Receiver": bool(self._file_server.isRunning()),
        }

    def active_transfer_count(self) -> int:
        """Return count of currently active or queued file transfers."""
        return int(self._active_transfers) + len(self._file_queue) + len(self._file_queue_jobs)

    def switch_group(self, group_key: str) -> None:
        """Switch active level-1 group ('network', 'chat', or 'file')."""
        self._group_nav.set_current(group_key, emit_signal=True)

    # ─── UI Construction ─────────────────────────────────────────

    def _setup_ui(self) -> None:
        """Build 3-group Connection Manager layout."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 20)
        layout.setSpacing(12)

        # Header Row
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self._page_title_lbl = QLabel("Connection Manager")
        self._page_title_lbl.setObjectName("pageTitle")
        title_col.addWidget(self._page_title_lbl)

        self._page_subtitle_lbl = QLabel(
            "Manage TCP/UDP connections, LAN Chat, and SHA-256 File Transfer"
        )
        self._page_subtitle_lbl.setObjectName("pageSubtitle")
        title_col.addWidget(self._page_subtitle_lbl)
        hdr_row.addLayout(title_col, 1)

        # Local LAN IP chip + Quick Host All toggle
        self._local_ip_chip = QFrame()
        self._local_ip_chip.setObjectName("localIpChip")
        self._local_ip_chip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        chip_layout = QHBoxLayout(self._local_ip_chip)
        chip_layout.setContentsMargins(10, 5, 10, 5)
        chip_layout.setSpacing(6)
        self._local_ip_icon = QLabel()
        chip_layout.addWidget(self._local_ip_icon)
        self._local_ip_lbl = QLabel("LAN: N/A")
        self._local_ip_lbl.setObjectName("localIpChipLabel")
        chip_layout.addWidget(self._local_ip_lbl)
        hdr_row.addWidget(self._local_ip_chip)

        self._host_all_btn = QPushButton("Host All")
        self._host_all_btn.setProperty("variant", "primary")
        self._host_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._host_all_btn.setToolTip(
            "Start or stop TCP Server, UDP Listener, LAN Chat Host, and File Receiver together"
        )
        self._host_all_btn.setIconSize(QSize(15, 15))
        self._host_all_btn.clicked.connect(lambda: self._toggle_host_all(confirm=True))
        hdr_row.addWidget(self._host_all_btn)

        layout.addLayout(hdr_row)

        # Level-1 Segmented Navigation Bar (EXACTLY 3 primary groups)
        nav_row = QHBoxLayout()
        self._group_nav = SegmentedNavBar(
            [
                (
                    "network",
                    "Network Connections",
                    IconName.NETWORK,
                    "Active OS sockets, TCP Server, TCP Client, and UDP",
                ),
                (
                    "chat",
                    "LAN Chat",
                    IconName.CHAT,
                    "Real-time LAN messaging, presence, and speech moderation",
                ),
                (
                    "file",
                    "File Transfer",
                    IconName.UPLOAD,
                    "Send and receive files with SHA-256 verification and queue",
                ),
            ],
            parent=self,
        )
        self._group_nav.current_changed.connect(self._on_group_changed)
        nav_row.addWidget(self._group_nav)
        nav_row.addStretch()
        layout.addLayout(nav_row)

        # Persistent Level-1 Stack (switching never tears down sockets or drafts)
        self._group_stack = QStackedWidget()

        # Group 01: Network Connections (contains 4 sub-tabs)
        self._network_group_page = self._create_network_group_page()
        # Group 02: LAN Chat
        self._chat_tab = self._create_chat_tab()
        # Group 03: File Transfer
        self._file_tab = self._create_file_tab()

        self._group_stack.addWidget(self._network_group_page)
        self._group_stack.addWidget(self._chat_tab)
        self._group_stack.addWidget(self._file_tab)
        layout.addWidget(self._group_stack, 1)

        self._refresh_local_ip_chip()
        self._refresh_button_icons()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self._theme_mgr.theme_changed.connect(self._on_theme_changed)
        self.retranslate()

    def _create_network_group_page(self) -> QWidget:
        """Group 01: Network Connections with Level-2 navigation (4 tabs)."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(0)

        self._tabs = QTabWidget()
        self._active_tab = self._create_active_tab()
        self._tcp_server_tab = self._create_tcp_server_tab()
        self._tcp_client_tab = self._create_tcp_client_tab()
        self._udp_tab = self._create_udp_tab()

        self._tabs.addTab(self._active_tab, "Active")
        self._tabs.addTab(self._tcp_server_tab, "TCP Server")
        self._tabs.addTab(self._tcp_client_tab, "TCP Client")
        self._tabs.addTab(self._udp_tab, "UDP")
        self._tabs.setTabToolTip(0, "Active OS connections and app-managed sessions")
        self._tabs.setTabToolTip(1, "Host a multi-client Dual-Stack TCP Server")
        self._tabs.setTabToolTip(2, "Connect as a Dual-Stack TCP Client")
        self._tabs.setTabToolTip(3, "Send and listen for Dual-Stack UDP packets")
        layout.addWidget(self._tabs, 1)

        return page

    # ─── Group 01 / Tab 1: Active Connections ────────────────────

    def _create_active_tab(self) -> QWidget:
        """Create active connections tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # Toolbar
        controls = QHBoxLayout()
        controls.setSpacing(8)

        self._active_refresh_btn = QPushButton("Refresh")
        self._active_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._active_refresh_btn.clicked.connect(self._refresh_active)
        controls.addWidget(self._active_refresh_btn)

        self._conn_filter = QComboBox()
        self._conn_filter.addItem("All", "ALL")
        self._conn_filter.addItem("TCP", "TCP")
        self._conn_filter.addItem("UDP", "UDP")
        self._conn_filter.setMinimumWidth(90)
        self._conn_filter.currentIndexChanged.connect(self._refresh_active)
        controls.addWidget(self._conn_filter)

        self._conn_search = QLineEdit()
        self._conn_search.setPlaceholderText("Search local/remote IP, port, PID, or process...")
        self._conn_search.textChanged.connect(self._filter_connections)
        controls.addWidget(self._conn_search, 1)

        self._active_count_lbl = QLabel("0 connections")
        self._active_count_lbl.setProperty("role", "muted")
        controls.addWidget(self._active_count_lbl)

        layout.addLayout(controls)

        # App-Managed Sessions Strip (only visible when app-owned sessions exist)
        self._managed_sessions_strip = QFrame()
        self._managed_sessions_strip.setObjectName("sessionStrip")
        self._managed_sessions_strip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        strip_layout = QHBoxLayout(self._managed_sessions_strip)
        strip_layout.setContentsMargins(12, 7, 12, 7)
        strip_layout.setSpacing(10)

        self._managed_strip_lbl = QLabel("App-Managed Sessions:")
        self._managed_strip_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")
        strip_layout.addWidget(self._managed_strip_lbl)

        self._managed_tcp_srv_btn = QPushButton("Stop TCP Server")
        self._managed_tcp_srv_btn.setProperty("variant", "danger")
        self._managed_tcp_srv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._managed_tcp_srv_btn.clicked.connect(self._confirm_stop_tcp_server)
        strip_layout.addWidget(self._managed_tcp_srv_btn)

        self._managed_tcp_cli_btn = QPushButton("Disconnect TCP Client")
        self._managed_tcp_cli_btn.setProperty("variant", "danger")
        self._managed_tcp_cli_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._managed_tcp_cli_btn.clicked.connect(self._confirm_disconnect_tcp_client)
        strip_layout.addWidget(self._managed_tcp_cli_btn)

        self._managed_udp_btn = QPushButton("Stop UDP Listener")
        self._managed_udp_btn.setProperty("variant", "danger")
        self._managed_udp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._managed_udp_btn.clicked.connect(self._confirm_stop_udp)
        strip_layout.addWidget(self._managed_udp_btn)

        strip_layout.addStretch()
        self._managed_sessions_strip.setVisible(False)
        layout.addWidget(self._managed_sessions_strip)

        # Table + EmptyState stack
        self._active_stack = QStackedWidget()

        self._conn_table = QTableWidget()
        self._conn_table.setAlternatingRowColors(True)
        self._conn_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._conn_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._conn_table.setSortingEnabled(True)
        self._conn_table.verticalHeader().setVisible(False)
        self._conn_table.verticalHeader().setDefaultSectionSize(36)
        self._conn_table.setColumnCount(9)
        self._conn_table.setHorizontalHeaderLabels(
            [
                "Local Address",
                "Local Port",
                "Remote Address",
                "Remote Port",
                "Protocol",
                "State",
                "PID",
                "Process",
                "Duration",
            ]
        )

        header = self._conn_table.horizontalHeader()
        for i in range(9):
            header.setSectionResizeMode(
                i,
                QHeaderView.ResizeMode.Stretch
                if i in (0, 2, 7)
                else QHeaderView.ResizeMode.ResizeToContents,
            )

        self._active_empty = EmptyState(
            title="No Active Connections",
            message="Click Refresh to inspect live TCP/UDP sockets, or start a TCP/UDP service in the adjacent tabs.",
            icon=IconName.ACTIVITY,
            action_text="Refresh Connections",
            on_action=self._refresh_active,
        )

        self._active_stack.addWidget(self._conn_table)
        self._active_stack.addWidget(self._active_empty)
        self._active_stack.setCurrentWidget(self._active_empty)
        layout.addWidget(self._active_stack, 1)
        return widget

    # ─── Shared Helpers ──────────────────────────────────────────

    @staticmethod
    def _create_ip_version_combo() -> QComboBox:
        """Create a standardized Dual-Stack IP version selector."""
        combo = QComboBox()
        combo.addItems(["Auto (Dual-Stack)", "IPv4", "IPv6"])
        combo.setMinimumWidth(145)
        return combo

    @staticmethod
    def _ip_ver_value(combo: QComboBox) -> str:
        """Convert IP version combo selection to 'auto', 'ipv4', or 'ipv6'."""
        idx = combo.currentIndex()
        if idx == 1:
            return "ipv4"
        if idx == 2:
            return "ipv6"
        return "auto"

    @staticmethod
    def _set_button_variant(btn: QPushButton, variant: str) -> None:
        """Apply a ThemeManager dynamic button variant and repolish cleanly."""
        btn.setProperty("variant", variant)
        ThemeManager.repolish(btn)

    # ─── Group 01 / Tab 2: TCP Server ────────────────────────────

    def _create_tcp_server_tab(self) -> QWidget:
        """Create TCP server tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # Server config card
        cfg_card = QFrame()
        cfg_card.setObjectName("card")
        cfg_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        config_row = QHBoxLayout(cfg_card)
        config_row.setContentsMargins(14, 10, 14, 10)
        config_row.setSpacing(10)

        self._srv_bind_lbl = QLabel("Bind Host:")
        config_row.addWidget(self._srv_bind_lbl)
        self._server_bind_host = QLineEdit()
        self._server_bind_host.setPlaceholderText("All interfaces (auto)")
        self._server_bind_host.setMinimumWidth(145)
        self._server_bind_host.setMaximumWidth(200)
        config_row.addWidget(self._server_bind_host)

        self._srv_port_lbl = QLabel("Port:")
        config_row.addWidget(self._srv_port_lbl)
        self._server_port = QSpinBox()
        self._server_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._server_port.setRange(1, 65535)
        self._server_port.setValue(5000)
        self._server_port.setFixedWidth(74)
        config_row.addWidget(self._server_port)

        self._srv_ver_lbl = QLabel("IP Ver:")
        config_row.addWidget(self._srv_ver_lbl)
        self._server_ip_ver = self._create_ip_version_combo()
        config_row.addWidget(self._server_ip_ver)

        self._server_status_badge = StatusBadge("STOPPED", "STOPPED")
        config_row.addWidget(self._server_status_badge)

        self._server_status = QLabel("Stopped")
        self._server_status.setProperty("role", "muted")
        config_row.addWidget(self._server_status)
        config_row.addStretch()

        self._start_server_btn = QPushButton("Start Server")
        self._start_server_btn.setProperty("variant", "primary")
        self._start_server_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_server_btn.clicked.connect(self._toggle_tcp_server)
        config_row.addWidget(self._start_server_btn)
        layout.addWidget(cfg_card)

        # Splitter for clients and messages
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Client list card
        client_panel = QFrame()
        client_panel.setObjectName("card")
        client_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cl = QVBoxLayout(client_panel)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(8)
        self._tcp_clients_hdr = QLabel("Connected Clients (0)")
        self._tcp_clients_hdr.setStyleSheet("font-weight: 600; font-size: 13px;")
        cl.addWidget(self._tcp_clients_hdr)

        self._tcp_clients_stack = QStackedWidget()
        self._client_list = QTableWidget()
        self._client_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._client_list.verticalHeader().setVisible(False)
        self._client_list.setColumnCount(1)
        self._client_list.setHorizontalHeaderLabels(["Client Address"])
        self._client_list.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        self._tcp_clients_empty = EmptyState(
            title="No Connected Clients",
            message="Start the TCP Server and wait for clients to connect.",
            icon=IconName.SERVER,
        )
        self._tcp_clients_stack.addWidget(self._client_list)
        self._tcp_clients_stack.addWidget(self._tcp_clients_empty)
        self._tcp_clients_stack.setCurrentWidget(self._tcp_clients_empty)
        cl.addWidget(self._tcp_clients_stack, 1)
        splitter.addWidget(client_panel)

        # Server message log card
        msg_panel = QFrame()
        msg_panel.setObjectName("card")
        msg_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        ml = QVBoxLayout(msg_panel)
        ml.setContentsMargins(12, 12, 12, 12)
        ml.setSpacing(8)
        self._srv_msg_hdr = QLabel("Server Messages")
        self._srv_msg_hdr.setStyleSheet("font-weight: 600; font-size: 13px;")
        ml.addWidget(self._srv_msg_hdr)
        self._server_log = QTextEdit()
        self._server_log.setReadOnly(True)
        self._server_log.setPlaceholderText("TCP server events and client messages will appear here...")
        ml.addWidget(self._server_log, 1)

        send_row = QHBoxLayout()
        send_row.setSpacing(8)
        self._server_msg_input = QLineEdit()
        self._server_msg_input.setPlaceholderText("Broadcast message to all connected clients...")
        self._server_msg_input.returnPressed.connect(self._server_broadcast)
        send_row.addWidget(self._server_msg_input, 1)
        self._server_send_btn = QPushButton("Send")
        self._server_send_btn.setProperty("variant", "primary")
        self._server_send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._server_send_btn.clicked.connect(self._server_broadcast)
        send_row.addWidget(self._server_send_btn)
        ml.addLayout(send_row)

        splitter.addWidget(msg_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)
        return widget

    # ─── Group 01 / Tab 3: TCP Client ────────────────────────────

    def _create_tcp_client_tab(self) -> QWidget:
        """Create TCP client tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        cfg_card = QFrame()
        cfg_card.setObjectName("card")
        cfg_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        conn_row = QHBoxLayout(cfg_card)
        conn_row.setContentsMargins(14, 10, 14, 10)
        conn_row.setSpacing(10)

        self._cli_host_lbl = QLabel("Remote Host:")
        conn_row.addWidget(self._cli_host_lbl)
        self._client_ip = QLineEdit()
        self._client_ip.setPlaceholderText("IPv4, IPv6 (e.g. ::1), or hostname")
        conn_row.addWidget(self._client_ip, 1)

        self._cli_port_lbl = QLabel("Port:")
        conn_row.addWidget(self._cli_port_lbl)
        self._client_port = QSpinBox()
        self._client_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._client_port.setRange(1, 65535)
        self._client_port.setValue(5000)
        self._client_port.setFixedWidth(74)
        conn_row.addWidget(self._client_port)

        self._cli_ver_lbl = QLabel("IP Ver:")
        conn_row.addWidget(self._cli_ver_lbl)
        self._client_ip_ver = self._create_ip_version_combo()
        conn_row.addWidget(self._client_ip_ver)

        self._client_status_badge = StatusBadge("IDLE", "IDLE")
        conn_row.addWidget(self._client_status_badge)

        self._client_status = QLabel("Disconnected")
        self._client_status.setProperty("role", "muted")
        conn_row.addWidget(self._client_status)

        self._connect_btn = QPushButton("Connect")
        self._connect_btn.setProperty("variant", "primary")
        self._connect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._connect_btn.clicked.connect(self._toggle_tcp_client)
        conn_row.addWidget(self._connect_btn)
        layout.addWidget(cfg_card)

        log_card = QFrame()
        log_card.setObjectName("card")
        log_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        log_l = QVBoxLayout(log_card)
        log_l.setContentsMargins(12, 12, 12, 12)
        log_l.setSpacing(8)
        self._client_log = QTextEdit()
        self._client_log.setReadOnly(True)
        self._client_log.setPlaceholderText("TCP client connection log and received data...")
        log_l.addWidget(self._client_log, 1)

        send_row = QHBoxLayout()
        send_row.setSpacing(8)
        self._client_msg_input = QLineEdit()
        self._client_msg_input.setPlaceholderText("Type data to send...")
        self._client_msg_input.returnPressed.connect(self._client_send)
        self._client_msg_input.setEnabled(False)
        send_row.addWidget(self._client_msg_input, 1)

        self._client_send_btn = QPushButton("Send")
        self._client_send_btn.setProperty("variant", "primary")
        self._client_send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._client_send_btn.clicked.connect(self._client_send)
        self._client_send_btn.setEnabled(False)
        send_row.addWidget(self._client_send_btn)
        log_l.addLayout(send_row)

        layout.addWidget(log_card, 1)
        return widget

    # ─── Group 01 / Tab 4: UDP ───────────────────────────────────

    def _create_udp_tab(self) -> QWidget:
        """Create UDP tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        # Listener card
        listen_card = QFrame()
        listen_card.setObjectName("card")
        listen_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        listener_row = QHBoxLayout(listen_card)
        listener_row.setContentsMargins(14, 10, 14, 10)
        listener_row.setSpacing(10)

        self._udp_bind_lbl = QLabel("Bind Address:")
        listener_row.addWidget(self._udp_bind_lbl)
        self._udp_bind_host = QLineEdit()
        self._udp_bind_host.setPlaceholderText("All interfaces (auto)")
        self._udp_bind_host.setMinimumWidth(145)
        self._udp_bind_host.setMaximumWidth(200)
        listener_row.addWidget(self._udp_bind_host)

        self._udp_local_port_lbl = QLabel("Local Port:")
        listener_row.addWidget(self._udp_local_port_lbl)
        self._udp_port = QSpinBox()
        self._udp_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._udp_port.setRange(1, 65535)
        self._udp_port.setValue(5001)
        self._udp_port.setFixedWidth(74)
        listener_row.addWidget(self._udp_port)

        self._udp_ver_lbl = QLabel("IP Ver:")
        listener_row.addWidget(self._udp_ver_lbl)
        self._udp_ip_ver = self._create_ip_version_combo()
        listener_row.addWidget(self._udp_ip_ver)

        self._udp_status_badge = StatusBadge("STOPPED", "STOPPED")
        listener_row.addWidget(self._udp_status_badge)

        self._udp_status = QLabel("Stopped")
        self._udp_status.setProperty("role", "muted")
        listener_row.addWidget(self._udp_status)
        listener_row.addStretch()

        self._udp_listen_btn = QPushButton("Start Listener")
        self._udp_listen_btn.setProperty("variant", "primary")
        self._udp_listen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._udp_listen_btn.clicked.connect(self._toggle_udp)
        listener_row.addWidget(self._udp_listen_btn)
        layout.addWidget(listen_card)

        # UDP Packet Log
        log_card = QFrame()
        log_card.setObjectName("card")
        log_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        log_l = QVBoxLayout(log_card)
        log_l.setContentsMargins(12, 12, 12, 12)
        self._udp_log_hdr = QLabel("UDP Packet History")
        self._udp_log_hdr.setStyleSheet("font-weight: 600; font-size: 13px;")
        log_l.addWidget(self._udp_log_hdr)
        self._udp_log = QTextEdit()
        self._udp_log.setReadOnly(True)
        self._udp_log.setPlaceholderText("Sent and received UDP datagrams will appear here...")
        log_l.addWidget(self._udp_log, 1)
        layout.addWidget(log_card, 1)

        # Send UDP Packet card
        send_frame = QFrame()
        send_frame.setObjectName("card")
        send_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sl = QVBoxLayout(send_frame)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(8)
        self._udp_send_hdr = QLabel("Send UDP Packet")
        self._udp_send_hdr.setStyleSheet("font-weight: 600; font-size: 13px;")
        sl.addWidget(self._udp_send_hdr)

        target_row = QHBoxLayout()
        target_row.setSpacing(10)
        self._udp_remote_host_lbl = QLabel("Remote Host:")
        target_row.addWidget(self._udp_remote_host_lbl)
        self._udp_target_ip = QLineEdit()
        self._udp_target_ip.setPlaceholderText("IPv4, IPv6 (e.g. ::1), or hostname")
        target_row.addWidget(self._udp_target_ip, 1)

        self._udp_remote_port_lbl = QLabel("Remote Port:")
        target_row.addWidget(self._udp_remote_port_lbl)
        self._udp_target_port = QSpinBox()
        self._udp_target_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._udp_target_port.setRange(1, 65535)
        self._udp_target_port.setValue(5001)
        self._udp_target_port.setFixedWidth(74)
        target_row.addWidget(self._udp_target_port)
        sl.addLayout(target_row)

        msg_row = QHBoxLayout()
        msg_row.setSpacing(8)
        self._udp_msg_input = QLineEdit()
        self._udp_msg_input.setPlaceholderText("UDP payload message...")
        self._udp_msg_input.returnPressed.connect(self._udp_send)
        msg_row.addWidget(self._udp_msg_input, 1)
        self._udp_send_btn = QPushButton("Send Packet")
        self._udp_send_btn.setProperty("variant", "primary")
        self._udp_send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._udp_send_btn.clicked.connect(self._udp_send)
        msg_row.addWidget(self._udp_send_btn)
        sl.addLayout(msg_row)

        layout.addWidget(send_frame)
        return widget

    # ─── Group 02: LAN Chat (Standalone) ─────────────────────────

    def _create_chat_tab(self) -> QWidget:
        """Create standalone LAN Chat workspace."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)

        # Chat config card (2 tidy rows for clean responsiveness at 1280x720)
        cfg_card = QFrame()
        cfg_card.setObjectName("card")
        cfg_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cfg_l = QVBoxLayout(cfg_card)
        cfg_l.setContentsMargins(14, 10, 14, 10)
        cfg_l.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self._chat_user_lbl = QLabel("Username:")
        row1.addWidget(self._chat_user_lbl)
        self._chat_username = QLineEdit()
        self._chat_username.setPlaceholderText("Your display name")
        self._chat_username.setMaximumWidth(160)
        row1.addWidget(self._chat_username)

        self._chat_port_lbl = QLabel("Port:")
        row1.addWidget(self._chat_port_lbl)
        self._chat_port = QSpinBox()
        self._chat_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._chat_port.setRange(1, 65535)
        self._chat_port.setValue(5002)
        self._chat_port.setFixedWidth(74)
        row1.addWidget(self._chat_port)

        self._chat_ver_lbl = QLabel("IP Ver:")
        row1.addWidget(self._chat_ver_lbl)
        self._chat_ip_ver = self._create_ip_version_combo()
        row1.addWidget(self._chat_ip_ver)

        self._chat_save_history_chk = QCheckBox("Save History")
        self._chat_save_history_chk.setChecked(True)
        self._chat_save_history_chk.toggled.connect(self._on_chat_save_history_toggled)
        row1.addWidget(self._chat_save_history_chk)

        row1.addStretch()
        self._chat_status_badge = StatusBadge("IDLE", "IDLE")
        row1.addWidget(self._chat_status_badge)
        self._chat_status = QLabel("")
        self._chat_status.setProperty("role", "muted")
        row1.addWidget(self._chat_status)
        cfg_l.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self._chat_server_btn = QPushButton("Host Chat Room")
        self._chat_server_btn.setProperty("variant", "primary")
        self._chat_server_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_server_btn.clicked.connect(self._toggle_chat_server)
        row2.addWidget(self._chat_server_btn)

        sep = QLabel("|")
        sep.setProperty("role", "muted")
        row2.addWidget(sep)

        self._chat_join_lbl = QLabel("Join Host / IP:")
        row2.addWidget(self._chat_join_lbl)
        self._chat_server_ip = QLineEdit()
        self._chat_server_ip.setPlaceholderText("IPv4, IPv6, or hostname")
        self._chat_server_ip.setMinimumWidth(200)
        self._chat_server_ip.textChanged.connect(self._update_chat_file_target_hint)
        row2.addWidget(self._chat_server_ip, 1)

        self._chat_connect_btn = QPushButton("Join Chat")
        self._chat_connect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_connect_btn.clicked.connect(self._toggle_chat_client)
        row2.addWidget(self._chat_connect_btn)
        cfg_l.addLayout(row2)

        layout.addWidget(cfg_card)

        # Splitter: Online Users list (left) + Messages area (right)
        chat_split = QSplitter(Qt.Orientation.Horizontal)

        users_panel = QFrame()
        users_panel.setObjectName("card")
        users_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        users_layout = QVBoxLayout(users_panel)
        users_layout.setContentsMargins(12, 12, 12, 12)
        users_layout.setSpacing(8)
        self._chat_users_hdr = QLabel("Online Users (0)")
        self._chat_users_hdr.setStyleSheet("font-weight: 700; font-size: 13px;")
        users_layout.addWidget(self._chat_users_hdr)

        self._chat_users_stack = QStackedWidget()
        self._chat_users_list = QListWidget()
        self._chat_users_list.setMinimumWidth(180)
        self._chat_users_list.currentItemChanged.connect(
            lambda _cur, _prev: self._update_chat_file_target_hint()
        )
        self._chat_users_empty = EmptyState(
            title="No Users Online",
            message="Host or join a LAN Chat room to see active peers.",
            icon=IconName.USER,
        )
        self._chat_users_stack.addWidget(self._chat_users_list)
        self._chat_users_stack.addWidget(self._chat_users_empty)
        self._chat_users_stack.setCurrentWidget(self._chat_users_empty)
        users_layout.addWidget(self._chat_users_stack, 1)

        self._chat_mod_lbl = QLabel("Speech Moderation")
        self._chat_mod_lbl.setProperty("role", "muted")
        self._chat_mod_lbl.setStyleSheet("font-size: 11px; font-weight: 700; margin-top: 4px;")
        users_layout.addWidget(self._chat_mod_lbl)

        self._chat_mute_btn = QPushButton("Mute User")
        self._chat_mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_mute_btn.clicked.connect(lambda: self._moderate_selected_chat_user("MUTE"))
        users_layout.addWidget(self._chat_mute_btn)

        self._chat_block_btn = QPushButton("Block User")
        self._chat_block_btn.setProperty("variant", "danger")
        self._chat_block_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_block_btn.clicked.connect(lambda: self._moderate_selected_chat_user("BLOCK"))
        users_layout.addWidget(self._chat_block_btn)

        self._chat_delete_btn = QPushButton("Delete User")
        self._chat_delete_btn.setProperty("variant", "danger")
        self._chat_delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_delete_btn.clicked.connect(lambda: self._moderate_selected_chat_user("DELETE"))
        users_layout.addWidget(self._chat_delete_btn)

        self._chat_filter_btn = QPushButton("Speech Filter Rules")
        self._chat_filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_filter_btn.clicked.connect(self._open_speech_filter_dialog)
        users_layout.addWidget(self._chat_filter_btn)

        chat_split.addWidget(users_panel)

        msg_panel = QFrame()
        msg_panel.setObjectName("card")
        msg_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        msg_layout = QVBoxLayout(msg_panel)
        msg_layout.setContentsMargins(12, 12, 12, 12)
        msg_layout.setSpacing(8)

        # Compact chat file-sharing header strip (Zalo/Telegram style)
        chat_hdr = QHBoxLayout()
        chat_hdr.setSpacing(8)
        self._chat_file_target_lbl = QLabel("File target: auto (select peer or join room)")
        self._chat_file_target_lbl.setProperty("role", "muted")
        self._chat_file_target_lbl.setStyleSheet("font-size: 11px;")
        chat_hdr.addWidget(self._chat_file_target_lbl, 1)

        self._chat_send_all_chk = QCheckBox("Send to All Peers")
        self._chat_send_all_chk.setToolTip(
            "Broadcast attached files to every online peer IP in the chat room"
        )
        self._chat_send_all_chk.toggled.connect(lambda _c: self._update_chat_file_target_hint())
        chat_hdr.addWidget(self._chat_send_all_chk)

        self._chat_open_files_btn = QPushButton("Received Files")
        self._chat_open_files_btn.setProperty("variant", "ghost")
        self._chat_open_files_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_open_files_btn.setToolTip(
            "Open the folder where received files are saved"
        )
        self._chat_open_files_btn.setIconSize(QSize(14, 14))
        self._chat_open_files_btn.clicked.connect(self._open_received_files_folder)
        chat_hdr.addWidget(self._chat_open_files_btn)

        self._chat_queue_btn = QPushButton("Queue")
        self._chat_queue_btn.setProperty("variant", "ghost")
        self._chat_queue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_queue_btn.setToolTip(
            "Open full File Transfer queue, Pause/Resume, and history"
        )
        self._chat_queue_btn.clicked.connect(lambda: self.switch_group("file"))
        chat_hdr.addWidget(self._chat_queue_btn)
        msg_layout.addLayout(chat_hdr)

        self._chat_display = QTextBrowser()
        self._chat_display.setReadOnly(True)
        self._chat_display.setOpenExternalLinks(False)
        self._chat_display.anchorClicked.connect(self._on_chat_link_clicked)
        self._chat_display.setAcceptDrops(True)
        self._chat_display.installEventFilter(self)
        self._chat_display.setPlaceholderText(
            "Messages from LAN Chat will appear here. Drag & drop files here to send!"
        )
        msg_layout.addWidget(self._chat_display, 1)

        # Inline file transfer progress strip inside LAN Chat
        self._chat_file_bar_wrap = QFrame()
        self._chat_file_bar_wrap.setObjectName("sessionStrip")
        self._chat_file_bar_wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cf_layout = QHBoxLayout(self._chat_file_bar_wrap)
        cf_layout.setContentsMargins(10, 6, 10, 6)
        cf_layout.setSpacing(8)
        self._chat_file_status_lbl = QLabel("")
        self._chat_file_status_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
        cf_layout.addWidget(self._chat_file_status_lbl)
        self._chat_file_progress = QProgressBar()
        self._chat_file_progress.setFixedHeight(8)
        cf_layout.addWidget(self._chat_file_progress, 1)
        self._chat_file_cancel_btn = QPushButton("Cancel")
        self._chat_file_cancel_btn.setProperty("variant", "danger")
        self._chat_file_cancel_btn.setFixedHeight(26)
        self._chat_file_cancel_btn.clicked.connect(self._cancel_transfer)
        cf_layout.addWidget(self._chat_file_cancel_btn)
        self._chat_file_bar_wrap.setVisible(False)
        msg_layout.addWidget(self._chat_file_bar_wrap)

        # Theme-aware restriction warning banner
        self._chat_warning_label = QLabel(
            "You are currently muted or banned from sending messages."
        )
        self._chat_warning_label.setObjectName("warningBanner")
        self._chat_warning_label.setVisible(False)
        msg_layout.addWidget(self._chat_warning_label)

        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self._chat_attach_btn = QPushButton("Attach")
        self._chat_attach_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_attach_btn.setIconSize(QSize(15, 15))
        self._chat_attach_btn.setToolTip(
            "Send file(s) directly inside LAN Chat (SHA-256 verified over port 5003)"
        )
        self._chat_attach_btn.clicked.connect(self._attach_and_send_chat_file)
        self._chat_attach_btn.setEnabled(False)
        input_row.addWidget(self._chat_attach_btn)

        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Type a message and press Enter...")
        self._chat_input.returnPressed.connect(self._send_chat)
        self._chat_input.setEnabled(False)
        input_row.addWidget(self._chat_input, 1)

        self._chat_send_btn = QPushButton("Send")
        self._chat_send_btn.setProperty("variant", "primary")
        self._chat_send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_send_btn.clicked.connect(self._send_chat)
        self._chat_send_btn.setEnabled(False)
        input_row.addWidget(self._chat_send_btn)
        msg_layout.addLayout(input_row)

        chat_split.addWidget(msg_panel)
        chat_split.setStretchFactor(0, 1)
        chat_split.setStretchFactor(1, 3)
        layout.addWidget(chat_split, 1)

        return widget

    # ─── Group 03: File Transfer (Standalone) ────────────────────

    def _create_file_tab(self) -> QWidget:
        """Create standalone File Transfer workspace."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(10)

        # Receive section
        recv_frame = QFrame()
        recv_frame.setObjectName("card")
        recv_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        rl = QVBoxLayout(recv_frame)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)

        self._file_recv_hdr = QLabel("Receive Files (SHA-256 Verified)")
        self._file_recv_hdr.setStyleSheet("font-weight: 600; font-size: 13px;")
        rl.addWidget(self._file_recv_hdr)

        recv_row = QHBoxLayout()
        recv_row.setSpacing(10)
        self._file_recv_port_lbl = QLabel("Port:")
        recv_row.addWidget(self._file_recv_port_lbl)
        self._file_recv_port = QSpinBox()
        self._file_recv_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._file_recv_port.setRange(1, 65535)
        self._file_recv_port.setValue(5003)
        self._file_recv_port.setFixedWidth(74)
        recv_row.addWidget(self._file_recv_port)

        self._file_ver_lbl = QLabel("IP Ver:")
        recv_row.addWidget(self._file_ver_lbl)
        self._file_ip_ver = self._create_ip_version_combo()
        recv_row.addWidget(self._file_ip_ver)

        self._file_recv_status_badge = StatusBadge("STOPPED", "STOPPED")
        recv_row.addWidget(self._file_recv_status_badge)

        self._file_recv_status = QLabel("Not listening")
        self._file_recv_status.setProperty("role", "muted")
        recv_row.addWidget(self._file_recv_status)
        recv_row.addStretch()

        self._file_recv_btn = QPushButton("Start Receiving")
        self._file_recv_btn.setProperty("variant", "primary")
        self._file_recv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._file_recv_btn.clicked.connect(self._toggle_file_server)
        recv_row.addWidget(self._file_recv_btn)
        rl.addLayout(recv_row)

        self._file_recv_progress = QProgressBar()
        self._file_recv_progress.setFixedHeight(8)
        self._file_recv_progress.setVisible(False)
        rl.addWidget(self._file_recv_progress)
        layout.addWidget(recv_frame)

        # Send section
        send_frame = QFrame()
        send_frame.setObjectName("card")
        send_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sl = QVBoxLayout(send_frame)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(8)

        self._file_send_hdr = QLabel("Send Files (Queue, Pause/Resume, SHA-256 Integrity)")
        self._file_send_hdr.setStyleSheet("font-weight: 600; font-size: 13px;")
        sl.addWidget(self._file_send_hdr)

        target_row = QHBoxLayout()
        target_row.setSpacing(10)
        self._file_target_lbl = QLabel("Target Host/IP:")
        target_row.addWidget(self._file_target_lbl)
        self._file_target_ip = QLineEdit()
        self._file_target_ip.setPlaceholderText("IPv4, IPv6, or hostname")
        target_row.addWidget(self._file_target_ip, 1)

        self._file_target_port_lbl = QLabel("Port:")
        target_row.addWidget(self._file_target_port_lbl)
        self._file_target_port = QSpinBox()
        self._file_target_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._file_target_port.setRange(1, 65535)
        self._file_target_port.setValue(5003)
        self._file_target_port.setFixedWidth(74)
        target_row.addWidget(self._file_target_port)

        self._file_sender_lbl = QLabel("Sender:")
        target_row.addWidget(self._file_sender_lbl)
        self._file_sender_user = QLineEdit()
        self._file_sender_user.setPlaceholderText("username")
        self._file_sender_user.setText("user1")
        self._file_sender_user.setMaximumWidth(130)
        target_row.addWidget(self._file_sender_user)
        sl.addLayout(target_row)

        file_row = QHBoxLayout()
        file_row.setSpacing(8)
        self._file_path_input = QLineEdit()
        self._file_path_input.setPlaceholderText("Select one or more files to send...")
        self._file_path_input.setReadOnly(True)
        file_row.addWidget(self._file_path_input, 1)

        self._file_browse_btn = QPushButton("Browse Files")
        self._file_browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._file_browse_btn.clicked.connect(self._browse_file)
        file_row.addWidget(self._file_browse_btn)

        self._file_send_btn = QPushButton("Send / Enqueue")
        self._file_send_btn.setProperty("variant", "primary")
        self._file_send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._file_send_btn.clicked.connect(self._send_file)
        file_row.addWidget(self._file_send_btn)

        self._file_pause_btn = QPushButton("Pause")
        self._file_pause_btn.setEnabled(False)
        self._file_pause_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._file_pause_btn.clicked.connect(self._toggle_pause_transfer)
        file_row.addWidget(self._file_pause_btn)

        self._file_cancel_btn = QPushButton("Cancel")
        self._file_cancel_btn.setProperty("variant", "danger")
        self._file_cancel_btn.setEnabled(False)
        self._file_cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._file_cancel_btn.clicked.connect(self._cancel_transfer)
        file_row.addWidget(self._file_cancel_btn)
        sl.addLayout(file_row)

        self._file_send_progress = QProgressBar()
        self._file_send_progress.setFixedHeight(8)
        self._file_send_progress.setVisible(False)
        sl.addWidget(self._file_send_progress)

        self._file_speed_label = QLabel("")
        self._file_speed_label.setProperty("role", "muted")
        sl.addWidget(self._file_speed_label)
        layout.addWidget(send_frame)

        # Queue / History table (with EmptyState) + Activity Log
        split_file = QSplitter(Qt.Orientation.Vertical)

        self._transfer_stack = QStackedWidget()
        self._transfer_table = ModernTable(["File Name", "Direction", "Size", "Peer", "Status"])
        self._transfer_table.verticalHeader().setDefaultSectionSize(36)
        self._transfer_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._transfer_empty = EmptyState(
            title="No File Transfers Yet",
            message="Select files above to enqueue a transfer, or start receiving to accept incoming files.",
            icon=IconName.DOWNLOAD,
            action_text="Browse Files",
            on_action=self._browse_file,
        )
        self._transfer_stack.addWidget(self._transfer_table)
        self._transfer_stack.addWidget(self._transfer_empty)
        self._transfer_stack.setCurrentWidget(self._transfer_empty)
        split_file.addWidget(self._transfer_stack)

        self._file_log = QTextEdit()
        self._file_log.setReadOnly(True)
        self._file_log.setPlaceholderText("File transfer activity and SHA-256 verification log...")
        split_file.addWidget(self._file_log)
        split_file.setSizes([180, 110])
        layout.addWidget(split_file, 1)

        return widget

    # ─── Signal Connections ──────────────────────────────────────

    def _connect_signals(self) -> None:
        """Connect all network component signals (single connection per signal)."""
        # TCP Server
        self._tcp_server.server_started.connect(self._on_server_started)
        self._tcp_server.server_stopped.connect(self._on_server_stopped)
        self._tcp_server.server_error.connect(self._on_server_error)
        self._tcp_server.client_connected.connect(self._on_client_connected)
        self._tcp_server.client_disconnected.connect(self._on_client_disconnected)
        self._tcp_server.message_received.connect(self._on_server_message)

        # TCP Client
        self._tcp_client.connected.connect(self._on_client_connected_to_server)
        self._tcp_client.disconnected.connect(self._on_client_disconnected_from_server)
        self._tcp_client.message_received.connect(self._on_client_message)
        self._tcp_client.connection_error.connect(self._on_client_error)

        # UDP
        self._udp_manager.listener_started.connect(self._on_udp_started)
        self._udp_manager.listener_stopped.connect(self._on_udp_stopped)
        self._udp_manager.message_received.connect(self._on_udp_received)
        self._udp_manager.udp_error.connect(self._on_udp_error)

        # File Transfer
        self._file_server.server_ready.connect(self._on_file_server_ready)
        self._file_server.server_stopped.connect(self._on_file_server_stopped)
        self._file_server.transfer_started.connect(self._on_file_recv_started)
        self._file_server.transfer_progress.connect(self._on_file_recv_progress)
        self._file_server.transfer_complete.connect(self._on_file_recv_complete)
        self._file_server.transfer_error.connect(self._on_file_error)

        self._file_client.transfer_started.connect(self._on_file_send_started)
        self._file_client.transfer_progress.connect(self._on_file_send_progress)
        self._file_client.transfer_complete.connect(self._on_file_send_complete)
        self._file_client.transfer_error.connect(self._on_file_error)
        self._file_client.speed_update.connect(self._on_file_speed)

        # Chat
        self._chat_server.server_started.connect(self._on_chat_server_started)
        self._chat_server.server_stopped.connect(self._on_chat_server_stopped)
        self._chat_server.chat_message.connect(self._on_chat_message_server)
        self._chat_server.user_joined.connect(self._on_chat_user_joined)
        self._chat_server.user_left.connect(self._on_chat_user_left)
        self._chat_server.users_updated.connect(self._update_chat_users)
        self._chat_server.chat_error.connect(self._on_chat_error)
        self._chat_server.user_restricted.connect(self._on_server_user_restricted)

        self._chat_client.connected.connect(self._on_chat_client_connected)
        self._chat_client.disconnected.connect(self._on_chat_client_disconnected)
        self._chat_client.chat_message.connect(self._on_chat_message_client)
        self._chat_client.users_updated.connect(self._update_chat_users)
        self._chat_client.chat_error.connect(self._on_chat_error)
        self._chat_client.policy_updated.connect(self._on_chat_policy_updated)

    # ─── Navigation, Theme & Live Badges ─────────────────────────

    def _on_group_changed(self, group_key: str) -> None:
        """Switch visible level-1 group without interrupting active sessions or drafts."""
        mapping = {
            "network": self._network_group_page,
            "chat": self._chat_tab,
            "file": self._file_tab,
        }
        target = mapping.get(group_key)
        if target is None:
            return
        self._group_stack.setCurrentWidget(target)
        if group_key == "chat":
            self._chat_unread_count = 0
        self._update_nav_badges()

    def _refresh_local_ip_chip(self) -> None:
        """Display live LAN IPv4/IPv6 endpoint in header chip."""
        try:
            ips = get_local_ips()
            v4 = ips.get("ipv4") or "N/A"
            v6 = ips.get("ipv6") or ""
            txt = f"LAN: {v4}" + (f" | {v6}" if v6 else "")
            self._local_ip_lbl.setText(txt)
        except Exception as e:
            logger.debug("Failed to refresh local IP chip: %s", e)
            self._local_ip_lbl.setText("LAN: N/A")

    def _refresh_button_icons(self, _theme: str = "") -> None:
        """Keep SVG icons synced with active Light/Dark theme tokens."""
        t = self._theme_mgr.tokens
        self._local_ip_icon.setPixmap(get_icon(IconName.NETWORK, color=t.primary, size=14).pixmap(14, 14))
        self._active_refresh_btn.setIcon(get_icon(IconName.REFRESH, color=t.text_secondary, size=14))
        any_hosted = any(
            [
                self._tcp_server.is_running,
                self._udp_manager.is_running,
                self._chat_server.isRunning(),
                self._file_server.isRunning(),
            ]
        )
        host_icon = IconName.CLOSE if any_hosted else IconName.SERVER
        self._host_all_btn.setIcon(get_icon(host_icon, color=t.text_on_primary if not any_hosted else t.danger, size=14))
        if hasattr(self, "_chat_attach_btn"):
            self._chat_attach_btn.setIcon(get_icon(IconName.PAPERCLIP, color=t.text_primary, size=15))
        if hasattr(self, "_chat_open_files_btn"):
            self._chat_open_files_btn.setIcon(get_icon(IconName.FOLDER, color=t.text_secondary, size=14))

    def _on_theme_changed(self, _theme: str = "") -> None:
        """Refresh token-based icons and re-tint table cells when Light/Dark toggles."""
        self._refresh_button_icons()
        if self._conn_table.rowCount() > 0:
            self._refresh_active()

    def _update_nav_badges(self) -> None:
        """Update live status counts on the 3 primary segmented navigation buttons."""
        net_active = sum(
            [
                bool(self._tcp_server.is_running),
                bool(self._tcp_client.is_connected),
                bool(self._udp_manager.is_running),
            ]
        )
        self._group_nav.set_badge("network", f"{net_active} on" if net_active else "")

        if self._chat_unread_count > 0:
            self._group_nav.set_badge("chat", f"{self._chat_unread_count} new")
        elif self._chat_server.isRunning() or self._chat_client.is_connected:
            self._group_nav.set_badge("chat", "live")
        else:
            self._group_nav.set_badge("chat", "")

        ft_count = self.active_transfer_count()
        if ft_count > 0:
            self._group_nav.set_badge("file", f"{ft_count} active")
        elif self._file_server.isRunning():
            self._group_nav.set_badge("file", "listen")
        else:
            self._group_nav.set_badge("file", "")

        any_hosted = any(
            [
                self._tcp_server.is_running,
                self._udp_manager.is_running,
                self._chat_server.isRunning(),
                self._file_server.isRunning(),
            ]
        )
        tr_k = self._lang_mgr.tr_key
        self._host_all_btn.setText(tr_k("connections.stop_all") if any_hosted else tr_k("connections.host_all"))
        self._set_button_variant(self._host_all_btn, "danger" if any_hosted else "primary")
        self._refresh_button_icons()

    def _update_managed_sessions_bar(self) -> None:
        """Show real Disconnect/Stop buttons in Active tab for active app-managed sessions."""
        tcp_srv_on = bool(self._tcp_server.is_running)
        tcp_cli_on = bool(self._tcp_client.is_connected)
        udp_on = bool(self._udp_manager.is_running)

        self._managed_tcp_srv_btn.setVisible(tcp_srv_on)
        self._managed_tcp_cli_btn.setVisible(tcp_cli_on)
        self._managed_udp_btn.setVisible(udp_on)
        self._managed_sessions_strip.setVisible(tcp_srv_on or tcp_cli_on or udp_on)

    def _toggle_host_all(self, confirm: bool = True) -> None:
        """Start or stop all 4 hosted LAN services together (TCP, UDP, Chat, File Receiver)."""
        any_running = any(
            [
                self._tcp_server.is_running,
                self._udp_manager.is_running,
                self._chat_server.isRunning(),
                self._file_server.isRunning(),
            ]
        )
        if any_running:
            has_activity = (
                self._tcp_server.client_count > 0 or self.active_transfer_count() > 0
            )
            if confirm and has_activity:
                tr_k = self._lang_mgr.tr_key
                dlg = ConfirmationDialog(
                    tr_k("connections.stop_all_title"),
                    tr_k("connections.stop_all_msg"),
                    confirm_label=tr_k("connections.stop_all"),
                    danger=True,
                    parent=self,
                )
                if not dlg.exec():
                    return
            if self._tcp_server.is_running:
                self._toggle_tcp_server()
            if self._udp_manager.is_running:
                self._toggle_udp()
            if self._chat_server.isRunning():
                self._toggle_chat_server()
            if self._file_server.isRunning():
                self._toggle_file_server()
            self.show_toast.emit("Stopped all hosted LAN services.", "info")
        else:
            if not self._tcp_server.is_running:
                self._toggle_tcp_server()
            if not self._udp_manager.is_running:
                self._toggle_udp()
            if not self._chat_server.isRunning():
                self._toggle_chat_server()
            if not self._file_server.isRunning():
                self._toggle_file_server()
            self.show_toast.emit(
                "Hosting all LAN services (TCP:5000, UDP:5001, Chat:5002, File:5003).",
                "success",
            )
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def _confirm_stop_tcp_server(self) -> None:
        dlg = ConfirmationDialog(
            "Stop TCP Server",
            "Stop the running TCP Server and disconnect active clients?",
            confirm_label="Stop Server",
            danger=True,
            parent=self,
        )
        if dlg.exec() and self._tcp_server.is_running:
            self._toggle_tcp_server()

    def _confirm_disconnect_tcp_client(self) -> None:
        dlg = ConfirmationDialog(
            "Disconnect TCP Client",
            "Close the active TCP Client connection?",
            confirm_label="Disconnect",
            danger=True,
            parent=self,
        )
        if dlg.exec() and self._tcp_client.is_connected:
            self._toggle_tcp_client()

    def _confirm_stop_udp(self) -> None:
        dlg = ConfirmationDialog(
            "Stop UDP Listener",
            "Stop listening for incoming UDP packets?",
            confirm_label="Stop Listener",
            danger=True,
            parent=self,
        )
        if dlg.exec() and self._udp_manager.is_running:
            self._toggle_udp()

    # ─── Active Connections Logic ────────────────────────────────

    def _refresh_active(self) -> None:
        """Refresh active connections table using theme-aware colors."""
        proto_filter = self._conn_filter.currentData() or "ALL"
        proto = None if proto_filter == "All" else proto_filter
        connections = self._mon_service.get_active_connections(proto)

        t = self._theme_mgr.tokens
        mono_font = QFont()
        mono_font.setFamilies(["JetBrains Mono", "Cascadia Code", "Consolas"])
        mono_font.setPointSize(11)

        self._conn_table.setSortingEnabled(False)
        self._conn_table.setRowCount(0)

        now_mono = time.monotonic()
        active_keys = set()

        for conn in connections:
            row = self._conn_table.rowCount()
            self._conn_table.insertRow(row)

            key = (
                conn.protocol,
                conn.local_address,
                conn.local_port,
                conn.remote_address,
                conn.remote_port,
                conn.pid,
            )
            active_keys.add(key)
            if key not in self._conn_first_seen:
                self._conn_first_seen[key] = now_mono
            elapsed_s = int(max(0, now_mono - self._conn_first_seen[key]))
            h, rem = divmod(elapsed_s, 3600)
            m, s = divmod(rem, 60)
            dur_str = f"{h:02d}:{m:02d}:{s:02d}"

            local_addr_item = QTableWidgetItem(conn.local_address)
            local_addr_item.setFont(mono_font)
            local_addr_item.setForeground(QBrush(QColor(t.info)))
            self._conn_table.setItem(row, 0, local_addr_item)

            local_port_item = QTableWidgetItem(str(conn.local_port))
            local_port_item.setFont(mono_font)
            local_port_item.setForeground(QBrush(QColor(t.primary)))
            self._conn_table.setItem(row, 1, local_port_item)

            remote_addr_item = QTableWidgetItem(conn.remote_address)
            remote_addr_item.setFont(mono_font)
            remote_addr_item.setForeground(QBrush(QColor(t.text_secondary)))
            self._conn_table.setItem(row, 2, remote_addr_item)

            remote_port_item = QTableWidgetItem(str(conn.remote_port))
            remote_port_item.setFont(mono_font)
            remote_port_item.setForeground(QBrush(QColor(t.primary)))
            self._conn_table.setItem(row, 3, remote_port_item)

            self._conn_table.setCellWidget(row, 4, StatusBadge(conn.protocol, conn.protocol))
            self._conn_table.setCellWidget(row, 5, StatusBadge(conn.state, conn.state))

            pid_item = QTableWidgetItem(str(conn.pid) if conn.pid else "N/A")
            pid_item.setForeground(QBrush(QColor(t.text_muted)))
            pid_item.setFont(mono_font)
            self._conn_table.setItem(row, 6, pid_item)

            self._conn_table.setItem(row, 7, QTableWidgetItem(conn.process_name))

            dur_item = QTableWidgetItem(dur_str)
            dur_item.setFont(mono_font)
            self._conn_table.setItem(row, 8, dur_item)

        self._conn_first_seen = {
            k: v for k, v in self._conn_first_seen.items() if k in active_keys
        }
        self._conn_table.setSortingEnabled(True)
        self._active_count_lbl.setText(self._lang_mgr.tr_key("connections.conn_count_fmt", count=len(connections)))
        self._active_stack.setCurrentWidget(
            self._conn_table if connections else self._active_empty
        )
        if self._conn_search.text().strip():
            self._filter_connections()

    def _filter_connections(self) -> None:
        """Filter connections table by search text."""
        search = self._conn_search.text().lower().strip()
        visible_count = 0
        for row in range(self._conn_table.rowCount()):
            match = False
            for col in range(self._conn_table.columnCount()):
                item = self._conn_table.item(row, col)
                if item and search in item.text().lower():
                    match = True
                    break
            hide = not match if search else False
            self._conn_table.setRowHidden(row, hide)
            if not hide:
                visible_count += 1
        self._active_count_lbl.setText(self._lang_mgr.tr_key("connections.conn_count_fmt", count=visible_count))
        self._active_stack.setCurrentWidget(
            self._conn_table if visible_count > 0 else self._active_empty
        )

    # ─── TCP Server Logic ────────────────────────────────────────

    def _toggle_tcp_server(self) -> None:
        if self._tcp_server.is_running:
            self._tcp_server.stop()
        else:
            host = self._server_bind_host.text().strip()
            if host and not validate_ip(host):
                self.show_toast.emit("Invalid Bind Host IP address.", "error")
                return
            port = self._server_port.value()
            ip_ver = self._ip_ver_value(self._server_ip_ver)
            self._tcp_server.configure(port=port, host=host, ip_version=ip_ver)
            self._tcp_server.start()

    def _on_server_started(self, port: int) -> None:
        self._server_status_badge.set_status("RUNNING", "RUNNING")
        self._server_status.setText(f"Port {port}")
        self._start_server_btn.setText(self._lang_mgr.tr_key("connections.stop_server"))
        self._set_button_variant(self._start_server_btn, "danger")
        self._server_log.append(f"[{get_timestamp()}] Server started on port {port}")
        ips = get_local_ips()
        self._server_log.append(
            f"[{get_timestamp()}] Listening IPv4: {format_ip_port(ips['ipv4'], port)}"
        )
        if ips.get("ipv6"):
            self._server_log.append(
                f"[{get_timestamp()}] Listening IPv6: {format_ip_port(ips['ipv6'], port)}"
            )
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def _on_server_stopped(self) -> None:
        self._server_status_badge.set_status("STOPPED", "STOPPED")
        self._server_status.setText(self._lang_mgr.tr_key("connections.status_stopped"))
        self._start_server_btn.setText(self._lang_mgr.tr_key("connections.start_server"))
        self._set_button_variant(self._start_server_btn, "primary")
        self._client_list.setRowCount(0)
        self._update_tcp_clients_state()
        self._server_log.append(f"[{get_timestamp()}] Server stopped")
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def _on_server_error(self, error: str) -> None:
        self._server_status_badge.set_status("ERROR", "ERROR")
        self._server_status.setText("Error")
        self._server_log.append(f"[{get_timestamp()}] ERROR: {error}")
        self.show_toast.emit(error, "error")

    def _update_tcp_clients_state(self) -> None:
        count = self._client_list.rowCount()
        self._tcp_clients_hdr.setText(self._lang_mgr.tr_key("connections.connected_clients", count=count))
        self._tcp_clients_stack.setCurrentWidget(
            self._client_list if count > 0 else self._tcp_clients_empty
        )

    def _on_client_connected(self, addr: str) -> None:
        row = self._client_list.rowCount()
        self._client_list.insertRow(row)
        self._client_list.setItem(row, 0, QTableWidgetItem(addr))
        self._update_tcp_clients_state()
        self._server_log.append(f"[{get_timestamp()}] Client connected: {addr}")

    def _on_client_disconnected(self, addr: str) -> None:
        for row in range(self._client_list.rowCount()):
            item = self._client_list.item(row, 0)
            if item and item.text() == addr:
                self._client_list.removeRow(row)
                break
        self._update_tcp_clients_state()
        self._server_log.append(f"[{get_timestamp()}] Client disconnected: {addr}")

    def _on_server_message(self, addr: str, msg: str) -> None:
        self._server_log.append(f"[{get_timestamp()}] {addr}: {msg}")

    def _server_broadcast(self) -> None:
        msg = self._server_msg_input.text().strip()
        if msg and self._tcp_server.is_running:
            self._tcp_server.broadcast(msg)
            self._server_log.append(f"[{get_timestamp()}] Server: {msg}")
            self._server_msg_input.clear()

    # ─── TCP Client Logic ────────────────────────────────────────

    def _toggle_tcp_client(self) -> None:
        if self._tcp_client.is_connected:
            self._tcp_client.disconnect_from_server()
        else:
            ip = self._client_ip.text().strip()
            port = self._client_port.value()
            ip_ver = self._ip_ver_value(self._client_ip_ver)
            if not validate_ip_or_hostname(ip):
                self.show_toast.emit("Invalid IPv4, IPv6, or hostname", "error")
                return
            if self._tcp_client.isRunning():
                self._tcp_client.wait(2000)
            self._tcp_client.configure(ip, port, ip_version=ip_ver)
            self._tcp_client.start()

    def _on_client_connected_to_server(self, addr: str) -> None:
        self._client_status_badge.set_status("CONNECTED", "CONNECTED")
        self._client_status.setText(addr)
        self._connect_btn.setText(self._lang_mgr.tr_key("connections.disconnect"))
        self._set_button_variant(self._connect_btn, "danger")
        self._client_msg_input.setEnabled(True)
        self._client_send_btn.setEnabled(True)
        self._client_log.append(f"[{get_timestamp()}] Connected to {addr}")
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def _on_client_disconnected_from_server(self) -> None:
        self._client_status_badge.set_status("IDLE", "IDLE")
        self._client_status.setText(self._lang_mgr.tr_key("connections.status_disconnected"))
        self._connect_btn.setText(self._lang_mgr.tr_key("connections.connect"))
        self._set_button_variant(self._connect_btn, "primary")
        self._client_msg_input.setEnabled(False)
        self._client_send_btn.setEnabled(False)
        self._client_log.append(f"[{get_timestamp()}] Disconnected")
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def _on_client_message(self, msg: str) -> None:
        self._client_log.append(f"[{get_timestamp()}] Server: {msg}")

    def _on_client_error(self, error: str) -> None:
        self._client_status_badge.set_status("ERROR", "ERROR")
        self._client_log.append(f"[{get_timestamp()}] ERROR: {error}")
        self.show_toast.emit(error, "error")

    def _client_send(self) -> None:
        msg = self._client_msg_input.text().strip()
        if msg and self._tcp_client.is_connected:
            if self._tcp_client.send_message(msg):
                self._client_log.append(f"[{get_timestamp()}] You: {msg}")
                self._client_msg_input.clear()

    # ─── UDP Logic ───────────────────────────────────────────────

    def _toggle_udp(self) -> None:
        if self._udp_manager.is_running:
            self._udp_manager.stop()
        else:
            host = self._udp_bind_host.text().strip()
            if host and not validate_ip(host):
                self.show_toast.emit("Invalid UDP Bind Address.", "error")
                return
            port = self._udp_port.value()
            ip_ver = self._ip_ver_value(self._udp_ip_ver)
            self._udp_manager.configure(port=port, host=host, ip_version=ip_ver)
            self._udp_manager.start()

    def _on_udp_started(self, port: int) -> None:
        self._udp_status_badge.set_status("LISTEN", "LISTEN")
        self._udp_status.setText(f"Port {port}")
        self._udp_listen_btn.setText(self._lang_mgr.tr_key("connections.stop_listener"))
        self._set_button_variant(self._udp_listen_btn, "danger")
        self._udp_log.append(f"[{get_timestamp()}] UDP listener started on port {port}")
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def _on_udp_stopped(self) -> None:
        self._udp_status_badge.set_status("STOPPED", "STOPPED")
        self._udp_status.setText(self._lang_mgr.tr_key("connections.status_stopped"))
        self._udp_listen_btn.setText(self._lang_mgr.tr_key("connections.start_listener"))
        self._set_button_variant(self._udp_listen_btn, "primary")
        self._udp_log.append(f"[{get_timestamp()}] UDP listener stopped")
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def _on_udp_received(self, sender: str, msg: str) -> None:
        self._udp_log.append(f"[{get_timestamp()}] From {sender}: {msg}")

    def _on_udp_error(self, error: str) -> None:
        self._udp_status_badge.set_status("ERROR", "ERROR")
        self._udp_log.append(f"[{get_timestamp()}] ERROR: {error}")
        self.show_toast.emit(error, "error")

    def _udp_send(self) -> None:
        ip = self._udp_target_ip.text().strip()
        port = self._udp_target_port.value()
        msg = self._udp_msg_input.text().strip()
        ip_ver = self._ip_ver_value(self._udp_ip_ver)

        if not validate_ip_or_hostname(ip):
            self.show_toast.emit("Invalid target IPv4, IPv6, or hostname", "error")
            return
        if not msg:
            return

        if self._udp_manager.send_message(ip, port, msg, ip_version=ip_ver):
            self._udp_log.append(
                f"[{get_timestamp()}] To {format_ip_port(ip, port)}: {msg}"
            )
            self._udp_msg_input.clear()

    # ─── Chat Logic ──────────────────────────────────────────────

    def _toggle_chat_server(self) -> None:
        if self._chat_server.isRunning():
            self._chat_server.stop()
        else:
            port = self._chat_port.value()
            ip_ver = self._ip_ver_value(self._chat_ip_ver)
            self._chat_server.configure(port=port, ip_version=ip_ver)
            self._chat_server.start()

    def _toggle_chat_client(self) -> None:
        if self._chat_client.is_connected:
            self._chat_client.disconnect_chat()
        else:
            ip = self._chat_server_ip.text().strip()
            port = self._chat_port.value()
            username = self._chat_username.text().strip() or "User"
            ip_ver = self._ip_ver_value(self._chat_ip_ver)
            if not validate_ip_or_hostname(ip):
                self.show_toast.emit("Invalid server IPv4, IPv6, or hostname", "error")
                return
            if self._chat_client.isRunning():
                self._chat_client.wait(2000)
            self._chat_client.configure(ip, port, username, ip_version=ip_ver)
            self._chat_client.start()

    def _on_chat_server_started(self, port: int) -> None:
        ips = get_local_ips()
        v4_ep = format_ip_port(ips["ipv4"], port)
        v6_ep = format_ip_port(ips["ipv6"], port) if ips.get("ipv6") else ""
        t = self._theme_mgr.tokens
        self._chat_status_badge.set_status("RUNNING", "RUNNING")
        self._chat_status.setText(self._lang_mgr.tr_key("connections.status_hosting", info=v4_ep))
        self._chat_server_btn.setText(self._lang_mgr.tr_key("connections.chat_stop_host"))
        self._set_button_variant(self._chat_server_btn, "danger")
        self._chat_input.setEnabled(not self._chat_warning_label.isVisible())
        self._chat_send_btn.setEnabled(not self._chat_warning_label.isVisible())
        if hasattr(self, "_chat_attach_btn"):
            self._chat_attach_btn.setEnabled(not self._chat_warning_label.isVisible())
        ep_msg = f"{v4_ep}" + (f" or {v6_ep}" if v6_ep else "")
        self._chat_display.append(
            f"<b style='color:{t.success}'>System:</b> Chat server started. Others can connect to {ep_msg}"
        )
        self._update_chat_file_target_hint()
        self._update_nav_badges()

    def disconnect_blocked_device(self, ip_address: str) -> None:
        """Immediately kick active TCP/Chat sessions from a newly blocked device IP."""
        kicked_tcp = self._tcp_server.disconnect_ip(ip_address) if self._tcp_server.isRunning() else 0
        kicked_chat = self._chat_server.disconnect_ip(ip_address) if self._chat_server.isRunning() else 0
        total = kicked_tcp + kicked_chat
        if total > 0:
            self.show_toast.emit(
                f"Disconnected {total} active session(s) from blocked device {ip_address} "
                f"(TCP: {kicked_tcp}, Chat: {kicked_chat})",
                "info",
            )

    def _on_chat_server_stopped(self) -> None:
        if not self._chat_client.is_connected:
            self._chat_status_badge.set_status("IDLE", "IDLE")
            self._chat_status.setText("")
            self._chat_input.setEnabled(False)
            self._chat_send_btn.setEnabled(False)
            if hasattr(self, "_chat_attach_btn"):
                self._chat_attach_btn.setEnabled(False)
        self._chat_server_btn.setText(self._lang_mgr.tr_key("connections.chat_host_btn"))
        self._set_button_variant(self._chat_server_btn, "primary")
        self._update_chat_file_target_hint()
        self._update_nav_badges()

    def _on_chat_user_joined(self, username: str, ip: str) -> None:
        t = self._theme_mgr.tokens
        self._chat_display.append(
            f"<b style='color:{t.info}'>{html.escape(username)}</b> ({html.escape(ip)}) has joined"
        )

    def _on_chat_user_left(self, username: str, ip: str) -> None:
        t = self._theme_mgr.tokens
        self._chat_display.append(
            f"<b style='color:{t.text_secondary}'>{html.escape(username)}</b> ({html.escape(ip)}) has left"
        )

    def _on_chat_save_history_toggled(self, enabled: bool) -> None:
        self._chat_server.set_save_history(enabled)
        if self.db:
            try:
                from database.repository import SettingsRepository

                SettingsRepository(self.db).set(
                    "chat_save_history", "true" if enabled else "false", "notifications"
                )
            except Exception as e:
                logger.debug("Failed to persist chat_save_history setting: %s", e)

    def _update_chat_users(self, users: list) -> None:
        """Update online chat user list widget."""
        if not hasattr(self, "_chat_users_list"):
            return
        self._chat_users_list.clear()
        for u in users or []:
            uname = u.get("username", "Unknown")
            ip = u.get("ip", "")
            status = u.get("status", "ONLINE")
            label = f"[{status}] {uname} ({ip})" if ip else f"[{status}] {uname}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, uname)
            item.setData(Qt.ItemDataRole.UserRole + 1, str(ip).strip())
            self._chat_users_list.addItem(item)
        cnt = len(users or [])
        self._chat_users_hdr.setText(self._lang_mgr.tr_key("connections.chat_online_users", count=cnt))
        self._chat_users_stack.setCurrentWidget(
            self._chat_users_list if cnt > 0 else self._chat_users_empty
        )
        self._update_chat_file_target_hint()

    def set_current_user(self, member) -> None:
        """Bind current signed-in member for actor tracking, RBAC socket enforcement, and chat moderation."""
        if member is None:
            self._current_actor_name = ""
            self._current_actor_id = None
            self._tcp_client.set_actor(None, "")
            self._udp_manager.set_actor(None, "")
            return
        self._current_actor_name = getattr(member, "username", "") or ""
        self._current_actor_id = getattr(member, "id", None)
        self._tcp_client.set_actor(self._current_actor_id, self._current_actor_name)
        self._udp_manager.set_actor(self._current_actor_id, self._current_actor_name)
        if hasattr(self, "_file_sender_user") and self._current_actor_name:
            self._file_sender_user.setText(self._current_actor_name)
        is_mod = getattr(member, "role_id", 2) == 1
        for btn in (
            getattr(self, "_chat_mute_btn", None),
            getattr(self, "_chat_block_btn", None),
            getattr(self, "_chat_delete_btn", None),
            getattr(self, "_chat_filter_btn", None),
        ):
            if btn is not None:
                btn.setVisible(is_mod)

    def _selected_chat_username(self) -> Optional[str]:
        item = self._chat_users_list.currentItem() if hasattr(self, "_chat_users_list") else None
        if item is None:
            return None
        uname = item.data(Qt.ItemDataRole.UserRole)
        return str(uname).strip() if uname else None

    def _moderate_selected_chat_user(self, action: str) -> None:
        """Mute, block, or delete the selected online chat user for inappropriate speech."""
        if not hasattr(self, "_chat_mod_service") or self._chat_mod_service is None:
            self.show_toast.emit("Moderation service unavailable without database.", "warning")
            return
        target = self._selected_chat_username()
        if not target:
            self.show_toast.emit("Select an online user from the list first.", "warning")
            return

        verb = {"MUTE": "Mute", "BLOCK": "Block", "DELETE": "Delete"}.get(action, action)
        dlg = ConfirmationDialog(
            f"{verb} User for Inappropriate Speech",
            f"Apply '{action}' to '{target}' for inappropriate speech in LAN Chat?",
            confirm_label=verb,
            danger=(action in ("BLOCK", "DELETE")),
            parent=self,
        )
        if dlg.exec():
            ok, msg = self._chat_mod_service.moderate_inappropriate_speech(
                actor_name=self._current_actor_name,
                target_username=target,
                action=action,
                reason="Inappropriate speech in LAN Chat",
                actor_member_id=self._current_actor_id,
                chat_server=self._chat_server,
            )
            self.show_toast.emit(msg, "success" if ok else "error")

    def _open_speech_filter_dialog(self) -> None:
        """Configure forbidden keywords and automatic speech moderation policy."""
        if not hasattr(self, "_chat_mod_service") or self._chat_mod_service is None:
            return
        tr_k = self._lang_mgr.tr_key
        dlg = QDialog(self)
        dlg.setWindowTitle(tr_k("connections.filter_dlg_title"))
        dlg.setMinimumWidth(440)
        d_layout = QVBoxLayout(dlg)
        form = QFormLayout()

        words_edit = QTextEdit(", ".join(self._chat_mod_service.get_forbidden_words()))
        words_edit.setMaximumHeight(90)
        form.addRow(tr_k("connections.filter_words_lbl"), words_edit)

        action_combo = QComboBox()
        action_combo.addItems(["WARN", "MUTE", "BLOCK"])
        cur_act = self._chat_mod_service.get_auto_mod_action()
        idx = action_combo.findText(cur_act)
        if idx >= 0:
            action_combo.setCurrentIndex(idx)
        form.addRow(tr_k("connections.filter_action_lbl"), action_combo)
        d_layout.addLayout(form)

        row = QHBoxLayout()
        row.addStretch()
        cancel_btn = QPushButton(tr_k("common.cancel"))
        cancel_btn.clicked.connect(dlg.reject)
        row.addWidget(cancel_btn)
        save_btn = QPushButton(tr_k("connections.filter_save_btn"))
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(dlg.accept)
        row.addWidget(save_btn)
        d_layout.addLayout(row)

        if dlg.exec():
            raw = words_edit.toPlainText()
            words = [w.strip() for w in raw.split(",") if w.strip()]
            ok1, msg1 = self._chat_mod_service.set_forbidden_words(
                self._current_actor_name, words, actor_member_id=self._current_actor_id
            )
            ok2, msg2 = self._chat_mod_service.set_auto_mod_action(
                self._current_actor_name,
                action_combo.currentText(),
                actor_member_id=self._current_actor_id,
            )
            self.show_toast.emit(
                msg1 if ok1 and ok2 else (msg1 if not ok1 else msg2),
                "success" if (ok1 and ok2) else "error",
            )

    def eventFilter(self, obj, event) -> bool:
        """Accept local file drag-and-drop directly onto the LAN Chat transcript."""
        if hasattr(self, "_chat_display") and obj is self._chat_display:
            if event.type() == QEvent.Type.DragEnter:
                mime = event.mimeData()
                if mime and mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()):
                    event.acceptProposedAction()
                    return True
            elif event.type() == QEvent.Type.Drop:
                mime = event.mimeData()
                if mime and mime.hasUrls():
                    paths = [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and os.path.isfile(u.toLocalFile())]
                    if paths:
                        event.acceptProposedAction()
                        self._send_chat_files(paths)
                        return True
        return super().eventFilter(obj, event)

    def _resolve_chat_file_target_ip(self) -> str:
        """Pick best peer IP for sending a file from LAN Chat (selected user -> host -> single peer)."""
        item = self._chat_users_list.currentItem() if hasattr(self, "_chat_users_list") else None
        if item is not None:
            peer_ip = str(item.data(Qt.ItemDataRole.UserRole + 1) or "").strip()
            if peer_ip and validate_ip_or_hostname(peer_ip):
                return peer_ip
        if self._chat_client.is_connected:
            srv_ip = self._chat_server_ip.text().strip()
            if srv_ip and validate_ip_or_hostname(srv_ip):
                return srv_ip
        if hasattr(self, "_chat_users_list") and self._chat_users_list.count() == 1:
            only_ip = str(self._chat_users_list.item(0).data(Qt.ItemDataRole.UserRole + 1) or "").strip()
            if only_ip and validate_ip_or_hostname(only_ip):
                return only_ip
        fallback = self._file_target_ip.text().strip() if hasattr(self, "_file_target_ip") else ""
        if fallback and validate_ip_or_hostname(fallback):
            return fallback
        return ""

    def _update_chat_file_target_hint(self) -> None:
        """Update the target hint label above LAN Chat transcript."""
        if not hasattr(self, "_chat_file_target_lbl"):
            return
        ip = self._resolve_chat_file_target_ip()
        port = self._file_target_port.value() if hasattr(self, "_file_target_port") else 5003
        if ip:
            self._chat_file_target_lbl.setText(
                self._lang_mgr.tr_key("connections.chat_target_fmt", target=format_ip_port(ip, port))
            )
        else:
            self._chat_file_target_lbl.setText(self._lang_mgr.tr_key("connections.chat_target_select"))

    def _open_received_files_folder(self) -> None:
        """Open the local directory where FileTransferServer saves received files."""
        save_dir = getattr(self._file_server, "_save_dir", "") or os.getcwd()
        os.makedirs(save_dir, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(save_dir)))

    def _attach_and_send_chat_file(self) -> None:
        """Open file picker from LAN Chat and send selected file(s) inline."""
        paths, _ = QFileDialog.getOpenFileNames(
            self, self._lang_mgr.tr_key("connections.chat_attach_dlg")
        )
        if paths:
            self._send_chat_files(paths)

    def _on_chat_link_clicked(self, url: QUrl) -> None:
        """Open a received or sent local file directly when clicked inside a chat file card."""
        if url.isLocalFile():
            local_path = url.toLocalFile()
            if os.path.exists(local_path):
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(local_path)))
            else:
                self.show_toast.emit(f"File not found: {local_path}", "warning")

    def _collect_all_chat_peer_ips(self) -> list[str]:
        """Collect unique valid peer IP addresses from Online Users list."""
        ips: list[str] = []
        if hasattr(self, "_chat_users_list"):
            for i in range(self._chat_users_list.count()):
                raw_ip = str(self._chat_users_list.item(i).data(Qt.ItemDataRole.UserRole + 1) or "").strip()
                if raw_ip and raw_ip not in ips and validate_ip_or_hostname(raw_ip):
                    ips.append(raw_ip)
        return ips

    def _send_chat_files(self, paths: list[str]) -> None:
        """Queue and send file(s) directly from LAN Chat (1-to-1 or broadcast to all peers)."""
        if not (self._chat_server.isRunning() or self._chat_client.is_connected):
            self.show_toast.emit("Host or join a LAN Chat room first to send files.", "warning")
            return
        if self._chat_warning_label.isVisible():
            self.show_toast.emit("Cannot send files while muted or restricted.", "warning")
            return

        send_all = hasattr(self, "_chat_send_all_chk") and self._chat_send_all_chk.isChecked()
        target_ips: list[str] = []
        if send_all:
            target_ips = self._collect_all_chat_peer_ips()
        if not target_ips:
            single = self._resolve_chat_file_target_ip()
            if single:
                target_ips = [single]

        if not target_ips:
            self.show_toast.emit(
                "Select an online user from the list (or enter Host IP) to send files.",
                "warning",
            )
            return
        valid = [p for p in paths if p and os.path.isfile(p)]
        if not valid:
            self.show_toast.emit("No valid files selected.", "error")
            return

        # Sync primary destination & sender identity into File Transfer controls
        self._file_target_ip.setText(target_ips[0])
        sender_name = self._chat_username.text().strip() or self._current_actor_name or "User"
        self._file_sender_user.setText(sender_name)
        self._file_ip_ver.setCurrentIndex(self._chat_ip_ver.currentIndex())

        for t_ip in target_ips:
            for p in valid:
                self._chat_file_origin_paths.add(p)
                if len(target_ips) == 1:
                    if p not in self._file_queue:
                        self._file_queue.append(p)
                else:
                    job = (t_ip, p)
                    if job not in self._file_queue_jobs:
                        self._file_queue_jobs.append(job)

        queued_total = len(self._file_queue) + len(self._file_queue_jobs)
        self._file_path_input.setText(
            "; ".join(os.path.basename(p) for p in valid)
            if len(valid) > 1
            else valid[0]
        )
        self._update_chat_file_target_hint()
        self._refresh_transfer_table()
        if self._file_client.isRunning():
            self.show_toast.emit(f"Queued {queued_total} transfer job(s) in chat.", "info")
        else:
            self._start_next_queued_transfer()

    def _format_chat_message_html(
        self, username: str, msg: str, timestamp: str, accent_color: str
    ) -> str:
        """Render normal text or inline Zalo/Telegram-style [FILE] card inside chat."""
        t = self._theme_mgr.tokens
        safe_ts = html.escape(str(timestamp))
        safe_user = html.escape(str(username))
        if msg.startswith("[FILE] "):
            summary = html.escape(msg[7:].strip())
            return (
                f"<div style='margin:4px 0;'>"
                f"<b style='color:{accent_color}'>[{safe_ts}] {safe_user}:</b>"
                f"<table cellspacing='0' cellpadding='8' style='margin-top:3px; "
                f"background-color:{t.elevated_surface}; border:1px solid {t.primary};'>"
                f"<tr><td><b style='color:{t.primary}'>FILE</b> &nbsp; "
                f"<span style='color:{t.text_primary}'>{summary}</span></td></tr>"
                f"</table></div>"
            )
        return (
            f"<b style='color:{accent_color}'>[{safe_ts}] "
            f"{safe_user}:</b> {html.escape(str(msg))}"
        )

    def _append_chat_file_card(
        self,
        title: str,
        filename: str,
        detail: str,
        badge_color: str,
        local_path: str = "",
    ) -> None:
        """Append a styled inline file transfer card (clickable when local_path exists) inside LAN Chat."""
        if not hasattr(self, "_chat_display"):
            return
        t = self._theme_mgr.tokens
        ts_short = get_timestamp().split(" ")[1]
        link_html = ""
        if local_path and os.path.exists(local_path):
            file_url = html.escape(QUrl.fromLocalFile(os.path.abspath(local_path)).toString())
            link_html = f" &nbsp; <a href='{file_url}' style='color:{t.primary}; font-weight:600;'>[Open File]</a>"
        self._chat_display.append(
            f"<div style='margin:4px 0;'>"
            f"<table cellspacing='0' cellpadding='8' style='background-color:{t.elevated_surface}; "
            f"border:1px solid {badge_color};'>"
            f"<tr><td>"
            f"<b style='color:{badge_color}'>[{html.escape(ts_short)}] {html.escape(title)}</b><br/>"
            f"<b style='color:{t.text_primary}'>{html.escape(filename)}</b>"
            f" &nbsp;<span style='color:{t.text_secondary}'>{html.escape(detail)}</span>"
            f"{link_html}"
            f"</td></tr></table></div>"
        )

    def _announce_chat_file_event(self, text: str) -> None:
        """Send a [FILE] announcement through the active LAN Chat channel."""
        username = self._chat_username.text().strip() or self._current_actor_name or "User"
        if self._chat_server.isRunning():
            self._chat_server.broadcast_message(username, text)
        elif self._chat_client.is_connected:
            self._chat_client.send_chat_message(text)

    def _on_chat_message_server(
        self, username: str, msg: str, ip: str, timestamp: str
    ) -> None:
        t = self._theme_mgr.tokens
        self._chat_display.append(
            self._format_chat_message_html(username, msg, timestamp, t.primary)
        )
        if self._group_stack.currentWidget() is not self._chat_tab and username != "System":
            self._chat_unread_count += 1
            self._update_nav_badges()
            self.show_toast.emit(f"New message from {username}: {msg[:40]}", "info")

    def _on_chat_client_connected(self) -> None:
        t = self._theme_mgr.tokens
        self._chat_status_badge.set_status("CONNECTED", "CONNECTED")
        self._chat_status.setText(self._lang_mgr.tr_key("connections.status_connected"))
        self._chat_connect_btn.setText(self._lang_mgr.tr_key("connections.chat_leave_btn"))
        self._set_button_variant(self._chat_connect_btn, "danger")
        allowed = not self._chat_warning_label.isVisible()
        self._chat_input.setEnabled(allowed)
        self._chat_send_btn.setEnabled(allowed)
        if hasattr(self, "_chat_attach_btn"):
            self._chat_attach_btn.setEnabled(allowed)
        self._chat_display.append(
            f"<b style='color:{t.success}'>System:</b> Connected to chat."
        )
        self._update_chat_file_target_hint()
        self._update_nav_badges()

    def _on_chat_client_disconnected(self) -> None:
        t = self._theme_mgr.tokens
        if not self._chat_server.isRunning():
            self._chat_status_badge.set_status("IDLE", "IDLE")
            self._chat_status.setText("")
            self._chat_input.setEnabled(False)
            self._chat_send_btn.setEnabled(False)
            if hasattr(self, "_chat_attach_btn"):
                self._chat_attach_btn.setEnabled(False)
        self._chat_connect_btn.setText(self._lang_mgr.tr_key("connections.chat_join_btn"))
        self._set_button_variant(self._chat_connect_btn, "secondary")
        self._update_chat_users([])
        self._chat_display.append(
            f"<b style='color:{t.text_secondary}'>System:</b> Disconnected from chat."
        )
        self._update_chat_file_target_hint()
        self._update_nav_badges()

    def _on_chat_message_client(self, username: str, msg: str, timestamp: str) -> None:
        t = self._theme_mgr.tokens
        self._chat_display.append(
            self._format_chat_message_html(username, msg, timestamp, t.primary)
        )
        if self.db and self._chat_save_history_chk.isChecked():
            try:
                from database.models import ChatMessage
                from database.repository import ChatRepository

                ChatRepository(self.db).add(
                    ChatMessage(
                        username=username,
                        message=msg,
                        ip_address="",
                        timestamp=timestamp,
                        is_sent=False,
                    )
                )
            except Exception as e:
                logger.debug("Failed to persist received chat message: %s", e)
        if self._group_stack.currentWidget() is not self._chat_tab and username != "System":
            self._chat_unread_count += 1
            self._update_nav_badges()
            self.show_toast.emit(f"New message from {username}: {msg[:40]}", "info")

    def _on_chat_error(self, error: str) -> None:
        t = self._theme_mgr.tokens
        self._chat_display.append(
            f"<b style='color:{t.danger}'>Error:</b> {html.escape(error)}"
        )

    def _send_chat(self) -> None:
        msg = self._chat_input.text().strip()
        if not msg:
            return

        username = self._chat_username.text().strip() or "User"
        sent_ok = False
        ts_short = get_timestamp().split(" ")[1]
        if self._chat_server.isRunning():
            self._chat_server.broadcast_message(username, msg)
            sent_ok = True
        elif self._chat_client.is_connected:
            sent_ok = self._chat_client.send_chat_message(msg)

        if sent_ok:
            t = self._theme_mgr.tokens
            self._chat_display.append(
                self._format_chat_message_html(f"{username} (You)", msg, ts_short, t.success)
            )
            if self.db and self._chat_save_history_chk.isChecked():
                try:
                    from database.models import ChatMessage
                    from database.repository import ChatRepository

                    ChatRepository(self.db).add(
                        ChatMessage(
                            username=username,
                            message=msg,
                            ip_address="",
                            timestamp=ts_short,
                            is_sent=True,
                        )
                    )
                except Exception as e:
                    logger.debug("Failed to persist sent chat message: %s", e)
            self._chat_input.clear()

    def set_chat_restricted(self, restricted: bool, reason: str = "") -> None:
        """Update chat widget state according to moderation status."""
        if restricted:
            self._chat_input.setEnabled(False)
            self._chat_send_btn.setEnabled(False)
            if hasattr(self, "_chat_attach_btn"):
                self._chat_attach_btn.setEnabled(False)
            self._chat_warning_label.setText(
                self._lang_mgr.tr_key(
                    "connections.chat_restricted_fmt",
                    reason=reason or self._lang_mgr.tr_key("connections.chat_warning"),
                )
            )
            self._chat_warning_label.setVisible(True)
        else:
            if self._chat_server.isRunning() or self._chat_client.is_connected:
                self._chat_input.setEnabled(True)
                self._chat_send_btn.setEnabled(True)
                if hasattr(self, "_chat_attach_btn"):
                    self._chat_attach_btn.setEnabled(True)
            self._chat_warning_label.setVisible(False)

    def _on_chat_policy_updated(self, allow_chat: bool, message: str) -> None:
        self.set_chat_restricted(not allow_chat, message)
        t = self._theme_mgr.tokens
        if not allow_chat:
            self._chat_display.append(
                f"<b style='color:{t.warning}'>Policy Alert:</b> "
                f"{html.escape(message or 'Your chat access has been restricted by an administrator.')}"
            )
        else:
            self._chat_display.append(
                f"<b style='color:{t.success}'>Policy Alert:</b> Your chat access has been restored."
            )

    def _on_server_user_restricted(self, username: str, reason: str) -> None:
        t = self._theme_mgr.tokens
        self._chat_display.append(
            f"<b style='color:{t.danger}'>[Moderation]:</b> Restricted "
            f"{html.escape(username)}: {html.escape(reason)}"
        )

    # ─── File Transfer Logic ─────────────────────────────────────

    def _toggle_file_server(self) -> None:
        if self._file_server.isRunning():
            self._file_server.stop()
        else:
            port = self._file_recv_port.value()
            ip_ver = self._ip_ver_value(self._file_ip_ver)
            self._file_server.configure(port=port, ip_version=ip_ver)
            self._file_server.start()

    def _on_file_server_ready(self, port: int) -> None:
        ips = get_local_ips()
        self._file_recv_status_badge.set_status("LISTEN", "LISTEN")
        self._file_recv_status.setText(format_ip_port(ips["ipv4"], port))
        self._file_recv_btn.setText(self._lang_mgr.tr_key("connections.file_recv_stop"))
        self._set_button_variant(self._file_recv_btn, "danger")
        self._file_log.append(f"[{get_timestamp()}] File receiver ready on port {port}")
        self._update_nav_badges()

    def _on_file_server_stopped(self) -> None:
        self._file_recv_status_badge.set_status("STOPPED", "STOPPED")
        self._file_recv_status.setText(self._lang_mgr.tr_key("connections.status_not_listening"))
        self._file_recv_btn.setText(self._lang_mgr.tr_key("connections.file_recv_start"))
        self._set_button_variant(self._file_recv_btn, "primary")
        self._file_recv_progress.setVisible(False)
        self._update_nav_badges()

    def _on_file_recv_started(self, filename: str, size: int, sender: str) -> None:
        self._active_transfers += 1
        self._file_recv_progress.setVisible(True)
        self._file_recv_progress.setMaximum(max(1, size))
        self._file_recv_progress.setValue(0)
        if hasattr(self, "_chat_file_bar_wrap"):
            self._chat_file_status_lbl.setText(
                self._lang_mgr.tr_key("connections.file_receiving_fmt", name=filename)
            )
            self._chat_file_progress.setMaximum(max(1, size))
            self._chat_file_progress.setValue(0)
            self._chat_file_cancel_btn.setVisible(False)
            self._chat_file_bar_wrap.setVisible(True)
        self._file_log.append(
            f"[{get_timestamp()}] Receiving: {filename} ({format_bytes(size)}) from {sender}"
        )
        self._update_nav_badges()

    def _on_file_recv_progress(self, received: int, total: int) -> None:
        self._file_recv_progress.setMaximum(max(1, total))
        self._file_recv_progress.setValue(received)
        if hasattr(self, "_chat_file_progress"):
            self._chat_file_progress.setMaximum(max(1, total))
            self._chat_file_progress.setValue(received)

    def _on_file_recv_complete(self, filename: str, path: str) -> None:
        self._active_transfers = max(0, self._active_transfers - 1)
        self._file_recv_progress.setVisible(False)
        if hasattr(self, "_chat_file_bar_wrap"):
            self._chat_file_bar_wrap.setVisible(False)
        self._file_log.append(
            f"[{get_timestamp()}] File received & SHA-256 verified: {filename} -> {path}"
        )
        sz = os.path.getsize(path) if os.path.isfile(path) else 0
        self._append_chat_file_card(
            "Received File (SHA-256 Verified)",
            filename,
            f"({format_bytes(sz)}) — Saved to {os.path.basename(os.path.dirname(path))}",
            self._theme_mgr.tokens.info,
            local_path=path,
        )
        if self._group_stack.currentWidget() is not self._chat_tab:
            self._chat_unread_count += 1
        self.show_toast.emit(f"File received: {filename}", "success")
        self._refresh_transfer_table()
        self._update_nav_badges()

    def _browse_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, self._lang_mgr.tr_key("connections.file_select_dlg")
        )
        if paths:
            for p in paths:
                if p not in self._file_queue:
                    self._file_queue.append(p)
            self._file_path_input.setText(
                "; ".join(os.path.basename(p) for p in self._file_queue)
                if len(self._file_queue) > 1
                else paths[0]
            )
            self._refresh_transfer_table()
            self._update_nav_badges()

    def _start_next_queued_transfer(self) -> None:
        """Pop next file (single or multi-peer broadcast job) from queue and send it."""
        if self._file_client.isRunning():
            return
        if self._file_queue_jobs:
            ip, path = self._file_queue_jobs.popleft()
        elif self._file_queue:
            ip = self._file_target_ip.text().strip()
            path = self._file_queue.popleft()
        else:
            return
        port = self._file_target_port.value()
        sender_username = self._file_sender_user.text().strip()
        ip_ver = self._ip_ver_value(self._file_ip_ver)

        self._current_send_file = path
        self._current_send_target = ip
        if not os.path.isfile(path):
            self.show_toast.emit(f"Missing queued file: {path}", "error")
            self._refresh_transfer_table()
            self._update_nav_badges()
            return

        if (
            hasattr(self, "_policy_service")
            and self._policy_service
            and hasattr(self, "_member_service")
            and self._member_service
        ):
            member = self._member_service.get_member_by_username(sender_username)
            if member:
                file_size = os.path.getsize(path)
                allowed, pol_err = self._policy_service.validate_file_send(
                    member.id, file_size
                )
                if not allowed:
                    self.show_toast.emit(f"Policy restriction: {pol_err}", "warning")
                    self._file_log.append(
                        f"[{get_timestamp()}] Policy blocked file send: {pol_err}"
                    )
                    self._refresh_transfer_table()
                    self._update_nav_badges()
                    return

        self._file_client.configure(
            ip, port, path, sender_username=sender_username, ip_version=ip_ver
        )
        self._file_pause_btn.setEnabled(True)
        self._file_pause_btn.setText(self._lang_mgr.tr_key("connections.file_pause"))
        self._file_cancel_btn.setEnabled(True)
        self._file_client.start()
        self._refresh_transfer_table()
        self._update_nav_badges()

    def _send_file(self) -> None:
        ip = self._file_target_ip.text().strip()
        if not validate_ip_or_hostname(ip):
            self.show_toast.emit("Invalid target IPv4, IPv6, or hostname", "error")
            return

        path_txt = self._file_path_input.text().strip()
        if not self._file_queue and path_txt and os.path.isfile(path_txt):
            self._file_queue.append(path_txt)

        if not self._file_queue:
            self.show_toast.emit("Please select one or more valid files", "error")
            return

        if self._file_client.isRunning():
            self.show_toast.emit(
                f"Queued {len(self._file_queue)} file(s) behind active transfer", "info"
            )
            self._refresh_transfer_table()
            self._update_nav_badges()
            return

        self._start_next_queued_transfer()

    def _toggle_pause_transfer(self) -> None:
        if not self._file_client.isRunning():
            return
        if self._file_client.is_paused:
            self._file_client.resume()
            self._file_pause_btn.setText(self._lang_mgr.tr_key("connections.file_pause"))
            self._file_log.append(f"[{get_timestamp()}] Resumed transfer")
        else:
            self._file_client.pause()
            self._file_pause_btn.setText(self._lang_mgr.tr_key("connections.file_resume"))
            self._file_log.append(f"[{get_timestamp()}] Paused transfer")

    def _cancel_transfer(self) -> None:
        self._file_queue.clear()
        self._file_queue_jobs.clear()
        if self._file_client.isRunning():
            self._file_client.cancel()
        self._file_pause_btn.setEnabled(False)
        self._file_cancel_btn.setEnabled(False)
        self._refresh_transfer_table()
        self._update_nav_badges()

    def _refresh_transfer_table(self) -> None:
        """Populate transfer table with active queue + persisted DB history."""
        if not hasattr(self, "_transfer_table"):
            return
        self._transfer_table.setRowCount(0)
        for t_ip, q_path in list(self._file_queue_jobs):
            r = self._transfer_table.rowCount()
            self._transfer_table.insertRow(r)
            size_b = os.path.getsize(q_path) if os.path.isfile(q_path) else 0
            self._transfer_table.setItem(r, 0, QTableWidgetItem(os.path.basename(q_path)))
            self._transfer_table.setItem(r, 1, QTableWidgetItem("SEND"))
            self._transfer_table.setItem(r, 2, QTableWidgetItem(format_bytes(size_b)))
            self._transfer_table.setItem(r, 3, QTableWidgetItem(t_ip or "-"))
            self._transfer_table.setCellWidget(r, 4, StatusBadge("QUEUED", "TIME_WAIT"))

        for q_path in list(self._file_queue):
            r = self._transfer_table.rowCount()
            self._transfer_table.insertRow(r)
            size_b = os.path.getsize(q_path) if os.path.isfile(q_path) else 0
            self._transfer_table.setItem(r, 0, QTableWidgetItem(os.path.basename(q_path)))
            self._transfer_table.setItem(r, 1, QTableWidgetItem("SEND"))
            self._transfer_table.setItem(r, 2, QTableWidgetItem(format_bytes(size_b)))
            self._transfer_table.setItem(
                r, 3, QTableWidgetItem(self._file_target_ip.text().strip() or "-")
            )
            self._transfer_table.setCellWidget(r, 4, StatusBadge("QUEUED", "TIME_WAIT"))

        if self.db:
            try:
                from database.repository import TransferRepository

                for item in TransferRepository(self.db).get_all(limit=30):
                    r = self._transfer_table.rowCount()
                    self._transfer_table.insertRow(r)
                    self._transfer_table.setItem(r, 0, QTableWidgetItem(item.filename))
                    self._transfer_table.setItem(r, 1, QTableWidgetItem(item.direction))
                    self._transfer_table.setItem(
                        r, 2, QTableWidgetItem(format_bytes(item.file_size))
                    )
                    self._transfer_table.setItem(
                        r, 3, QTableWidgetItem(item.peer_address or "-")
                    )
                    st = (item.status or "COMPLETED").upper()
                    self._transfer_table.setCellWidget(r, 4, StatusBadge(st, st))
            except Exception as e:
                logger.debug("Failed to load transfer history: %s", e)

        if hasattr(self, "_transfer_stack"):
            self._transfer_stack.setCurrentWidget(
                self._transfer_table
                if self._transfer_table.rowCount() > 0
                else self._transfer_empty
            )

    def _on_file_send_started(self, filename: str, size: int) -> None:
        self._active_transfers += 1
        self._file_send_progress.setVisible(True)
        self._file_send_progress.setMaximum(max(1, size))
        self._file_send_progress.setValue(0)
        if hasattr(self, "_chat_file_bar_wrap") and self._current_send_file in self._chat_file_origin_paths:
            self._chat_file_status_lbl.setText(
                self._lang_mgr.tr_key("connections.file_sending_fmt", name=filename, size=format_bytes(size))
            )
            self._chat_file_progress.setMaximum(max(1, size))
            self._chat_file_progress.setValue(0)
            self._chat_file_cancel_btn.setVisible(True)
            self._chat_file_bar_wrap.setVisible(True)
        self._file_log.append(
            f"[{get_timestamp()}] Sending: {filename} ({format_bytes(size)})"
        )
        self._update_nav_badges()

    def _on_file_send_progress(self, sent: int, total: int) -> None:
        self._file_send_progress.setMaximum(max(1, total))
        self._file_send_progress.setValue(sent)
        if hasattr(self, "_chat_file_progress") and self._current_send_file in self._chat_file_origin_paths:
            self._chat_file_progress.setMaximum(max(1, total))
            self._chat_file_progress.setValue(sent)

    def _on_file_send_complete(self, filename: str) -> None:
        self._active_transfers = max(0, self._active_transfers - 1)
        self._file_send_progress.setVisible(False)
        self._file_speed_label.setText("")
        self._file_pause_btn.setEnabled(False)
        self._file_pause_btn.setText(self._lang_mgr.tr_key("connections.file_pause"))
        self._file_cancel_btn.setEnabled(False)
        if hasattr(self, "_chat_file_bar_wrap"):
            self._chat_file_bar_wrap.setVisible(False)
        self._file_log.append(
            f"[{get_timestamp()}] File sent & SHA-256 verified: {filename}"
        )
        sz = (
            os.path.getsize(self._current_send_file)
            if self._current_send_file and os.path.isfile(self._current_send_file)
            else 0
        )
        if self._current_send_file in self._chat_file_origin_paths:
            self._chat_file_origin_paths.discard(self._current_send_file)
            size_txt = format_bytes(sz)
            dest_ip = self._current_send_target or self._file_target_ip.text().strip()
            self._append_chat_file_card(
                "Sent File (SHA-256 Verified)",
                filename,
                f"({size_txt}) -> {dest_ip}",
                self._theme_mgr.tokens.success,
                local_path=self._current_send_file,
            )
            self._announce_chat_file_event(
                f"[FILE] {filename} ({size_txt}) — SHA-256 Verified"
            )
        if self.db and self._current_send_file and os.path.isfile(self._current_send_file):
            try:
                from database.models import FileTransfer
                from database.repository import TransferRepository

                TransferRepository(self.db).add(
                    FileTransfer(
                        filename=filename,
                        file_size=sz,
                        direction="SEND",
                        peer_address=self._file_target_ip.text().strip(),
                        status="COMPLETED",
                        bytes_transferred=sz,
                    )
                )
            except Exception as e:
                logger.debug("Failed to persist sent file transfer: %s", e)
        self.show_toast.emit(f"File sent: {filename}", "success")
        self._refresh_transfer_table()
        self._update_nav_badges()
        if self._file_queue or self._file_queue_jobs:
            QTimer.singleShot(150, self._start_next_queued_transfer)

    def _on_file_speed(self, speed: float) -> None:
        self._file_speed_label.setText(
            self._lang_mgr.tr_key("connections.file_speed_fmt", speed=format_speed(speed))
        )

    def _on_file_error(self, error: str) -> None:
        self._active_transfers = max(0, self._active_transfers - 1)
        self._file_send_progress.setVisible(False)
        self._file_recv_progress.setVisible(False)
        self._file_pause_btn.setEnabled(False)
        self._file_cancel_btn.setEnabled(False)
        if hasattr(self, "_chat_file_bar_wrap"):
            self._chat_file_bar_wrap.setVisible(False)
        if self._current_send_file in self._chat_file_origin_paths:
            self._chat_file_origin_paths.discard(self._current_send_file)
            self._append_chat_file_card(
                "File Transfer Failed",
                os.path.basename(self._current_send_file),
                error,
                self._theme_mgr.tokens.danger,
            )
        self._file_log.append(f"[{get_timestamp()}] ERROR: {error}")
        self.show_toast.emit(error, "error")
        self._refresh_transfer_table()
        self._update_nav_badges()

    # ─── Retranslate / Refresh / Cleanup ─────────────────────────

    def retranslate(self, _lang: str = "") -> None:
        """Update visible titles, group nav labels, and sub-tab labels for EN/VI."""
        tr_k = self._lang_mgr.tr_key
        if hasattr(self, "_page_title_lbl"):
            self._page_title_lbl.setText(tr_k("connections.title"))
        if hasattr(self, "_page_subtitle_lbl"):
            self._page_subtitle_lbl.setText(tr_k("connections.subtitle"))
        if hasattr(self, "_group_nav"):
            self._group_nav.set_item_text(
                "network",
                tr_k("connections.group_network"),
                tr_k("connections.group_network_tip"),
            )
            self._group_nav.set_item_text(
                "chat",
                tr_k("connections.group_chat"),
                tr_k("connections.group_chat_tip"),
            )
            self._group_nav.set_item_text(
                "file",
                tr_k("connections.group_file"),
                tr_k("connections.group_file_tip"),
            )
        if hasattr(self, "_tabs"):
            self._tabs.setTabText(0, tr_k("connections.tab_active"))
            self._tabs.setTabText(1, tr_k("connections.tab_tcp_server"))
            self._tabs.setTabText(2, tr_k("connections.tab_tcp_client"))
            self._tabs.setTabText(3, tr_k("connections.tab_udp"))
            self._tabs.setTabToolTip(0, tr_k("connections.tab_active_tip"))
            self._tabs.setTabToolTip(1, tr_k("connections.tab_tcp_server_tip"))
            self._tabs.setTabToolTip(2, tr_k("connections.tab_tcp_client_tip"))
            self._tabs.setTabToolTip(3, tr_k("connections.tab_udp_tip"))
        if hasattr(self, "_host_all_btn"):
            self._host_all_btn.setToolTip(tr_k("connections.host_all_tip"))
        if hasattr(self, "_conn_filter") and self._conn_filter.count() > 0:
            self._conn_filter.setItemText(0, tr_k("common.all"))
        if hasattr(self, "_conn_search"):
            self._conn_search.setPlaceholderText(tr_k("connections.search_conn_ph"))
        if hasattr(self, "_managed_strip_lbl"):
            self._managed_strip_lbl.setText(tr_k("connections.managed_sessions"))
            self._managed_tcp_srv_btn.setText(tr_k("connections.stop_tcp_srv"))
            self._managed_tcp_cli_btn.setText(tr_k("connections.disc_tcp_cli"))
            self._managed_udp_btn.setText(tr_k("connections.stop_udp"))
        if hasattr(self, "_conn_table"):
            self._conn_table.setHorizontalHeaderLabels([
                tr_k("connections.col_local_addr"),
                tr_k("connections.col_local_port"),
                tr_k("connections.col_remote_addr"),
                tr_k("connections.col_remote_port"),
                tr_k("connections.col_protocol"),
                tr_k("connections.col_state"),
                "PID",
                tr_k("connections.col_process"),
                tr_k("connections.col_duration"),
            ])
        if hasattr(self, "_active_empty"):
            self._active_empty.set_content(
                tr_k("connections.active_empty_title"),
                tr_k("connections.active_empty_msg"),
                tr_k("connections.active_empty_action"),
            )
        for combo in (
            getattr(self, "_server_ip_ver", None),
            getattr(self, "_client_ip_ver", None),
            getattr(self, "_udp_ip_ver", None),
            getattr(self, "_chat_ip_ver", None),
            getattr(self, "_file_ip_ver", None),
        ):
            if combo is not None and combo.count() > 0:
                combo.setItemText(0, tr_k("common.auto_dual_stack"))
        if hasattr(self, "_srv_bind_lbl"):
            self._srv_bind_lbl.setText(tr_k("connections.bind_host"))
            self._server_bind_host.setPlaceholderText(tr_k("connections.all_ifaces_auto"))
            self._srv_port_lbl.setText(tr_k("common.port"))
            self._srv_ver_lbl.setText(tr_k("common.ip_ver"))
            if not self._tcp_server.is_running:
                self._server_status.setText(tr_k("connections.status_stopped"))
            self._start_server_btn.setText(
                tr_k("connections.stop_server" if self._tcp_server.is_running else "connections.start_server")
            )
            self._tcp_clients_hdr.setText(
                tr_k("connections.connected_clients", count=self._client_list.rowCount())
            )
            self._client_list.setHorizontalHeaderLabels([tr_k("connections.col_client_addr")])
            self._tcp_clients_empty.set_content(
                tr_k("connections.clients_empty_title"),
                tr_k("connections.clients_empty_msg"),
            )
            self._srv_msg_hdr.setText(tr_k("connections.server_msgs"))
            self._server_log.setPlaceholderText(tr_k("connections.server_log_ph"))
            self._server_msg_input.setPlaceholderText(tr_k("connections.server_msg_ph"))
            self._server_send_btn.setText(tr_k("connections.send"))
        if hasattr(self, "_cli_host_lbl"):
            self._cli_host_lbl.setText(tr_k("connections.remote_host"))
            self._client_ip.setPlaceholderText(tr_k("connections.host_ph_example"))
            self._cli_port_lbl.setText(tr_k("common.port"))
            self._cli_ver_lbl.setText(tr_k("common.ip_ver"))
            if not self._tcp_client.is_connected:
                self._client_status.setText(tr_k("connections.status_disconnected"))
            self._connect_btn.setText(
                tr_k("connections.disconnect" if self._tcp_client.is_connected else "connections.connect")
            )
            self._client_log.setPlaceholderText(tr_k("connections.client_log_ph"))
            self._client_msg_input.setPlaceholderText(tr_k("connections.client_msg_ph"))
        if hasattr(self, "_udp_bind_lbl"):
            self._udp_bind_lbl.setText(tr_k("connections.bind_addr"))
            self._udp_bind_host.setPlaceholderText(tr_k("connections.all_ifaces_auto"))
            self._udp_local_port_lbl.setText(tr_k("connections.local_port"))
            self._udp_ver_lbl.setText(tr_k("common.ip_ver"))
            if not self._udp_manager.is_running:
                self._udp_status.setText(tr_k("connections.status_stopped"))
            self._udp_listen_btn.setText(
                tr_k("connections.stop_listener" if self._udp_manager.is_running else "connections.start_listener")
            )
            self._udp_log_hdr.setText(tr_k("connections.udp_history"))
            self._udp_log.setPlaceholderText(tr_k("connections.udp_log_ph"))
            self._udp_send_hdr.setText(tr_k("connections.udp_send_hdr"))
            self._udp_remote_host_lbl.setText(tr_k("connections.remote_host"))
            self._udp_target_ip.setPlaceholderText(tr_k("connections.host_ph_example"))
            self._udp_remote_port_lbl.setText(tr_k("connections.remote_port"))
            self._udp_msg_input.setPlaceholderText(tr_k("connections.udp_msg_ph"))
            self._udp_send_btn.setText(tr_k("connections.udp_send_btn"))
        if hasattr(self, "_chat_user_lbl"):
            self._chat_user_lbl.setText(tr_k("connections.chat_username"))
            self._chat_username.setPlaceholderText(tr_k("connections.chat_username_ph"))
            self._chat_port_lbl.setText(tr_k("common.port"))
            self._chat_ver_lbl.setText(tr_k("common.ip_ver"))
            self._chat_save_history_chk.setText(tr_k("connections.chat_save_history"))
            self._chat_server_btn.setText(
                tr_k("connections.chat_stop_host" if self._chat_server.isRunning() else "connections.chat_host_btn")
            )
            self._chat_join_lbl.setText(tr_k("connections.chat_join_host"))
            self._chat_server_ip.setPlaceholderText(tr_k("connections.host_ph"))
            self._chat_connect_btn.setText(
                tr_k("connections.chat_leave_btn" if self._chat_client.isRunning() else "connections.chat_join_btn")
            )
            self._chat_users_hdr.setText(
                tr_k("connections.chat_online_users", count=self._chat_users_list.count())
            )
            self._chat_users_empty.set_content(
                tr_k("connections.chat_users_empty_title"),
                tr_k("connections.chat_users_empty_msg"),
            )
            self._chat_mod_lbl.setText(tr_k("connections.chat_mod_hdr"))
            self._chat_send_all_chk.setToolTip(tr_k("connections.chat_send_all_tip"))
            self._chat_queue_btn.setToolTip(tr_k("connections.chat_queue_tip"))
            self._chat_display.setPlaceholderText(tr_k("connections.chat_display_ph"))
            self._chat_file_cancel_btn.setText(tr_k("common.cancel"))
            self._chat_input.setPlaceholderText(tr_k("connections.chat_input_ph"))
            self._update_chat_file_target_hint()
        if hasattr(self, "_file_recv_hdr"):
            self._file_recv_hdr.setText(tr_k("connections.file_recv_hdr"))
            self._file_recv_port_lbl.setText(tr_k("common.port"))
            self._file_ver_lbl.setText(tr_k("common.ip_ver"))
            if not self._file_server.isRunning():
                self._file_recv_status.setText(tr_k("connections.status_not_listening"))
            self._file_recv_btn.setText(
                tr_k("connections.file_recv_stop" if self._file_server.isRunning() else "connections.file_recv_start")
            )
            self._file_send_hdr.setText(tr_k("connections.file_send_hdr"))
            self._file_target_lbl.setText(tr_k("connections.file_target_lbl"))
            self._file_target_ip.setPlaceholderText(tr_k("connections.host_ph"))
            self._file_target_port_lbl.setText(tr_k("common.port"))
            self._file_sender_lbl.setText(tr_k("connections.file_sender_lbl"))
            self._file_sender_user.setPlaceholderText(tr_k("connections.file_sender_ph"))
            self._file_path_input.setPlaceholderText(tr_k("connections.file_path_ph"))
            self._file_browse_btn.setText(tr_k("connections.file_browse"))
            self._transfer_table.setHorizontalHeaderLabels([
                tr_k("connections.file_col_name"),
                tr_k("connections.file_col_dir"),
                tr_k("connections.file_col_size"),
                tr_k("connections.file_col_peer"),
                tr_k("connections.file_col_status"),
            ])
            self._transfer_empty.set_content(
                tr_k("connections.file_empty_title"),
                tr_k("connections.file_empty_msg"),
                tr_k("connections.file_browse"),
            )
            self._file_log.setPlaceholderText(tr_k("connections.file_log_ph"))
        if hasattr(self, "_file_pause_btn") and self._file_client.is_paused:
            self._file_pause_btn.setText(tr_k("connections.file_resume"))
        if hasattr(self, "_active_count_lbl"):
            self._active_count_lbl.setText(
                tr_k("connections.conn_count_fmt", count=self._conn_table.rowCount())
            )
        if hasattr(self, "_chat_mute_btn"):
            self._chat_mute_btn.setText(tr_k("connections.chat_mute"))
            self._chat_block_btn.setText(tr_k("connections.chat_block"))
            self._chat_delete_btn.setText(tr_k("connections.chat_delete"))
            self._chat_filter_btn.setText(tr_k("connections.chat_filter"))
        if hasattr(self, "_chat_attach_btn"):
            self._chat_attach_btn.setText(tr_k("connections.chat_attach"))
            self._chat_attach_btn.setToolTip(tr_k("connections.chat_attach_tip"))
        if hasattr(self, "_chat_open_files_btn"):
            self._chat_open_files_btn.setText(tr_k("connections.chat_open_files"))
            self._chat_open_files_btn.setToolTip(tr_k("connections.chat_open_files_tip"))
        if hasattr(self, "_chat_queue_btn"):
            self._chat_queue_btn.setText(tr_k("connections.chat_view_transfers"))
        if hasattr(self, "_chat_send_all_chk"):
            self._chat_send_all_chk.setText(tr_k("connections.chat_send_all"))
        if hasattr(self, "_active_refresh_btn"):
            self._active_refresh_btn.setText(tr_k("connections.refresh"))
        if hasattr(self, "_chat_send_btn"):
            self._chat_send_btn.setText(tr_k("connections.send"))
        if hasattr(self, "_client_send_btn"):
            self._client_send_btn.setText(tr_k("connections.send"))
        if hasattr(self, "_file_send_btn"):
            self._file_send_btn.setText(tr_k("connections.file_send"))
        if hasattr(self, "_file_cancel_btn"):
            self._file_cancel_btn.setText(tr_k("common.cancel"))
        if hasattr(self, "_file_pause_btn") and not self._file_client.is_paused:
            self._file_pause_btn.setText(tr_k("connections.file_pause"))
        self._update_nav_badges()

    def refresh(self) -> None:
        """Refresh active connections and LAN metadata."""
        self._refresh_local_ip_chip()
        self._refresh_active()
        self._refresh_transfer_table()
        self._update_managed_sessions_bar()
        self._update_nav_badges()

    def cleanup(self) -> None:
        """Stop all network services cleanly and detach singleton manager signals."""
        for mgr, sig_name, slot in (
            (self._lang_mgr, "language_changed", self.retranslate),
            (self._theme_mgr, "theme_changed", self._on_theme_changed),
        ):
            try:
                getattr(mgr, sig_name).disconnect(slot)
            except (RuntimeError, TypeError):
                pass

        if self._tcp_server.is_running:
            self._tcp_server.stop()
            self._tcp_server.wait(2000)

        if self._tcp_client.is_connected:
            self._tcp_client.disconnect_from_server()
            self._tcp_client.wait(2000)

        if self._udp_manager.is_running:
            self._udp_manager.stop()
            self._udp_manager.wait(2000)

        if self._file_client.isRunning():
            self._file_client.cancel()
            self._file_client.wait(2000)

        if self._file_server.isRunning():
            self._file_server.stop()
            self._file_server.wait(2000)

        if self._chat_server.isRunning():
            self._chat_server.stop()
            self._chat_server.wait(2000)

        if self._chat_client.is_connected:
            self._chat_client.disconnect_chat()
            self._chat_client.wait(2000)
