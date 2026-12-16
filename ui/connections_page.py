"""Connections page with tabs for active connections, TCP, UDP, Chat, File Transfer."""
from typing import Optional
from collections import deque
import logging
import os
import time

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextEdit, QHeaderView, QComboBox,
    QSpinBox, QAbstractItemView, QFileDialog, QProgressBar,
    QScrollArea, QSplitter, QCheckBox, QListWidget, QListWidgetItem
)
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QBrush

from services.connection_service import ConnectionService
from services.monitoring_service import MonitoringService
from network.socket_manager import (
    TCPServer, TCPClient, UDPManager,
    FileTransferServer, FileTransferClient,
    LANChatServer, LANChatClient
)
from network.network_utils import get_local_ip, get_local_ips, format_ip_port
from utils.validators import validate_ip, validate_ip_or_hostname, validate_port
from utils.helpers import format_bytes, format_speed, get_timestamp

logger = logging.getLogger(__name__)


class ConnectionsPage(QWidget):
    """Connections management page with multiple tabs."""

    show_toast = Signal(str, str)

    def __init__(self, connection_service: ConnectionService,
                 monitoring_service: MonitoringService,
                 db=None, parent=None):
        super().__init__(parent)
        self._conn_service = connection_service
        self._mon_service = monitoring_service
        self.db = db

        self._conn_first_seen: dict[tuple, float] = {}
        self._file_queue: deque[str] = deque()
        self._current_send_file: str = ""
        self._active_transfers: int = 0
        self._current_actor_name: str = "admin"
        self._current_actor_id: Optional[int] = None

        # Network components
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
                from services.member_service import MemberService
                from services.chat_moderation_service import ChatModerationService
                from services.block_service import BlockManagementService
                from services.audit_service import AuditService
                from services.resource_policy_service import ResourcePolicyService

                self._audit_service = AuditService(self.db)
                self._member_service = MemberService(self.db, self._audit_service)
                self._chat_mod_service = ChatModerationService(self.db, self._audit_service)
                self._block_service = BlockManagementService(self.db, self._audit_service)
                self._policy_service = ResourcePolicyService(self.db, self._audit_service)

                self._chat_server.attach_services(
                    self.db, self._member_service, self._chat_mod_service,
                    self._block_service, self._audit_service
                )
                self._file_server.attach_services(
                    self.db, self._policy_service, self._block_service,
                    self._audit_service, self._member_service
                )
            except Exception as e:
                logger.error("Failed to attach services to socket managers: %s", e)

        self._setup_ui()
        self._connect_signals()
        self._load_persisted_state()

    def _load_persisted_state(self) -> None:
        """Load persisted chat history, chat history toggle, and transfer table."""
        if not self.db:
            return
        try:
            from database.repository import ChatRepository, SettingsRepository
            save_hist = str(SettingsRepository(self.db).get("chat_save_history", "true")).lower() in ("1", "true", "yes")
            self._chat_save_history_chk.setChecked(save_hist)
            self._chat_server.set_save_history(save_hist)
            if save_hist:
                msgs = ChatRepository(self.db).get_recent(30)
                for m in msgs:
                    color = "#3fb950" if m.is_sent else "#58a6ff"
                    self._chat_display.append(
                        f"<b style='color:{color}'>[{m.timestamp}] {m.username}:</b> {m.message}"
                    )
        except Exception:
            pass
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
        return int(self._active_transfers) + len(self._file_queue)

    def _setup_ui(self) -> None:
        """Build connections page with tabs."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 0, 24, 24)
        layout.setSpacing(12)

        self._page_title_lbl = QLabel("Connections")
        self._page_title_lbl.setObjectName("page_title")
        layout.addWidget(self._page_title_lbl)

        subtitle = QLabel("tcp.monitor | udp.monitor | chat | file.transfer")
        subtitle.setObjectName("page_subtitle")
        layout.addWidget(subtitle)

        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

        # Tab widget
        self._tabs = QTabWidget()
        self._tabs.addTab(self._create_active_tab(), "Active")
        self._tabs.addTab(self._create_tcp_server_tab(), "TCP Server")
        self._tabs.addTab(self._create_tcp_client_tab(), "TCP Client")
        self._tabs.addTab(self._create_udp_tab(), "UDP")
        self._tabs.addTab(self._create_chat_tab(), "LAN Chat")
        self._tabs.addTab(self._create_file_tab(), "File Transfer")
        layout.addWidget(self._tabs, 1)

    # ─── Tab 1: Active Connections ───────────────────────────────

    def _create_active_tab(self) -> QWidget:
        """Create active connections tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)

        # Controls
        controls = QHBoxLayout()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self._refresh_active)
        controls.addWidget(refresh_btn)

        self._conn_filter = QComboBox()
        self._conn_filter.addItems(["All", "TCP", "UDP"])
        self._conn_filter.currentIndexChanged.connect(self._refresh_active)
        controls.addWidget(self._conn_filter)

        self._conn_search = QLineEdit()
        self._conn_search.setPlaceholderText("Search connections...")
        self._conn_search.textChanged.connect(self._filter_connections)
        controls.addWidget(self._conn_search)

        controls.addStretch()
        layout.addLayout(controls)

        # Table
        self._conn_table = QTableWidget()
        self._conn_table.setAlternatingRowColors(True)
        self._conn_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._conn_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._conn_table.setSortingEnabled(True)
        self._conn_table.setColumnCount(9)
        self._conn_table.setHorizontalHeaderLabels([
            "Local Address", "Local Port", "Remote Address", "Remote Port",
            "Protocol", "State", "PID", "Process", "Duration"
        ])

        header = self._conn_table.horizontalHeader()
        for i in range(9):
            header.setSectionResizeMode(
                i, QHeaderView.Stretch if i in (0, 2, 7) else QHeaderView.ResizeToContents
            )

        layout.addWidget(self._conn_table, 1)
        return widget

    # ─── Tab 2: TCP Server ───────────────────────────────────────

    @staticmethod
    def _create_ip_version_combo() -> QComboBox:
        """Create a standardized Dual-Stack IP version selector."""
        combo = QComboBox()
        combo.addItems(["Auto (Dual-Stack)", "IPv4", "IPv6"])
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

    def _create_tcp_server_tab(self) -> QWidget:
        """Create TCP server tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)

        # Server config
        config_row = QHBoxLayout()
        config_row.addWidget(QLabel("Port:"))
        self._server_port = QSpinBox()
        self._server_port.setButtonSymbols(QSpinBox.NoButtons)
        self._server_port.setRange(1, 65535)
        self._server_port.setValue(5000)
        config_row.addWidget(self._server_port)

        config_row.addWidget(QLabel("IP Version:"))
        self._server_ip_ver = self._create_ip_version_combo()
        config_row.addWidget(self._server_ip_ver)

        self._server_status = QLabel("⬛ Stopped")
        config_row.addWidget(self._server_status)
        config_row.addStretch()

        self._start_server_btn = QPushButton("▶️ Start Server")
        self._start_server_btn.clicked.connect(self._toggle_tcp_server)
        config_row.addWidget(self._start_server_btn)

        layout.addLayout(config_row)

        # Splitter for clients and messages
        splitter = QSplitter(Qt.Horizontal)

        # Client list
        client_panel = QFrame()
        client_panel.setObjectName("card")
        cl = QVBoxLayout(client_panel)
        cl.addWidget(QLabel("Connected Clients"))
        self._client_list = QTableWidget()
        self._client_list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._client_list.setColumnCount(1)
        self._client_list.setHorizontalHeaderLabels(["Address"])
        self._client_list.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        cl.addWidget(self._client_list)
        splitter.addWidget(client_panel)

        # Server message log
        msg_panel = QFrame()
        msg_panel.setObjectName("card")
        ml = QVBoxLayout(msg_panel)
        ml.addWidget(QLabel("Server Messages"))
        self._server_log = QTextEdit()
        self._server_log.setReadOnly(True)
        ml.addWidget(self._server_log)

        # Send to all clients
        send_row = QHBoxLayout()
        self._server_msg_input = QLineEdit()
        self._server_msg_input.setPlaceholderText("Send message to all clients...")
        self._server_msg_input.returnPressed.connect(self._server_broadcast)
        send_row.addWidget(self._server_msg_input)
        send_btn = QPushButton("Send")
        send_btn.clicked.connect(self._server_broadcast)
        send_row.addWidget(send_btn)
        ml.addLayout(send_row)

        splitter.addWidget(msg_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)

        layout.addWidget(splitter, 1)
        return widget

    # ─── Tab 3: TCP Client ───────────────────────────────────────

    def _create_tcp_client_tab(self) -> QWidget:
        """Create TCP client tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)

        # Connection
        conn_row = QHBoxLayout()
        conn_row.addWidget(QLabel("Host / IP:"))
        self._client_ip = QLineEdit()
        self._client_ip.setPlaceholderText("IPv4, IPv6 (e.g. ::1), or hostname")
        conn_row.addWidget(self._client_ip)

        conn_row.addWidget(QLabel("Port:"))
        self._client_port = QSpinBox()
        self._client_port.setButtonSymbols(QSpinBox.NoButtons)
        self._client_port.setRange(1, 65535)
        self._client_port.setValue(5000)
        conn_row.addWidget(self._client_port)

        conn_row.addWidget(QLabel("IP Ver:"))
        self._client_ip_ver = self._create_ip_version_combo()
        conn_row.addWidget(self._client_ip_ver)

        self._client_status = QLabel("⬛ Disconnected")
        conn_row.addWidget(self._client_status)

        self._connect_btn = QPushButton("Connect")
        self._connect_btn.clicked.connect(self._toggle_tcp_client)
        conn_row.addWidget(self._connect_btn)

        layout.addLayout(conn_row)

        # Messages
        self._client_log = QTextEdit()
        self._client_log.setReadOnly(True)
        layout.addWidget(self._client_log, 1)

        # Send
        send_row = QHBoxLayout()
        self._client_msg_input = QLineEdit()
        self._client_msg_input.setPlaceholderText("Type a message...")
        self._client_msg_input.returnPressed.connect(self._client_send)
        self._client_msg_input.setEnabled(False)
        send_row.addWidget(self._client_msg_input)

        self._client_send_btn = QPushButton("Send")
        self._client_send_btn.clicked.connect(self._client_send)
        self._client_send_btn.setEnabled(False)
        send_row.addWidget(self._client_send_btn)

        layout.addLayout(send_row)
        return widget

    # ─── Tab 4: UDP ──────────────────────────────────────────────

    def _create_udp_tab(self) -> QWidget:
        """Create UDP tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)

        # Listener
        listener_row = QHBoxLayout()
        listener_row.addWidget(QLabel("Listen Port:"))
        self._udp_port = QSpinBox()
        self._udp_port.setButtonSymbols(QSpinBox.NoButtons)
        self._udp_port.setRange(1, 65535)
        self._udp_port.setValue(5001)
        listener_row.addWidget(self._udp_port)

        listener_row.addWidget(QLabel("IP Ver:"))
        self._udp_ip_ver = self._create_ip_version_combo()
        listener_row.addWidget(self._udp_ip_ver)

        self._udp_status = QLabel("⬛ Stopped")
        listener_row.addWidget(self._udp_status)

        self._udp_listen_btn = QPushButton("▶️ Start Listener")
        self._udp_listen_btn.clicked.connect(self._toggle_udp)
        listener_row.addWidget(self._udp_listen_btn)

        listener_row.addStretch()
        layout.addLayout(listener_row)

        # UDP Log
        self._udp_log = QTextEdit()
        self._udp_log.setReadOnly(True)
        layout.addWidget(self._udp_log, 1)

        # Send
        send_frame = QFrame()
        send_frame.setObjectName("card")
        sl = QVBoxLayout(send_frame)
        sl.addWidget(QLabel("Send UDP Message"))

        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("Target Host/IP:"))
        self._udp_target_ip = QLineEdit()
        self._udp_target_ip.setPlaceholderText("IPv4, IPv6 (e.g. ::1), or hostname")
        target_row.addWidget(self._udp_target_ip)

        target_row.addWidget(QLabel("Port:"))
        self._udp_target_port = QSpinBox()
        self._udp_target_port.setButtonSymbols(QSpinBox.NoButtons)
        self._udp_target_port.setRange(1, 65535)
        self._udp_target_port.setValue(5001)
        target_row.addWidget(self._udp_target_port)
        sl.addLayout(target_row)

        msg_row = QHBoxLayout()
        self._udp_msg_input = QLineEdit()
        self._udp_msg_input.setPlaceholderText("Message...")
        self._udp_msg_input.returnPressed.connect(self._udp_send)
        msg_row.addWidget(self._udp_msg_input)
        udp_send_btn = QPushButton("Send")
        udp_send_btn.clicked.connect(self._udp_send)
        msg_row.addWidget(udp_send_btn)
        sl.addLayout(msg_row)

        layout.addWidget(send_frame)
        return widget

    # ─── Tab 5: LAN Chat ────────────────────────────────────────

    def _create_chat_tab(self) -> QWidget:
        """Create LAN chat tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)

        # Chat config
        config_row = QHBoxLayout()
        config_row.addWidget(QLabel("Username:"))
        self._chat_username = QLineEdit()
        self._chat_username.setPlaceholderText("Your name")
        self._chat_username.setMaximumWidth(150)
        config_row.addWidget(self._chat_username)

        config_row.addWidget(QLabel("Port:"))
        self._chat_port = QSpinBox()
        self._chat_port.setButtonSymbols(QSpinBox.NoButtons)
        self._chat_port.setRange(1, 65535)
        self._chat_port.setValue(5002)
        config_row.addWidget(self._chat_port)

        config_row.addWidget(QLabel("IP Ver:"))
        self._chat_ip_ver = self._create_ip_version_combo()
        config_row.addWidget(self._chat_ip_ver)

        self._chat_server_btn = QPushButton("Host Chat")
        self._chat_server_btn.setProperty("variant", "primary")
        self._chat_server_btn.clicked.connect(self._toggle_chat_server)
        config_row.addWidget(self._chat_server_btn)

        config_row.addWidget(QLabel("  |  Host/IP:"))
        self._chat_server_ip = QLineEdit()
        self._chat_server_ip.setPlaceholderText("IPv4, IPv6, or hostname")
        self._chat_server_ip.setMaximumWidth(170)
        config_row.addWidget(self._chat_server_ip)

        self._chat_connect_btn = QPushButton("Join Chat")
        self._chat_connect_btn.clicked.connect(self._toggle_chat_client)
        config_row.addWidget(self._chat_connect_btn)

        self._chat_save_history_chk = QCheckBox("Save History")
        self._chat_save_history_chk.setChecked(True)
        self._chat_save_history_chk.toggled.connect(self._on_chat_save_history_toggled)
        config_row.addWidget(self._chat_save_history_chk)

        self._chat_status = QLabel("")
        config_row.addWidget(self._chat_status)
        config_row.addStretch()
        layout.addLayout(config_row)

        # Splitter: Online Users list (left) + Messages area (right)
        chat_split = QSplitter(Qt.Orientation.Horizontal)

        users_panel = QFrame()
        users_panel.setObjectName("card")
        users_layout = QVBoxLayout(users_panel)
        users_layout.setContentsMargins(10, 10, 10, 10)
        users_hdr = QLabel("Online Users (0)")
        users_hdr.setStyleSheet("font-weight: 700; font-size: 12px;")
        self._chat_users_hdr = users_hdr
        users_layout.addWidget(users_hdr)
        self._chat_users_list = QListWidget()
        self._chat_users_list.setMinimumWidth(160)
        users_layout.addWidget(self._chat_users_list, 1)

        mod_lbl = QLabel("Speech Moderation")
        mod_lbl.setProperty("role", "muted")
        mod_lbl.setStyleSheet("font-size: 11px; font-weight: 700; margin-top: 4px;")
        users_layout.addWidget(mod_lbl)

        self._chat_mute_btn = QPushButton("Mute User")
        self._chat_mute_btn.clicked.connect(lambda: self._moderate_selected_chat_user("MUTE"))
        users_layout.addWidget(self._chat_mute_btn)

        self._chat_block_btn = QPushButton("Block User")
        self._chat_block_btn.setProperty("variant", "danger")
        self._chat_block_btn.clicked.connect(lambda: self._moderate_selected_chat_user("BLOCK"))
        users_layout.addWidget(self._chat_block_btn)

        self._chat_delete_btn = QPushButton("Delete User")
        self._chat_delete_btn.setProperty("variant", "danger")
        self._chat_delete_btn.clicked.connect(lambda: self._moderate_selected_chat_user("DELETE"))
        users_layout.addWidget(self._chat_delete_btn)

        self._chat_filter_btn = QPushButton("Speech Filter Rules")
        self._chat_filter_btn.clicked.connect(self._open_speech_filter_dialog)
        users_layout.addWidget(self._chat_filter_btn)

        chat_split.addWidget(users_panel)

        self._chat_display = QTextEdit()
        self._chat_display.setReadOnly(True)
        chat_split.addWidget(self._chat_display)
        chat_split.setSizes([200, 620])
        layout.addWidget(chat_split, 1)

        # Chat restriction warning banner
        self._chat_warning_label = QLabel("️ You are currently muted/banned from sending messages.")
        self._chat_warning_label.setStyleSheet(
            "background-color: #3b1111; color: #ff6b6b; border: 1px solid #ff3333; padding: 8px; border-radius: 4px; font-weight: bold;"
        )
        self._chat_warning_label.setVisible(False)
        layout.addWidget(self._chat_warning_label)

        # Chat input
        input_row = QHBoxLayout()
        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Type a message...")
        self._chat_input.returnPressed.connect(self._send_chat)
        self._chat_input.setEnabled(False)
        input_row.addWidget(self._chat_input)

        self._chat_send_btn = QPushButton("Send")
        self._chat_send_btn.clicked.connect(self._send_chat)
        self._chat_send_btn.setEnabled(False)
        input_row.addWidget(self._chat_send_btn)
        layout.addLayout(input_row)

        return widget

    # ─── Tab 6: File Transfer ────────────────────────────────────

    def _create_file_tab(self) -> QWidget:
        """Create file transfer tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)

        # Receive section
        recv_frame = QFrame()
        recv_frame.setObjectName("card")
        rl = QVBoxLayout(recv_frame)
        rl.addWidget(QLabel("Receive Files (SHA-256 Verified)"))

        recv_row = QHBoxLayout()
        recv_row.addWidget(QLabel("Port:"))
        self._file_recv_port = QSpinBox()
        self._file_recv_port.setButtonSymbols(QSpinBox.NoButtons)
        self._file_recv_port.setRange(1, 65535)
        self._file_recv_port.setValue(5003)
        recv_row.addWidget(self._file_recv_port)

        recv_row.addWidget(QLabel("IP Ver:"))
        self._file_ip_ver = self._create_ip_version_combo()
        recv_row.addWidget(self._file_ip_ver)

        self._file_recv_status = QLabel("Not listening")
        recv_row.addWidget(self._file_recv_status)

        self._file_recv_btn = QPushButton("Start Receiving")
        self._file_recv_btn.setProperty("variant", "primary")
        self._file_recv_btn.clicked.connect(self._toggle_file_server)
        recv_row.addWidget(self._file_recv_btn)
        recv_row.addStretch()
        rl.addLayout(recv_row)

        self._file_recv_progress = QProgressBar()
        self._file_recv_progress.setVisible(False)
        rl.addWidget(self._file_recv_progress)

        layout.addWidget(recv_frame)

        # Send section
        send_frame = QFrame()
        send_frame.setObjectName("card")
        sl = QVBoxLayout(send_frame)
        sl.addWidget(QLabel("Send Files (Queue, Pause/Resume, SHA-256 Integrity)"))

        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("Target Host/IP:"))
        self._file_target_ip = QLineEdit()
        self._file_target_ip.setPlaceholderText("IPv4, IPv6, or hostname")
        target_row.addWidget(self._file_target_ip)

        target_row.addWidget(QLabel("Port:"))
        self._file_target_port = QSpinBox()
        self._file_target_port.setButtonSymbols(QSpinBox.NoButtons)
        self._file_target_port.setRange(1, 65535)
        self._file_target_port.setValue(5003)
        target_row.addWidget(self._file_target_port)

        target_row.addWidget(QLabel("Sender:"))
        self._file_sender_user = QLineEdit()
        self._file_sender_user.setPlaceholderText("username")
        self._file_sender_user.setText("user1")
        self._file_sender_user.setMaximumWidth(120)
        target_row.addWidget(self._file_sender_user)
        sl.addLayout(target_row)

        file_row = QHBoxLayout()
        self._file_path_input = QLineEdit()
        self._file_path_input.setPlaceholderText("Select one or more files...")
        self._file_path_input.setReadOnly(True)
        file_row.addWidget(self._file_path_input)

        browse_btn = QPushButton("Browse Files")
        browse_btn.setObjectName("secondary_button")
        browse_btn.clicked.connect(self._browse_file)
        file_row.addWidget(browse_btn)

        self._file_send_btn = QPushButton("Send / Enqueue")
        self._file_send_btn.setProperty("variant", "primary")
        self._file_send_btn.clicked.connect(self._send_file)
        file_row.addWidget(self._file_send_btn)

        self._file_pause_btn = QPushButton("Pause")
        self._file_pause_btn.setEnabled(False)
        self._file_pause_btn.clicked.connect(self._toggle_pause_transfer)
        file_row.addWidget(self._file_pause_btn)

        self._file_cancel_btn = QPushButton("Cancel")
        self._file_cancel_btn.setProperty("variant", "danger")
        self._file_cancel_btn.setEnabled(False)
        self._file_cancel_btn.clicked.connect(self._cancel_transfer)
        file_row.addWidget(self._file_cancel_btn)
        sl.addLayout(file_row)

        self._file_send_progress = QProgressBar()
        self._file_send_progress.setVisible(False)
        sl.addWidget(self._file_send_progress)

        self._file_speed_label = QLabel("")
        sl.addWidget(self._file_speed_label)

        layout.addWidget(send_frame)

        # Queue / Transfer History table + Log splitter
        from ui.components import ModernTable
        split_file = QSplitter(Qt.Orientation.Vertical)
        self._transfer_table = ModernTable(["File Name", "Direction", "Size", "Peer", "Status"])
        self._transfer_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        split_file.addWidget(self._transfer_table)

        self._file_log = QTextEdit()
        self._file_log.setReadOnly(True)
        split_file.addWidget(self._file_log)
        split_file.setSizes([160, 120])
        layout.addWidget(split_file, 1)

        return widget

    # ─── Signal Connections ──────────────────────────────────────

    def _connect_signals(self) -> None:
        """Connect all network component signals."""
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

    # ─── Active Connections Logic ────────────────────────────────

    def _refresh_active(self) -> None:
        """Refresh active connections table with color coding."""
        proto_filter = self._conn_filter.currentText()
        proto = None if proto_filter == "All" else proto_filter
        connections = self._mon_service.get_active_connections(proto)

        self._conn_table.setSortingEnabled(False)
        self._conn_table.setRowCount(0)

        # Connection state colors
        state_colors = {
            "ESTABLISHED": "#00ff88",
            "LISTEN":      "#00d4ff",
            "TIME_WAIT":   "#ff8c00",
            "CLOSE_WAIT":  "#ff8c00",
            "SYN_SENT":    "#ffdd44",
            "SYN_RECEIVED": "#ffdd44",
            "FIN_WAIT_1":  "#ff6633",
            "FIN_WAIT_2":  "#ff6633",
            "LAST_ACK":    "#ff3333",
            "CLOSED":      "#5a7a9a",
            "NONE":        "#3a5a7a",
        }

        mono_font = QFont()
        mono_font.setFamilies(["JetBrains Mono", "Cascadia Code", "Consolas"])
        mono_font.setPointSize(11)

        now_mono = time.monotonic()
        active_keys = set()

        for conn in connections:
            row = self._conn_table.rowCount()
            self._conn_table.insertRow(row)

            key = (conn.protocol, conn.local_address, conn.local_port, conn.remote_address, conn.remote_port, conn.pid)
            active_keys.add(key)
            if key not in self._conn_first_seen:
                self._conn_first_seen[key] = now_mono
            elapsed_s = int(max(0, now_mono - self._conn_first_seen[key]))
            h, rem = divmod(elapsed_s, 3600)
            m, s = divmod(rem, 60)
            dur_str = f"{h:02d}:{m:02d}:{s:02d}"

            # Local Address (monospace + cyan)
            local_addr_item = QTableWidgetItem(conn.local_address)
            local_addr_item.setFont(mono_font)
            local_addr_item.setForeground(QBrush(QColor("#00d4ff")))
            self._conn_table.setItem(row, 0, local_addr_item)

            # Local Port (monospace + purple)
            local_port_item = QTableWidgetItem(str(conn.local_port))
            local_port_item.setFont(mono_font)
            local_port_item.setForeground(QBrush(QColor("#b8a0ff")))
            self._conn_table.setItem(row, 1, local_port_item)

            # Remote Address (monospace + muted)
            remote_addr_item = QTableWidgetItem(conn.remote_address)
            remote_addr_item.setFont(mono_font)
            remote_addr_item.setForeground(QBrush(QColor("#7a9cbf")))
            self._conn_table.setItem(row, 2, remote_addr_item)

            # Remote Port
            remote_port_item = QTableWidgetItem(str(conn.remote_port))
            remote_port_item.setFont(mono_font)
            remote_port_item.setForeground(QBrush(QColor("#b8a0ff")))
            self._conn_table.setItem(row, 3, remote_port_item)

            # Protocol badge
            from ui.components import StatusBadge
            self._conn_table.setCellWidget(row, 4, StatusBadge(conn.protocol, conn.protocol))

            # State badge
            self._conn_table.setCellWidget(row, 5, StatusBadge(conn.state, conn.state))

            # PID
            pid_item = QTableWidgetItem(
                str(conn.pid) if conn.pid else "N/A"
            )
            pid_item.setForeground(QBrush(QColor("#5a7a9a")))
            pid_item.setFont(mono_font)
            self._conn_table.setItem(row, 6, pid_item)

            # Process name
            self._conn_table.setItem(row, 7, QTableWidgetItem(conn.process_name))

            # Duration
            dur_item = QTableWidgetItem(dur_str)
            dur_item.setFont(mono_font)
            self._conn_table.setItem(row, 8, dur_item)

        self._conn_first_seen = {k: v for k, v in self._conn_first_seen.items() if k in active_keys}
        self._conn_table.setSortingEnabled(True)

    def _filter_connections(self) -> None:
        """Filter connections table by search text."""
        search = self._conn_search.text().lower()
        for row in range(self._conn_table.rowCount()):
            match = False
            for col in range(self._conn_table.columnCount()):
                item = self._conn_table.item(row, col)
                if item and search in item.text().lower():
                    match = True
                    break
            self._conn_table.setRowHidden(row, not match if search else False)

    # ─── TCP Server Logic ────────────────────────────────────────

    def _toggle_tcp_server(self) -> None:
        if self._tcp_server.is_running:
            self._tcp_server.stop()
        else:
            port = self._server_port.value()
            ip_ver = self._ip_ver_value(self._server_ip_ver)
            self._tcp_server.configure(port=port, ip_version=ip_ver)
            self._tcp_server.start()

    def _on_server_started(self, port: int) -> None:
        self._server_status.setText(f"Running on port {port}")
        self._start_server_btn.setText("⬛ Stop Server")
        self._start_server_btn.setObjectName("danger_button")
        self._start_server_btn.style().unpolish(self._start_server_btn)
        self._start_server_btn.style().polish(self._start_server_btn)
        self._server_log.append(f"[{get_timestamp()}] Server started on port {port}")
        ips = get_local_ips()
        self._server_log.append(f"[{get_timestamp()}] Listening IPv4: {format_ip_port(ips['ipv4'], port)}")
        if ips.get('ipv6'):
            self._server_log.append(f"[{get_timestamp()}] Listening IPv6: {format_ip_port(ips['ipv6'], port)}")

    def _on_server_stopped(self) -> None:
        self._server_status.setText("⬛ Stopped")
        self._start_server_btn.setText("▶️ Start Server")
        self._start_server_btn.setObjectName("")
        self._start_server_btn.style().unpolish(self._start_server_btn)
        self._start_server_btn.style().polish(self._start_server_btn)
        self._client_list.setRowCount(0)
        self._server_log.append(f"[{get_timestamp()}] Server stopped")

    def _on_server_error(self, error: str) -> None:
        self._server_status.setText("Error")
        self._server_log.append(f"[{get_timestamp()}] ERROR: {error}")
        self.show_toast.emit(error, "error")

    def _on_client_connected(self, addr: str) -> None:
        row = self._client_list.rowCount()
        self._client_list.insertRow(row)
        self._client_list.setItem(row, 0, QTableWidgetItem(addr))
        self._server_log.append(f"[{get_timestamp()}] Client connected: {addr}")

    def _on_client_disconnected(self, addr: str) -> None:
        for row in range(self._client_list.rowCount()):
            item = self._client_list.item(row, 0)
            if item and item.text() == addr:
                self._client_list.removeRow(row)
                break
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
            # Wait for previous thread to finish if still running
            if self._tcp_client.isRunning():
                self._tcp_client.wait(2000)
            self._tcp_client.configure(ip, port, ip_version=ip_ver)
            self._tcp_client.start()

    def _on_client_connected_to_server(self, addr: str) -> None:
        self._client_status.setText(f"Connected to {addr}")
        self._connect_btn.setText("Disconnect")
        self._connect_btn.setObjectName("danger_button")
        self._connect_btn.style().unpolish(self._connect_btn)
        self._connect_btn.style().polish(self._connect_btn)
        self._client_msg_input.setEnabled(True)
        self._client_send_btn.setEnabled(True)
        self._client_log.append(f"[{get_timestamp()}] Connected to {addr}")

    def _on_client_disconnected_from_server(self) -> None:
        self._client_status.setText("⬛ Disconnected")
        self._connect_btn.setText("Connect")
        self._connect_btn.setObjectName("")
        self._connect_btn.style().unpolish(self._connect_btn)
        self._connect_btn.style().polish(self._connect_btn)
        self._client_msg_input.setEnabled(False)
        self._client_send_btn.setEnabled(False)
        self._client_log.append(f"[{get_timestamp()}] Disconnected")

    def _on_client_message(self, msg: str) -> None:
        self._client_log.append(f"[{get_timestamp()}] Server: {msg}")

    def _on_client_error(self, error: str) -> None:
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
            port = self._udp_port.value()
            ip_ver = self._ip_ver_value(self._udp_ip_ver)
            self._udp_manager.configure(port=port, ip_version=ip_ver)
            self._udp_manager.start()

    def _on_udp_started(self, port: int) -> None:
        self._udp_status.setText(f"Listening on port {port}")
        self._udp_listen_btn.setText("⬛ Stop")
        self._udp_listen_btn.setObjectName("danger_button")
        self._udp_listen_btn.style().unpolish(self._udp_listen_btn)
        self._udp_listen_btn.style().polish(self._udp_listen_btn)
        self._udp_log.append(f"[{get_timestamp()}] UDP listener started on port {port}")

    def _on_udp_stopped(self) -> None:
        self._udp_status.setText("⬛ Stopped")
        self._udp_listen_btn.setText("▶️ Start Listener")
        self._udp_listen_btn.setObjectName("")
        self._udp_listen_btn.style().unpolish(self._udp_listen_btn)
        self._udp_listen_btn.style().polish(self._udp_listen_btn)
        self._udp_log.append(f"[{get_timestamp()}] UDP listener stopped")

    def _on_udp_received(self, sender: str, msg: str) -> None:
        self._udp_log.append(f"[{get_timestamp()}] From {sender}: {msg}")

    def _on_udp_error(self, error: str) -> None:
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
            self._udp_log.append(f"[{get_timestamp()}] To {format_ip_port(ip, port)}: {msg}")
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
            # Wait for previous thread to finish if still running
            if self._chat_client.isRunning():
                self._chat_client.wait(2000)
            self._chat_client.configure(ip, port, username, ip_version=ip_ver)
            self._chat_client.start()

    def _on_chat_server_started(self, port: int) -> None:
        ips = get_local_ips()
        v4_ep = format_ip_port(ips['ipv4'], port)
        v6_ep = format_ip_port(ips['ipv6'], port) if ips.get('ipv6') else ""
        self._chat_status.setText(f"Hosting on {v4_ep}")
        self._chat_server_btn.setText("⬛ Stop Host")
        self._chat_input.setEnabled(True)
        self._chat_send_btn.setEnabled(True)
        ep_msg = f"{v4_ep}" + (f" or {v6_ep}" if v6_ep else "")
        self._chat_display.append(
            f"<b style='color:#3fb950'>System:</b> Chat server started. "
            f"Others can connect to {ep_msg}"
        )

    def _on_chat_server_stopped(self) -> None:
        self._chat_status.setText("")
        self._chat_server_btn.setText("▶️ Host Chat")
        self._chat_input.setEnabled(False)
        self._chat_send_btn.setEnabled(False)

    def _on_chat_user_joined(self, username: str, ip: str) -> None:
        self._chat_display.append(
            f"<b style='color:#58a6ff'>{username}</b> ({ip}) has joined"
        )

    def _on_chat_user_left(self, username: str, ip: str) -> None:
        self._chat_display.append(
            f"<b style='color:#8b949e'>{username}</b> ({ip}) has left"
        )

    def _on_chat_save_history_toggled(self, enabled: bool) -> None:
        self._chat_server.set_save_history(enabled)
        if self.db:
            try:
                from database.repository import SettingsRepository
                SettingsRepository(self.db).set("chat_save_history", "true" if enabled else "false", "notifications")
            except Exception:
                pass

    def _update_chat_users(self, users: list) -> None:
        """Update online chat user list widget."""
        if not hasattr(self, "_chat_users_list"):
            return
        self._chat_users_list.clear()
        for u in users or []:
            uname = u.get("username", "Unknown")
            ip = u.get("ip", "")
            status = u.get("status", "ONLINE")
            item = QListWidgetItem(f"[{status}] {uname} ({ip})" if ip else f"[{status}] {uname}")
            item.setData(Qt.ItemDataRole.UserRole, uname)
            self._chat_users_list.addItem(item)
        self._chat_users_hdr.setText(f"Online Users ({len(users or [])})")

    def set_current_user(self, member) -> None:
        """Bind current signed-in member for actor tracking and chat moderation controls."""
        if member is None:
            return
        self._current_actor_name = getattr(member, "username", "admin") or "admin"
        self._current_actor_id = getattr(member, "id", None)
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

        from ui.components import ConfirmationDialog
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
        from PySide6.QtWidgets import QDialog, QFormLayout, QTextEdit
        dlg = QDialog(self)
        dlg.setWindowTitle("Chat Speech Filter & Auto-Moderation")
        dlg.setMinimumWidth(440)
        d_layout = QVBoxLayout(dlg)
        form = QFormLayout()

        words_edit = QTextEdit(", ".join(self._chat_mod_service.get_forbidden_words()))
        words_edit.setMaximumHeight(90)
        form.addRow("Forbidden Keywords\n(comma-separated):", words_edit)

        action_combo = QComboBox()
        action_combo.addItems(["WARN", "MUTE", "BLOCK"])
        cur_act = self._chat_mod_service.get_auto_mod_action()
        idx = action_combo.findText(cur_act)
        if idx >= 0:
            action_combo.setCurrentIndex(idx)
        form.addRow("Auto-Moderation Action:", action_combo)
        d_layout.addLayout(form)

        row = QHBoxLayout()
        row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(dlg.reject)
        row.addWidget(cancel_btn)
        save_btn = QPushButton("Save Filter")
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
                self._current_actor_name, action_combo.currentText(), actor_member_id=self._current_actor_id
            )
            self.show_toast.emit(msg1 if ok1 and ok2 else (msg1 if not ok1 else msg2), "success" if (ok1 and ok2) else "error")

    def _on_chat_message_server(self, username: str, msg: str,
                                 ip: str, timestamp: str) -> None:
        self._chat_display.append(
            f"<b style='color:#58a6ff'>[{timestamp}] {username}:</b> {msg}"
        )
        if hasattr(self, "_tabs") and self._tabs.currentIndex() != 4 and username != "System":
            self.show_toast.emit(f"New message from {username}: {msg[:40]}", "info")

    def _on_chat_client_connected(self) -> None:
        self._chat_status.setText("Connected")
        self._chat_connect_btn.setText("Leave")
        self._chat_input.setEnabled(True)
        self._chat_send_btn.setEnabled(True)
        self._chat_display.append(
            "<b style='color:#3fb950'>System:</b> Connected to chat!"
        )

    def _on_chat_client_disconnected(self) -> None:
        self._chat_status.setText("")
        self._chat_connect_btn.setText("Join Chat")
        self._chat_input.setEnabled(False)
        self._chat_send_btn.setEnabled(False)
        self._update_chat_users([])
        self._chat_display.append(
            "<b style='color:#8b949e'>System:</b> Disconnected from chat"
        )

    def _on_chat_message_client(self, username: str, msg: str,
                                 timestamp: str) -> None:
        self._chat_display.append(
            f"<b style='color:#58a6ff'>[{timestamp}] {username}:</b> {msg}"
        )
        if self.db and self._chat_save_history_chk.isChecked():
            try:
                from database.models import ChatMessage
                from database.repository import ChatRepository
                ChatRepository(self.db).add(ChatMessage(
                    username=username, message=msg, ip_address="", timestamp=timestamp, is_sent=False
                ))
            except Exception:
                pass
        if hasattr(self, "_tabs") and self._tabs.currentIndex() != 4 and username != "System":
            self.show_toast.emit(f"New message from {username}: {msg[:40]}", "info")

    def _on_chat_error(self, error: str) -> None:
        self._chat_display.append(
            f"<b style='color:#f85149'>Error:</b> {error}"
        )

    def _send_chat(self) -> None:
        msg = self._chat_input.text().strip()
        if not msg:
            return

        username = self._chat_username.text().strip() or "User"

        # If hosting, broadcast
        sent_ok = False
        ts_short = get_timestamp().split(' ')[1]
        if self._chat_server.isRunning():
            self._chat_server.broadcast_message(username, msg)
            sent_ok = True
        elif self._chat_client.is_connected:
            sent_ok = self._chat_client.send_chat_message(msg)

        if sent_ok:
            self._chat_display.append(
                f"<b style='color:#3fb950'>[{ts_short}] {username} (You):</b> {msg}"
            )
            if self.db and self._chat_save_history_chk.isChecked():
                try:
                    from database.models import ChatMessage
                    from database.repository import ChatRepository
                    ChatRepository(self.db).add(ChatMessage(
                        username=username, message=msg, ip_address="", timestamp=ts_short, is_sent=True
                    ))
                except Exception:
                    pass
            self._chat_input.clear()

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
        self._file_recv_status.setText(f"Listening on {format_ip_port(ips['ipv4'], port)}")
        self._file_recv_btn.setText("⬛ Stop")
        self._file_log.append(f"[{get_timestamp()}] File receiver ready on port {port}")

    def _on_file_server_stopped(self) -> None:
        self._file_recv_status.setText("⬛ Not listening")
        self._file_recv_btn.setText("▶️ Start Receiving")
        self._file_recv_progress.setVisible(False)

    def _on_file_recv_started(self, filename: str, size: int, sender: str) -> None:
        self._active_transfers += 1
        self._file_recv_progress.setVisible(True)
        self._file_recv_progress.setMaximum(size)
        self._file_recv_progress.setValue(0)
        self._file_log.append(
            f"[{get_timestamp()}] Receiving: {filename} "
            f"({format_bytes(size)}) from {sender}"
        )

    def _on_file_recv_progress(self, received: int, total: int) -> None:
        self._file_recv_progress.setMaximum(total)
        self._file_recv_progress.setValue(received)

    def _on_file_recv_complete(self, filename: str, path: str) -> None:
        self._active_transfers = max(0, self._active_transfers - 1)
        self._file_recv_progress.setVisible(False)
        self._file_log.append(
            f"[{get_timestamp()}] File received & SHA-256 verified: {filename} -> {path}"
        )
        self.show_toast.emit(f"File received: {filename}", "success")
        self._refresh_transfer_table()

    def _browse_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Select File(s) to Send")
        if paths:
            for p in paths:
                if p not in self._file_queue:
                    self._file_queue.append(p)
            self._file_path_input.setText("; ".join(os.path.basename(p) for p in self._file_queue) if len(self._file_queue) > 1 else paths[0])
            self._refresh_transfer_table()

    def _start_next_queued_transfer(self) -> None:
        """Pop next file from queue and send it."""
        if not self._file_queue or self._file_client.isRunning():
            return
        ip = self._file_target_ip.text().strip()
        port = self._file_target_port.value()
        sender_username = self._file_sender_user.text().strip() if hasattr(self, '_file_sender_user') else ""
        ip_ver = self._ip_ver_value(self._file_ip_ver)

        path = self._file_queue.popleft()
        self._current_send_file = path
        if not os.path.isfile(path):
            self.show_toast.emit(f"Missing queued file: {path}", "error")
            self._refresh_transfer_table()
            return

        if hasattr(self, '_policy_service') and self._policy_service and hasattr(self, '_member_service') and self._member_service:
            member = self._member_service.get_member_by_username(sender_username)
            if member:
                file_size = os.path.getsize(path)
                allowed, pol_err = self._policy_service.validate_file_send(member.id, file_size)
                if not allowed:
                    self.show_toast.emit(f"Policy restriction: {pol_err}", "warning")
                    self._file_log.append(f"[{get_timestamp()}] Policy blocked file send: {pol_err}")
                    self._refresh_transfer_table()
                    return

        self._file_client.configure(
            ip, port, path, sender_username=sender_username, ip_version=ip_ver
        )
        self._file_pause_btn.setEnabled(True)
        self._file_pause_btn.setText("Pause")
        self._file_cancel_btn.setEnabled(True)
        self._file_client.start()
        self._refresh_transfer_table()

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
            self.show_toast.emit(f"Queued {len(self._file_queue)} file(s) behind active transfer", "info")
            self._refresh_transfer_table()
            return

        self._start_next_queued_transfer()

    def _toggle_pause_transfer(self) -> None:
        if not self._file_client.isRunning():
            return
        if self._file_client.is_paused:
            self._file_client.resume()
            self._file_pause_btn.setText("Pause")
            self._file_log.append(f"[{get_timestamp()}] Resumed transfer")
        else:
            self._file_client.pause()
            self._file_pause_btn.setText("Resume")
            self._file_log.append(f"[{get_timestamp()}] Paused transfer")

    def _cancel_transfer(self) -> None:
        self._file_queue.clear()
        if self._file_client.isRunning():
            self._file_client.cancel()
        self._file_pause_btn.setEnabled(False)
        self._file_cancel_btn.setEnabled(False)
        self._refresh_transfer_table()

    def _refresh_transfer_table(self) -> None:
        """Populate transfer table with active queue + persisted DB history."""
        if not hasattr(self, "_transfer_table"):
            return
        self._transfer_table.setRowCount(0)
        for q_path in list(self._file_queue):
            r = self._transfer_table.rowCount()
            self._transfer_table.insertRow(r)
            size_b = os.path.getsize(q_path) if os.path.isfile(q_path) else 0
            self._transfer_table.setItem(r, 0, QTableWidgetItem(os.path.basename(q_path)))
            self._transfer_table.setItem(r, 1, QTableWidgetItem("SEND"))
            self._transfer_table.setItem(r, 2, QTableWidgetItem(format_bytes(size_b)))
            self._transfer_table.setItem(r, 3, QTableWidgetItem(self._file_target_ip.text().strip() or "-"))
            from ui.components import StatusBadge
            self._transfer_table.setCellWidget(r, 4, StatusBadge("QUEUED", "TIME_WAIT"))

        if self.db:
            try:
                from database.repository import TransferRepository
                from ui.components import StatusBadge
                for item in TransferRepository(self.db).get_all(limit=30):
                    r = self._transfer_table.rowCount()
                    self._transfer_table.insertRow(r)
                    self._transfer_table.setItem(r, 0, QTableWidgetItem(item.filename))
                    self._transfer_table.setItem(r, 1, QTableWidgetItem(item.direction))
                    self._transfer_table.setItem(r, 2, QTableWidgetItem(format_bytes(item.file_size)))
                    self._transfer_table.setItem(r, 3, QTableWidgetItem(item.peer_address or "-"))
                    st = (item.status or "COMPLETED").upper()
                    self._transfer_table.setCellWidget(r, 4, StatusBadge(st, st))
            except Exception:
                pass

    def set_chat_restricted(self, restricted: bool, reason: str = "") -> None:
        """Update chat widget state according to moderation status."""
        if restricted:
            self._chat_input.setEnabled(False)
            self._chat_send_btn.setEnabled(False)
            self._chat_warning_label.setText(f"️ Chat Restricted: {reason or 'You are muted by an administrator'}")
            self._chat_warning_label.setVisible(True)
        else:
            if self._chat_server.isRunning() or self._chat_client.is_connected:
                self._chat_input.setEnabled(True)
                self._chat_send_btn.setEnabled(True)
            self._chat_warning_label.setVisible(False)

    def _on_chat_policy_updated(self, allow_chat: bool, message: str) -> None:
        self.set_chat_restricted(not allow_chat, message)
        if not allow_chat:
            self._chat_display.append(f"<b style='color:#ff8c00'>Policy Alert:</b> {message or 'Your chat access has been restricted by an administrator.'}")
        else:
            self._chat_display.append("<b style='color:#00ff88'>Policy Alert:</b> Your chat access has been restored.")

    def _on_server_user_restricted(self, username: str, reason: str) -> None:
        self._chat_display.append(f"<b style='color:#ff3333'>[Moderation]:</b> Restricted {username}: {reason}")

    def _on_file_send_started(self, filename: str, size: int) -> None:
        self._active_transfers += 1
        self._file_send_progress.setVisible(True)
        self._file_send_progress.setMaximum(size)
        self._file_send_progress.setValue(0)
        self._file_log.append(
            f"[{get_timestamp()}] Sending: {filename} ({format_bytes(size)})"
        )

    def _on_file_send_progress(self, sent: int, total: int) -> None:
        self._file_send_progress.setMaximum(total)
        self._file_send_progress.setValue(sent)

    def _on_file_send_complete(self, filename: str) -> None:
        self._active_transfers = max(0, self._active_transfers - 1)
        self._file_send_progress.setVisible(False)
        self._file_speed_label.setText("")
        self._file_pause_btn.setEnabled(False)
        self._file_pause_btn.setText("Pause")
        self._file_cancel_btn.setEnabled(False)
        self._file_log.append(
            f"[{get_timestamp()}] File sent & SHA-256 verified: {filename}"
        )
        if self.db and self._current_send_file and os.path.isfile(self._current_send_file):
            try:
                from database.models import FileTransfer
                from database.repository import TransferRepository
                sz = os.path.getsize(self._current_send_file)
                TransferRepository(self.db).add(FileTransfer(
                    filename=filename,
                    file_size=sz,
                    direction="SEND",
                    peer_address=self._file_target_ip.text().strip(),
                    status="COMPLETED",
                    bytes_transferred=sz,
                ))
            except Exception:
                pass
        self.show_toast.emit(f"File sent: {filename}", "success")
        self._refresh_transfer_table()
        if self._file_queue:
            QTimer.singleShot(150, self._start_next_queued_transfer)

    def _on_file_speed(self, speed: float) -> None:
        self._file_speed_label.setText(f"Speed: {format_speed(speed)}")

    def _on_file_error(self, error: str) -> None:
        self._active_transfers = max(0, self._active_transfers - 1)
        self._file_send_progress.setVisible(False)
        self._file_recv_progress.setVisible(False)
        self._file_pause_btn.setEnabled(False)
        self._file_cancel_btn.setEnabled(False)
        self._file_log.append(f"[{get_timestamp()}] ERROR: {error}")
        self.show_toast.emit(error, "error")
        self._refresh_transfer_table()

    # ─── Refresh / Cleanup ───────────────────────────────────────

    def retranslate(self, _lang: str = "") -> None:
        if hasattr(self, "_lang_mgr") and hasattr(self, "_page_title_lbl"):
            tr_k = self._lang_mgr.tr_key
            self._page_title_lbl.setText(tr_k("connections.title"))
            if hasattr(self, "_chat_mute_btn"):
                self._chat_mute_btn.setText(tr_k("connections.chat_mute"))
                self._chat_block_btn.setText(tr_k("connections.chat_block"))
                self._chat_delete_btn.setText(tr_k("connections.chat_delete"))
                self._chat_filter_btn.setText(tr_k("connections.chat_filter"))

    def refresh(self) -> None:
        """Refresh active connections."""
        self._refresh_active()

    def cleanup(self) -> None:
        """Stop all network services."""
        if self._tcp_server.is_running:
            self._tcp_server.stop()
            self._tcp_server.wait(2000)

        if self._tcp_client.is_connected:
            self._tcp_client.disconnect_from_server()
            self._tcp_client.wait(2000)

        if self._udp_manager.is_running:
            self._udp_manager.stop()
            self._udp_manager.wait(2000)

        if self._file_server.isRunning():
            self._file_server.stop()
            self._file_server.wait(2000)

        if self._chat_server.isRunning():
            self._chat_server.stop()
            self._chat_server.wait(2000)

        if self._chat_client.is_connected:
            self._chat_client.disconnect_chat()
            self._chat_client.wait(2000)
