"""LAN Administrator management page with Dashboard, Member control, Policies, and Audit Logs."""
import logging
from typing import Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QHeaderView, QComboBox, QSpinBox, QCheckBox,
    QGroupBox, QFormLayout, QMessageBox, QFileDialog, QScrollArea,
    QGridLayout
)
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QBrush

from database.database import DatabaseManager
from database.models import Member, MemberResourcePolicy, GroupPolicy
from services.member_service import MemberService
from services.resource_policy_service import ResourcePolicyService
from services.chat_moderation_service import ChatModerationService
from services.block_service import BlockManagementService
from services.audit_service import AuditService
from services.device_service import DeviceService
from services.monitoring_service import MonitoringService
from network.traffic_monitor import TrafficMonitor
from utils.helpers import format_bytes, format_speed, get_timestamp
from ui.components import ConfirmationDialog, StatCard
from ui.dialogs.admin_dialogs import (
    AddMemberDialog, BlockMemberDialog, EditMemberDialog, PolicyEditDialog
)
from ui.resource_admin_panel import ResourceAdminPanel
from ui.themes import get_theme_manager

logger = logging.getLogger(__name__)


class AdminPage(QWidget):
    """Central administrative control page for LAN Manager."""

    show_toast = Signal(str, str)
    policy_changed = Signal(str, bool) # (username, allow_chat)

    def __init__(self, db: DatabaseManager,
                 device_service: DeviceService,
                 monitoring_service: MonitoringService,
                 traffic_monitor: TrafficMonitor,
                 parent=None):
        super().__init__(parent)
        self.db = db
        self.device_service = device_service
        self.mon_service = monitoring_service
        self.traffic_monitor = traffic_monitor

        # Admin services
        self.audit_service = AuditService(db)
        self.block_service = BlockManagementService(db, self.audit_service)
        self.policy_service = ResourcePolicyService(db, self.audit_service)
        self.chat_mod_service = ChatModerationService(db, self.audit_service)
        self.member_service = MemberService(db, self.audit_service)

        self._current_admin_user = "admin"

        self._setup_ui()

        # Auto-refresh timer for admin dashboard stats
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_dashboard_data)
        self._refresh_timer.start(5000)

        # Initial load
        self._refresh_all()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 0, 24, 24)
        layout.setSpacing(12)

        # Header
        self._page_title_lbl = QLabel("LAN Administrator")
        self._page_title_lbl.setObjectName("page_title")
        layout.addWidget(self._page_title_lbl)

        self._page_subtitle_lbl = QLabel("Central management | Member control | Resource quotas | Chat moderation | Audit trails")
        self._page_subtitle_lbl.setObjectName("page_subtitle")
        layout.addWidget(self._page_subtitle_lbl)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._create_dashboard_tab(), "Admin Dashboard")
        self.tabs.addTab(self._create_members_tab(), "Member Management")
        self.tabs.addTab(self._create_resource_policies_tab(), "Resource Allocation")
        self.tabs.addTab(self._create_group_policies_tab(), "Group Policies")
        self.resource_admin_panel = ResourceAdminPanel(self.db, actor_name=self._current_admin_user)
        self.tabs.addTab(self.resource_admin_panel, "Resource & Access Control")
        self.tabs.addTab(self._create_audit_logs_tab(), "Audit Logs")

        layout.addWidget(self.tabs, 1)

        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

    def retranslate(self, _lang: str = "") -> None:
        if not hasattr(self, "_lang_mgr") or not hasattr(self, "_page_title_lbl"):
            return
        tr_k = self._lang_mgr.tr_key
        self._page_title_lbl.setText(tr_k("admin.title"))
        self._page_subtitle_lbl.setText(tr_k("admin.subtitle"))
        self.tabs.setTabText(0, tr_k("admin.tab_dashboard"))
        self.tabs.setTabText(1, tr_k("admin.tab_members"))
        self.tabs.setTabText(2, tr_k("admin.tab_policies"))
        self.tabs.setTabText(3, tr_k("admin.tab_groups"))
        self.tabs.setTabText(4, tr_k("admin.tab_resources"))
        self.tabs.setTabText(5, tr_k("admin.tab_audit"))
        for card, tkey, skey in (
            (self.card_devices, "admin.kpi_devices", "admin.kpi_devices_sub"),
            (self.card_online_members, "admin.kpi_members", "admin.kpi_members_sub"),
            (self.card_blocked, "admin.kpi_blocked", "admin.kpi_blocked_sub"),
            (self.card_chat_muted, "admin.kpi_muted", "admin.kpi_muted_sub"),
            (self.card_tcp_conns, "admin.kpi_tcp", "admin.kpi_tcp_sub"),
            (self.card_lan_traffic, "admin.kpi_traffic", "admin.kpi_traffic_sub"),
        ):
            card.set_title(tr_k(tkey))
            card.set_subtitle(tr_k(skey))
        self._rec_title_lbl.setText(tr_k("admin.recent_events"))
        self._refresh_dash_btn.setText(tr_k("admin.refresh_dash"))
        self.recent_events_table.setHorizontalHeaderLabels([
            tr_k("admin.col_ts"), tr_k("admin.col_actor"), tr_k("admin.col_target"),
            tr_k("admin.col_action"), tr_k("admin.col_reason"), tr_k("admin.col_result"),
        ])
        self._add_member_btn.setText(tr_k("admin.btn_add_member"))
        self._edit_member_btn.setText(tr_k("admin.btn_edit_user"))
        self.disable_btn.setText(tr_k("admin.btn_disable_enable"))
        self._delete_member_btn.setText(tr_k("admin.btn_delete_user"))
        self._role_btn.setText(tr_k("admin.btn_change_role"))
        self.mute_btn.setText(tr_k("admin.btn_mute_unmute"))
        self.block_btn.setText(tr_k("admin.btn_block_unblock"))
        self._policy_btn.setText(tr_k("admin.btn_edit_policy"))
        if self.member_filter_status.count() > 0:
            self.member_filter_status.setItemText(0, tr_k("admin.filter_all_status"))
        self.member_search.setPlaceholderText(tr_k("admin.search_member_ph"))
        self._refresh_members_btn.setText(tr_k("common.refresh"))
        self._refresh_members_btn.setToolTip(tr_k("admin.refresh_members_tip"))
        self.members_table.setHorizontalHeaderLabels([
            "ID", tr_k("admin.col_username"), tr_k("admin.col_display_name"),
            tr_k("admin.col_role"), tr_k("admin.col_group"), tr_k("admin.col_status"),
            tr_k("admin.col_chat"), tr_k("admin.col_file_send"),
            tr_k("admin.col_last_ip"), tr_k("admin.col_last_seen"),
        ])
        self._pol_sel_lbl.setText(tr_k("admin.select_member"))
        self._reload_pol_btn.setText(tr_k("admin.reload"))
        self._pol_form_group.setTitle(tr_k("admin.grp_quotas"))
        self._lbl_pol_max_conns.setText(tr_k("admin.max_conns_concurrent"))
        self._lbl_pol_max_transfers.setText(tr_k("admin.max_transfers"))
        self._lbl_pol_max_file_size.setText(tr_k("admin.max_file_size"))
        self._lbl_pol_session_timeout.setText(tr_k("admin.session_timeout"))
        self.pol_session_timeout.setSuffix(tr_k("admin.suf_seconds"))
        self._pol_perm_group.setTitle(tr_k("admin.grp_services"))
        self.pol_chk_chat.setText(tr_k("admin.chk_chat"))
        self.pol_chk_send.setText(tr_k("admin.chk_send"))
        self.pol_chk_recv.setText(tr_k("admin.chk_recv"))
        self.pol_chk_tcp.setText(tr_k("admin.chk_tcp_cli"))
        self.pol_chk_tcp_srv.setText(tr_k("admin.chk_tcp_srv"))
        self.pol_chk_udp.setText(tr_k("admin.chk_udp"))
        self._reset_def_btn.setText(tr_k("admin.reset_to_group"))
        self._save_pol_btn.setText(tr_k("admin.save_apply_policy"))
        self._grp_sel_lbl.setText(tr_k("admin.select_group"))
        self._grp_form_group.setTitle(tr_k("admin.grp_default_limits"))
        self._lbl_grp_max_conns.setText(tr_k("admin.max_conns"))
        self._lbl_grp_max_transfers.setText(tr_k("admin.max_transfers"))
        self._lbl_grp_max_file_size.setText(tr_k("admin.max_file_size"))
        self._lbl_grp_session_timeout.setText(tr_k("admin.session_timeout"))
        self.grp_session_timeout.setSuffix(tr_k("admin.suf_sec"))
        self._grp_perm_group.setTitle(tr_k("admin.grp_service_defaults"))
        self.grp_chk_chat.setText(tr_k("admin.chk_chat"))
        self.grp_chk_send.setText(tr_k("admin.chk_send"))
        self.grp_chk_recv.setText(tr_k("admin.chk_recv"))
        self.grp_chk_tcp.setText(tr_k("admin.chk_tcp_cli_short"))
        self.grp_chk_tcp_srv.setText(tr_k("admin.chk_tcp_srv_short"))
        self.grp_chk_udp.setText(tr_k("admin.chk_udp"))
        self._save_grp_btn.setText(tr_k("admin.save_group_policy"))
        if self.audit_action_filter.count() > 0:
            self.audit_action_filter.setItemText(0, tr_k("admin.audit_all_actions"))
        self.audit_search.setPlaceholderText(tr_k("admin.audit_search_ph"))
        self._refresh_audit_btn.setText(tr_k("admin.audit_refresh"))
        self._export_audit_btn.setText(tr_k("admin.audit_export"))
        self.audit_table.setHorizontalHeaderLabels([
            "ID", tr_k("admin.col_ts"), tr_k("admin.col_actor"),
            tr_k("admin.col_target"), tr_k("admin.col_action"),
            tr_k("admin.col_old_val"), tr_k("admin.col_new_val"),
            tr_k("admin.col_reason_result"),
        ])
        if self.pol_member_combo.count() > 0:
            self._load_selected_member_policy()
        else:
            self.pol_origin_label.setText(tr_k("admin.origin_empty"))

    # ─── TAB 1: Admin Dashboard ──────────────────────────────────────────

    def _create_dashboard_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(16)

        # Summary KPI Cards
        cards_layout = QGridLayout()
        cards_layout.setSpacing(12)

        t = get_theme_manager().tokens
        self.card_devices = StatCard("DISCOVERED DEVICES", "0", subtitle="Discovered hosts", accent_color=t.info)
        self.card_online_members = StatCard("CONNECTED MEMBERS", "0 / 0", subtitle="Online accounts", accent_color=t.success)
        self.card_blocked = StatCard("BLOCKED MEMBERS", "0", subtitle="Restricted access", accent_color=t.danger)
        self.card_chat_muted = StatCard("CHAT RESTRICTED", "0", subtitle="Muted from chat", accent_color=t.warning)
        self.card_tcp_conns = StatCard("ACTIVE TCP CONNS", "0", subtitle="Open sockets", accent_color=t.primary)
        self.card_lan_traffic = StatCard("TOTAL LAN TRAFFIC", "0 B", subtitle="Cumulative I/O", accent_color=t.info)

        cards_layout.addWidget(self.card_devices, 0, 0)
        cards_layout.addWidget(self.card_online_members, 0, 1)
        cards_layout.addWidget(self.card_blocked, 0, 2)
        cards_layout.addWidget(self.card_chat_muted, 1, 0)
        cards_layout.addWidget(self.card_tcp_conns, 1, 1)
        cards_layout.addWidget(self.card_lan_traffic, 1, 2)

        layout.addLayout(cards_layout)

        # Recent Admin Events Header & Controls
        rec_header = QHBoxLayout()
        self._rec_title_lbl = QLabel("Recent Administrative Events")
        self._rec_title_lbl.setObjectName("card_title")
        rec_header.addWidget(self._rec_title_lbl)

        rec_header.addStretch()

        self._refresh_dash_btn = QPushButton("Refresh Dashboard")
        self._refresh_dash_btn.clicked.connect(self._refresh_dashboard_data)
        rec_header.addWidget(self._refresh_dash_btn)

        layout.addLayout(rec_header)

        # Recent events table
        self.recent_events_table = QTableWidget()
        self.recent_events_table.setColumnCount(6)
        self.recent_events_table.setHorizontalHeaderLabels([
            "Timestamp", "Actor", "Target", "Action", "Reason", "Result"
        ])
        self.recent_events_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.recent_events_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.recent_events_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.recent_events_table.setMinimumHeight(240)
        layout.addWidget(self.recent_events_table)

        scroll.setWidget(widget)
        return scroll

    # ─── TAB 2: Member Management ────────────────────────────────────────

    def _create_members_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Controls & Filters
        controls = QHBoxLayout()

        self._add_member_btn = QPushButton("Add Member")
        self._add_member_btn.setObjectName("primary_button")
        self._add_member_btn.clicked.connect(self._on_add_member)
        controls.addWidget(self._add_member_btn)

        self._edit_member_btn = QPushButton("Edit User")
        self._edit_member_btn.clicked.connect(self._on_edit_member)
        controls.addWidget(self._edit_member_btn)

        self.disable_btn = QPushButton("Disable / Enable")
        self.disable_btn.clicked.connect(self._on_toggle_disable_member)
        controls.addWidget(self.disable_btn)

        self._delete_member_btn = QPushButton("Delete User")
        self._delete_member_btn.setProperty("variant", "danger")
        self._delete_member_btn.clicked.connect(self._on_delete_member)
        controls.addWidget(self._delete_member_btn)

        self._role_btn = QPushButton("Change Role")
        self._role_btn.clicked.connect(self._on_change_role)
        controls.addWidget(self._role_btn)

        self.mute_btn = QPushButton("Mute / Unmute Chat")
        self.mute_btn.clicked.connect(self._on_toggle_chat_mute)
        controls.addWidget(self.mute_btn)

        self.block_btn = QPushButton("Block / Unblock")
        self.block_btn.setObjectName("danger_button")
        self.block_btn.setProperty("variant", "danger")
        self.block_btn.clicked.connect(self._on_block_unblock)
        controls.addWidget(self.block_btn)

        self._policy_btn = QPushButton("Edit Policy")
        self._policy_btn.clicked.connect(self._on_edit_member_policy)
        controls.addWidget(self._policy_btn)

        controls.addStretch()

        self.member_filter_status = QComboBox()
        self.member_filter_status.addItem("All Status", "ALL")
        for st in ("ONLINE", "OFFLINE", "BLOCKED", "DISABLED"):
            self.member_filter_status.addItem(st, st)
        self.member_filter_status.currentIndexChanged.connect(self._refresh_members_table)
        controls.addWidget(self.member_filter_status)

        self.member_search = QLineEdit()
        self.member_search.setPlaceholderText("Search member/IP...")
        self.member_search.textChanged.connect(self._refresh_members_table)
        controls.addWidget(self.member_search)

        self._refresh_members_btn = QPushButton("Refresh")
        self._refresh_members_btn.setToolTip("Refresh member list")
        self._refresh_members_btn.clicked.connect(self._refresh_members_table)
        controls.addWidget(self._refresh_members_btn)

        layout.addLayout(controls)

        # Members Table
        self.members_table = QTableWidget()
        self.members_table.setColumnCount(10)
        self.members_table.setHorizontalHeaderLabels([
            "ID", "Username", "Display Name", "Role", "Group", "Status",
            "Chat Access", "File Send", "Last IP", "Last Seen"
        ])
        self.members_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.members_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.members_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.members_table.setSelectionMode(QTableWidget.SingleSelection)
        layout.addWidget(self.members_table, 1)

        return widget

    # ─── TAB 3: Resource Allocation ──────────────────────────────────────

    def _create_resource_policies_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # Member Selection
        sel_row = QHBoxLayout()
        self._pol_sel_lbl = QLabel("Select Member:")
        self._pol_sel_lbl.setFixedWidth(120)
        sel_row.addWidget(self._pol_sel_lbl)

        self.pol_member_combo = QComboBox()
        self.pol_member_combo.currentIndexChanged.connect(self._on_policy_member_selected)
        sel_row.addWidget(self.pol_member_combo, 1)

        self._reload_pol_btn = QPushButton("Reload")
        self._reload_pol_btn.clicked.connect(self._load_selected_member_policy)
        sel_row.addWidget(self._reload_pol_btn)

        layout.addLayout(sel_row)

        self.pol_origin_label = QLabel("Effective Policy Source: —")
        self.pol_origin_label.setStyleSheet(f"color: {get_theme_manager().tokens.info}; font-weight: bold;")
        layout.addWidget(self.pol_origin_label)

        # Limits Form
        self._pol_form_group = QGroupBox("Quotas & Session Limits")
        form = QFormLayout(self._pol_form_group)
        form.setSpacing(12)

        self.pol_max_conns = QSpinBox()
        self.pol_max_conns.setRange(1, 100)
        self._lbl_pol_max_conns = QLabel("Max Concurrent Connections:")
        form.addRow(self._lbl_pol_max_conns, self.pol_max_conns)

        self.pol_max_transfers = QSpinBox()
        self.pol_max_transfers.setRange(1, 20)
        self._lbl_pol_max_transfers = QLabel("Max Concurrent Transfers:")
        form.addRow(self._lbl_pol_max_transfers, self.pol_max_transfers)

        self.pol_max_file_size = QSpinBox()
        self.pol_max_file_size.setRange(1, 10240)
        self.pol_max_file_size.setSuffix(" MB")
        self._lbl_pol_max_file_size = QLabel("Max File Size:")
        form.addRow(self._lbl_pol_max_file_size, self.pol_max_file_size)

        self.pol_session_timeout = QSpinBox()
        self.pol_session_timeout.setRange(60, 604800)
        self.pol_session_timeout.setSuffix(" seconds")
        self._lbl_pol_session_timeout = QLabel("Session Timeout:")
        form.addRow(self._lbl_pol_session_timeout, self.pol_session_timeout)

        layout.addWidget(self._pol_form_group)

        # Permissions Group
        self._pol_perm_group = QGroupBox("Service Restrictions")
        perm_layout = QVBoxLayout(self._pol_perm_group)
        perm_layout.setSpacing(8)

        self.pol_chk_chat = QCheckBox("Allow LAN Chat")
        perm_layout.addWidget(self.pol_chk_chat)

        self.pol_chk_send = QCheckBox("Allow File Sending")
        perm_layout.addWidget(self.pol_chk_send)

        self.pol_chk_recv = QCheckBox("Allow File Receiving")
        perm_layout.addWidget(self.pol_chk_recv)

        self.pol_chk_tcp = QCheckBox("Allow TCP Client Connection")
        perm_layout.addWidget(self.pol_chk_tcp)

        self.pol_chk_tcp_srv = QCheckBox("Allow Hosting TCP Server")
        perm_layout.addWidget(self.pol_chk_tcp_srv)

        self.pol_chk_udp = QCheckBox("Allow UDP Messaging")
        perm_layout.addWidget(self.pol_chk_udp)

        layout.addWidget(self._pol_perm_group)

        # Action Buttons
        btn_layout = QHBoxLayout()

        self._reset_def_btn = QPushButton("Reset to Group Default")
        self._reset_def_btn.clicked.connect(self._on_reset_member_policy)
        btn_layout.addWidget(self._reset_def_btn)

        btn_layout.addStretch()

        self._save_pol_btn = QPushButton("Save & Apply Policy")
        self._save_pol_btn.setObjectName("primary_button")
        self._save_pol_btn.clicked.connect(self._on_save_member_policy)
        btn_layout.addWidget(self._save_pol_btn)

        layout.addLayout(btn_layout)
        layout.addStretch()

        scroll.setWidget(widget)
        return scroll

    # ─── TAB 4: Group Policies ───────────────────────────────────────────

    def _create_group_policies_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        sel_row = QHBoxLayout()
        self._grp_sel_lbl = QLabel("Select Group:")
        self._grp_sel_lbl.setFixedWidth(120)
        sel_row.addWidget(self._grp_sel_lbl)

        self.grp_combo = QComboBox()
        self.grp_combo.currentIndexChanged.connect(self._on_group_selected)
        sel_row.addWidget(self.grp_combo, 1)

        layout.addLayout(sel_row)

        # Group form
        self._grp_form_group = QGroupBox("Group Default Limits")
        form = QFormLayout(self._grp_form_group)
        form.setSpacing(12)

        self.grp_max_conns = QSpinBox()
        self.grp_max_conns.setRange(1, 100)
        self._lbl_grp_max_conns = QLabel("Max Connections:")
        form.addRow(self._lbl_grp_max_conns, self.grp_max_conns)

        self.grp_max_transfers = QSpinBox()
        self.grp_max_transfers.setRange(1, 20)
        self._lbl_grp_max_transfers = QLabel("Max Concurrent Transfers:")
        form.addRow(self._lbl_grp_max_transfers, self.grp_max_transfers)

        self.grp_max_file_size = QSpinBox()
        self.grp_max_file_size.setRange(1, 10240)
        self.grp_max_file_size.setSuffix(" MB")
        self._lbl_grp_max_file_size = QLabel("Max File Size:")
        form.addRow(self._lbl_grp_max_file_size, self.grp_max_file_size)

        self.grp_session_timeout = QSpinBox()
        self.grp_session_timeout.setRange(60, 604800)
        self.grp_session_timeout.setSuffix(" sec")
        self._lbl_grp_session_timeout = QLabel("Session Timeout:")
        form.addRow(self._lbl_grp_session_timeout, self.grp_session_timeout)

        layout.addWidget(self._grp_form_group)

        self._grp_perm_group = QGroupBox("Group Service Defaults")
        perm_layout = QVBoxLayout(self._grp_perm_group)

        self.grp_chk_chat = QCheckBox("Allow LAN Chat")
        perm_layout.addWidget(self.grp_chk_chat)

        self.grp_chk_send = QCheckBox("Allow File Sending")
        perm_layout.addWidget(self.grp_chk_send)

        self.grp_chk_recv = QCheckBox("Allow File Receiving")
        perm_layout.addWidget(self.grp_chk_recv)

        self.grp_chk_tcp = QCheckBox("Allow TCP Client")
        perm_layout.addWidget(self.grp_chk_tcp)

        self.grp_chk_tcp_srv = QCheckBox("Allow TCP Server")
        perm_layout.addWidget(self.grp_chk_tcp_srv)

        self.grp_chk_udp = QCheckBox("Allow UDP Messaging")
        perm_layout.addWidget(self.grp_chk_udp)

        layout.addWidget(self._grp_perm_group)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self._save_grp_btn = QPushButton("Save Group Policy")
        self._save_grp_btn.setObjectName("primary_button")
        self._save_grp_btn.clicked.connect(self._on_save_group_policy)
        btn_row.addWidget(self._save_grp_btn)

        layout.addLayout(btn_row)
        layout.addStretch()

        scroll.setWidget(widget)
        return scroll

    # ─── TAB 5: Audit Logs ───────────────────────────────────────────────

    def _create_audit_logs_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # Filters
        controls = QHBoxLayout()

        self.audit_action_filter = QComboBox()
        self.audit_action_filter.addItem("All Actions", "ALL")
        for act in (
            "LOGIN", "LOGOUT", "MEMBER_REGISTER",
            "CHANGE_ROLE", "CHANGE_GROUP", "UPDATE_MEMBER_POLICY",
            "CHAT_BAN", "CHAT_UNBAN", "BLOCK_PERMANENT", "BLOCK_TEMPORARY",
            "UNBLOCK", "FILE_TRANSFER_BLOCKED", "FILE_TRANSFER_REJECTED"
        ):
            self.audit_action_filter.addItem(act, act)
        self.audit_action_filter.currentIndexChanged.connect(self._refresh_audit_logs_table)
        controls.addWidget(self.audit_action_filter)

        self.audit_search = QLineEdit()
        self.audit_search.setPlaceholderText("Search actor, target, reason...")
        self.audit_search.textChanged.connect(self._refresh_audit_logs_table)
        controls.addWidget(self.audit_search)

        self._refresh_audit_btn = QPushButton("Refresh Logs")
        self._refresh_audit_btn.clicked.connect(self._refresh_audit_logs_table)
        controls.addWidget(self._refresh_audit_btn)

        self._export_audit_btn = QPushButton("Export to File")
        self._export_audit_btn.clicked.connect(self._on_export_audit_logs)
        controls.addWidget(self._export_audit_btn)

        layout.addLayout(controls)

        # Audit Table
        self.audit_table = QTableWidget()
        self.audit_table.setColumnCount(8)
        self.audit_table.setHorizontalHeaderLabels([
            "ID", "Timestamp", "Actor", "Target", "Action", "Old Value", "New Value", "Reason / Result"
        ])
        self.audit_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.audit_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.audit_table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.audit_table, 1)

        return widget

    # ─── Refresh & Data Handlers ─────────────────────────────────────────

    def _refresh_all(self) -> None:
        """Refresh all tabs."""
        self._refresh_dashboard_data()
        self._refresh_members_table()
        self._populate_group_combos()
        self._refresh_audit_logs_table()

    def _refresh_dashboard_data(self) -> None:
        """Update KPI stats and recent events table."""
        try:
            # 1. Total devices
            dev_stats = self.device_service.get_statistics()
            self.card_devices.set_value(str(dev_stats.get('total', 0)))

            # 2. Member stats
            mem_stats = self.member_service.get_member_stats()
            online_str = f"{mem_stats['online']} / {mem_stats['total']}"
            self.card_online_members.set_value(online_str)
            self.card_blocked.set_value(str(mem_stats['blocked']))
            self.card_chat_muted.set_value(str(mem_stats['chat_restricted']))

            # 3. Active TCP Connections
            tcp_conns = len(self.mon_service.get_active_connections("TCP"))
            self.card_tcp_conns.set_value(str(tcp_conns))

            # 4. Total LAN Traffic
            traffic = self.traffic_monitor.get_current_stats()
            total_bytes = traffic.bytes_sent + traffic.bytes_recv
            self.card_lan_traffic.set_value(format_bytes(total_bytes))

            # 5. Recent events feed
            logs = self.audit_service.get_recent_logs(limit=25)
            self.recent_events_table.setRowCount(0)
            for r in logs:
                row = self.recent_events_table.rowCount()
                self.recent_events_table.insertRow(row)
                self.recent_events_table.setItem(row, 0, QTableWidgetItem(r.created_at))
                self.recent_events_table.setItem(row, 1, QTableWidgetItem(r.actor_name))
                self.recent_events_table.setItem(row, 2, QTableWidgetItem(r.target_name))
                self.recent_events_table.setItem(row, 3, QTableWidgetItem(r.action))
                self.recent_events_table.setItem(row, 4, QTableWidgetItem(r.reason))

                res_item = QTableWidgetItem(r.result)
                t = get_theme_manager().tokens
                res_color = t.success if r.result == "SUCCESS" else t.danger
                res_item.setForeground(QBrush(QColor(res_color)))
                self.recent_events_table.setItem(row, 5, res_item)

        except Exception as e:
            logger.error("Error refreshing admin dashboard: %s", e)

    def _refresh_members_table(self) -> None:
        """Fetch and populate members table."""
        try:
            status_code = self.member_filter_status.currentData() or "ALL"
            status = None if status_code == "ALL" else status_code
            search = self.member_search.text().strip() or None

            members = self.member_service.get_all_members(search=search, status=status)

            self.members_table.setRowCount(0)
            self.pol_member_combo.blockSignals(True)
            self.pol_member_combo.clear()

            for m in members:
                row = self.members_table.rowCount()
                self.members_table.insertRow(row)

                self.members_table.setItem(row, 0, QTableWidgetItem(str(m.id)))
                self.members_table.setItem(row, 1, QTableWidgetItem(m.username))
                self.members_table.setItem(row, 2, QTableWidgetItem(m.display_name))

                from ui.components import StatusBadge

                # Role badge
                role_badge = StatusBadge(m.role_name, "ADMIN" if m.role_id == 1 else "MEMBER")
                self.members_table.setCellWidget(row, 3, role_badge)

                self.members_table.setItem(row, 4, QTableWidgetItem(m.group_name))

                # Status badge
                status_text = "BLOCKED" if m.is_blocked else m.status
                status_badge = StatusBadge(status_text, status_text)
                self.members_table.setCellWidget(row, 5, status_badge)

                # Chat Status badge
                chat_text = "MUTED" if m.is_chat_banned else "ALLOWED"
                chat_badge = StatusBadge(chat_text, chat_text)
                self.members_table.setCellWidget(row, 6, chat_badge)

                # Effective policy file send status
                eff_pol = self.policy_service.get_effective_policy(m.id)
                send_text = "ALLOWED" if eff_pol.allow_file_send else "RESTRICTED"
                send_badge = StatusBadge(send_text, send_text)
                self.members_table.setCellWidget(row, 7, send_badge)

                # Monospace IP
                ip_item = QTableWidgetItem(m.last_ip or "—")
                ip_item.setFont(QFont("Consolas", 10))
                ip_item.setForeground(QBrush(QColor(get_theme_manager().tokens.info)))
                self.members_table.setItem(row, 8, ip_item)

                self.members_table.setItem(row, 9, QTableWidgetItem(m.last_seen or "—"))

                # Populate policy dropdown
                self.pol_member_combo.addItem(f"{m.username} ({m.display_name})", m.id)

            self.pol_member_combo.blockSignals(False)
            if self.pol_member_combo.count() > 0:
                self._load_selected_member_policy()

        except Exception as e:
            logger.error("Error refreshing members table: %s", e)

    def _populate_group_combos(self) -> None:
        """Populate groups combo box."""
        groups = self.policy_service.get_all_groups()
        self.grp_combo.blockSignals(True)
        self.grp_combo.clear()
        for g in groups:
            self.grp_combo.addItem(f"{g.name} - {g.description}", g.id)
        self.grp_combo.blockSignals(False)
        if self.grp_combo.count() > 0:
            self._on_group_selected(0)

    def _refresh_audit_logs_table(self) -> None:
        """Populate audit logs table."""
        try:
            action_code = self.audit_action_filter.currentData() or "ALL"
            action = None if action_code == "ALL" else action_code
            search = self.audit_search.text().strip() or None

            logs = self.audit_service.get_recent_logs(limit=200, action=action, search=search)
            self.audit_table.setRowCount(0)

            for l in logs:
                row = self.audit_table.rowCount()
                self.audit_table.insertRow(row)

                self.audit_table.setItem(row, 0, QTableWidgetItem(str(l.id)))
                self.audit_table.setItem(row, 1, QTableWidgetItem(l.created_at))
                self.audit_table.setItem(row, 2, QTableWidgetItem(l.actor_name))
                self.audit_table.setItem(row, 3, QTableWidgetItem(l.target_name))
                self.audit_table.setItem(row, 4, QTableWidgetItem(l.action))
                self.audit_table.setItem(row, 5, QTableWidgetItem(l.old_value))
                self.audit_table.setItem(row, 6, QTableWidgetItem(l.new_value))

                reason_text = f"{l.reason} [{l.result}]"
                res_item = QTableWidgetItem(reason_text)
                t = get_theme_manager().tokens
                res_color = t.success if l.result == "SUCCESS" else t.danger
                res_item.setForeground(QBrush(QColor(res_color)))
                self.audit_table.setItem(row, 7, res_item)

        except Exception as e:
            logger.error("Error refreshing audit logs table: %s", e)

    # ─── Member Actions ──────────────────────────────────────────────────

    def _get_selected_member(self) -> Optional[Member]:
        selected_rows = self.members_table.selectedItems()
        if not selected_rows:
            QMessageBox.information(
                self,
                self._lang_mgr.tr_key("admin.sel_req_title"),
                self._lang_mgr.tr_key("admin.sel_req_msg"),
            )
            return None
        row = selected_rows[0].row()
        member_id = int(self.members_table.item(row, 0).text())
        return self.member_service.get_member(member_id)

    def _on_add_member(self) -> None:
        dlg = AddMemberDialog(self)
        if dlg.exec():
            username, display_name, password, role_id, group_id = dlg.get_data()
            success, msg, member = self.member_service.register_member(
                username=username,
                display_name=display_name,
                password=password,
                role_id=role_id,
                group_id=group_id,
                actor_name=self._current_admin_user
            )
            if success:
                self.show_toast.emit(self._lang_mgr.tr_key("admin.member_created", user=username), "success")
                self._refresh_members_table()
                self._refresh_dashboard_data()
            else:
                self.show_toast.emit(msg, "error")

    def _on_edit_member(self) -> None:
        member = self._get_selected_member()
        if not member:
            return
        dlg = EditMemberDialog(member, parent=self)
        if dlg.exec():
            data = dlg.get_data()
            ok, msg = self.member_service.edit_member(
                actor_name=self._current_admin_user,
                member_id=member.id,
                display_name=data["display_name"],
                new_password=data["new_password"] or None,
                status=data["status"],
            )
            self.show_toast.emit(msg, "success" if ok else "error")
            if ok:
                self._refresh_members_table()
                self._refresh_dashboard_data()

    def _on_toggle_disable_member(self) -> None:
        member = self._get_selected_member()
        if not member:
            return
        is_disabled = (member.status or "").upper() == "DISABLED"
        tr_k = self._lang_mgr.tr_key
        target_action = tr_k("common.enable" if is_disabled else "common.disable")
        dlg = ConfirmationDialog(
            tr_k("admin.toggle_disable_title", action=target_action),
            tr_k("admin.toggle_disable_msg", action=target_action.lower(), user=member.username),
            confirm_label=target_action,
            danger=not is_disabled,
            parent=self,
        )
        if dlg.exec():
            ok, msg = self.member_service.set_member_disabled(
                actor_name=self._current_admin_user,
                member_id=member.id,
                disabled=not is_disabled,
            )
            self.show_toast.emit(msg, "success" if ok else "error")
            if ok:
                self._refresh_members_table()
                self._refresh_dashboard_data()

    def _on_delete_member(self) -> None:
        member = self._get_selected_member()
        if not member:
            return
        tr_k = self._lang_mgr.tr_key
        dlg = ConfirmationDialog(
            tr_k("admin.delete_member_title"),
            tr_k("admin.delete_member_msg", user=member.username),
            confirm_label=tr_k("common.delete"),
            danger=True,
            parent=self,
        )
        if dlg.exec():
            ok, msg = self.member_service.delete_member(
                actor_name=self._current_admin_user,
                member_id=member.id,
            )
            self.show_toast.emit(msg, "success" if ok else "error")
            if ok:
                self._refresh_members_table()
                self._refresh_dashboard_data()

    def _on_change_role(self) -> None:
        member = self._get_selected_member()
        if not member:
            return

        new_role = 2 if member.role_id == 1 else 1
        tr_k = self._lang_mgr.tr_key
        new_role_name = tr_k("admin_dlg.role_member" if new_role == 2 else "admin_dlg.role_admin")

        reply = QMessageBox.question(
            self, tr_k("admin.change_role_title"),
            tr_k("admin.change_role_msg", user=member.username, role=new_role_name),
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            success, msg = self.member_service.assign_role(
                self._current_admin_user, member.id, new_role
            )
            if success:
                self.show_toast.emit(msg, "success")
                self._refresh_members_table()
                self._refresh_dashboard_data()
            else:
                self.show_toast.emit(msg, "error")

    def _on_toggle_chat_mute(self) -> None:
        member = self._get_selected_member()
        if not member:
            return

        if member.is_chat_banned:
            # Unban
            success, msg = self.chat_mod_service.unban_chat(self._current_admin_user, member.id)
            allow_chat = True
        else:
            # Ban
            success, msg = self.chat_mod_service.ban_chat(self._current_admin_user, member.id, "Administrative mute")
            allow_chat = False

        if success:
            self.show_toast.emit(msg, "success")
            self.policy_changed.emit(member.username, allow_chat)
            self._refresh_members_table()
            self._refresh_dashboard_data()
        else:
            self.show_toast.emit(msg, "error")

    def _on_block_unblock(self) -> None:
        member = self._get_selected_member()
        if not member:
            return

        if member.is_blocked:
            # Unblock
            tr_k = self._lang_mgr.tr_key
            reply = QMessageBox.question(
                self, tr_k("admin.unblock_title"),
                tr_k("admin.unblock_msg", user=member.username),
                QMessageBox.Yes | QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                success, msg = self.block_service.unblock_member(self._current_admin_user, member.id)
                if success:
                    self.show_toast.emit(msg, "success")
                    self._refresh_members_table()
                    self._refresh_dashboard_data()
                else:
                    self.show_toast.emit(msg, "error")
        else:
            # Block
            dlg = BlockMemberDialog(member.username, self)
            if dlg.exec():
                b_type, duration, reason = dlg.get_data()
                success, msg = self.block_service.block_member(
                    actor_name=self._current_admin_user,
                    member_id=member.id,
                    reason=reason,
                    block_type=b_type,
                    duration_minutes=duration
                )
                if success:
                    self.show_toast.emit(msg, "warning")
                    self.policy_changed.emit(member.username, False)
                    self._refresh_members_table()
                    self._refresh_dashboard_data()
                else:
                    self.show_toast.emit(msg, "error")

    def _on_edit_member_policy(self) -> None:
        member = self._get_selected_member()
        if not member:
            return

        eff_pol = self.policy_service.get_effective_policy(member.id)
        dlg = PolicyEditDialog(
            self._lang_mgr.tr_key("admin.policy_dlg_member_prefix", user=member.username), eff_pol, self
        )
        if dlg.exec():
            if dlg.reset_requested:
                success, msg = self.policy_service.reset_to_group_default(self._current_admin_user, member.id)
            else:
                updated_pol = dlg.get_updated_policy()
                success, msg = self.policy_service.set_member_policy(self._current_admin_user, updated_pol)

            if success:
                self.show_toast.emit(msg, "success")
                self.policy_changed.emit(member.username, eff_pol.allow_chat)
                self._refresh_members_table()
            else:
                self.show_toast.emit(msg, "error")

    # ─── Policy Tab Actions ──────────────────────────────────────────────

    def _on_policy_member_selected(self, idx: int) -> None:
        self._load_selected_member_policy()

    def _load_selected_member_policy(self) -> None:
        member_id = self.pol_member_combo.currentData()
        if not member_id:
            return

        custom_pol = self.policy_service.get_member_custom_policy(member_id)
        eff_pol = self.policy_service.get_effective_policy(member_id)

        t = get_theme_manager().tokens
        if custom_pol:
            self.pol_origin_label.setText(self._lang_mgr.tr_key("admin.origin_custom"))
            self.pol_origin_label.setStyleSheet(f"color: {t.info}; font-weight: bold;")
        else:
            self.pol_origin_label.setText(self._lang_mgr.tr_key("admin.origin_group", by=eff_pol.updated_by))
            self.pol_origin_label.setStyleSheet(f"color: {t.success}; font-weight: bold;")

        self.pol_max_conns.setValue(eff_pol.max_connections)
        self.pol_max_transfers.setValue(eff_pol.max_concurrent_transfers)
        self.pol_max_file_size.setValue(max(1, int(eff_pol.max_file_size / (1024 * 1024))))
        self.pol_session_timeout.setValue(eff_pol.session_timeout)

        self.pol_chk_chat.setChecked(eff_pol.allow_chat)
        self.pol_chk_send.setChecked(eff_pol.allow_file_send)
        self.pol_chk_recv.setChecked(eff_pol.allow_file_receive)
        self.pol_chk_tcp.setChecked(eff_pol.allow_tcp_client)
        self.pol_chk_tcp_srv.setChecked(eff_pol.allow_tcp_server)
        self.pol_chk_udp.setChecked(eff_pol.allow_udp)

    def _on_save_member_policy(self) -> None:
        member_id = self.pol_member_combo.currentData()
        if not member_id:
            return

        policy = MemberResourcePolicy(
            member_id=member_id,
            max_connections=self.pol_max_conns.value(),
            max_concurrent_transfers=self.pol_max_transfers.value(),
            max_file_size=self.pol_max_file_size.value() * 1024 * 1024,
            max_transfer_rate=0,
            allow_chat=self.pol_chk_chat.isChecked(),
            allow_file_send=self.pol_chk_send.isChecked(),
            allow_file_receive=self.pol_chk_recv.isChecked(),
            allow_tcp_client=self.pol_chk_tcp.isChecked(),
            allow_tcp_server=self.pol_chk_tcp_srv.isChecked(),
            allow_udp=self.pol_chk_udp.isChecked(),
            session_timeout=self.pol_session_timeout.value(),
            updated_by=self._current_admin_user
        )
        success, msg = self.policy_service.set_member_policy(self._current_admin_user, policy)
        if success:
            self.show_toast.emit(msg, "success")
            member = self.member_service.get_member(member_id)
            if member:
                self.policy_changed.emit(member.username, policy.allow_chat)
            self._load_selected_member_policy()
            self._refresh_members_table()
        else:
            self.show_toast.emit(msg, "error")

    def _on_reset_member_policy(self) -> None:
        member_id = self.pol_member_combo.currentData()
        if not member_id:
            return

        success, msg = self.policy_service.reset_to_group_default(self._current_admin_user, member_id)
        if success:
            self.show_toast.emit(msg, "success")
            self._load_selected_member_policy()
            self._refresh_members_table()
        else:
            self.show_toast.emit(msg, "error")

    # ─── Group Tab Actions ───────────────────────────────────────────────

    def _on_group_selected(self, idx: int) -> None:
        group_id = self.grp_combo.currentData()
        if not group_id:
            return

        grp_pol = self.policy_service.get_group_policy(group_id)
        if grp_pol:
            self.grp_max_conns.setValue(grp_pol.max_connections)
            self.grp_max_transfers.setValue(grp_pol.max_concurrent_transfers)
            self.grp_max_file_size.setValue(max(1, int(grp_pol.max_file_size / (1024 * 1024))))
            self.grp_session_timeout.setValue(grp_pol.session_timeout)

            self.grp_chk_chat.setChecked(grp_pol.allow_chat)
            self.grp_chk_send.setChecked(grp_pol.allow_file_send)
            self.grp_chk_recv.setChecked(grp_pol.allow_file_receive)
            self.grp_chk_tcp.setChecked(grp_pol.allow_tcp_client)
            self.grp_chk_tcp_srv.setChecked(grp_pol.allow_tcp_server)
            self.grp_chk_udp.setChecked(grp_pol.allow_udp)

    def _on_save_group_policy(self) -> None:
        group_id = self.grp_combo.currentData()
        if not group_id:
            return

        policy = GroupPolicy(
            group_id=group_id,
            max_connections=self.grp_max_conns.value(),
            max_concurrent_transfers=self.grp_max_transfers.value(),
            max_file_size=self.grp_max_file_size.value() * 1024 * 1024,
            max_transfer_rate=0,
            allow_chat=self.grp_chk_chat.isChecked(),
            allow_file_send=self.grp_chk_send.isChecked(),
            allow_file_receive=self.grp_chk_recv.isChecked(),
            allow_tcp_client=self.grp_chk_tcp.isChecked(),
            allow_tcp_server=self.grp_chk_tcp_srv.isChecked(),
            allow_udp=self.grp_chk_udp.isChecked(),
            session_timeout=self.grp_session_timeout.value()
        )
        success, msg = self.policy_service.set_group_policy(self._current_admin_user, policy)
        if success:
            self.show_toast.emit(msg, "success")
            self._refresh_members_table()
        else:
            self.show_toast.emit(msg, "error")

    # ─── Audit Log Export ────────────────────────────────────────────────

    def _on_export_audit_logs(self) -> None:
        tr_k = self._lang_mgr.tr_key
        path, _ = QFileDialog.getSaveFileName(
            self, tr_k("admin.export_audit_title"), "audit_logs.txt", tr_k("admin.export_audit_filter")
        )
        if not path:
            return

        try:
            logs = self.audit_service.get_recent_logs(limit=1000)
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"=== LAN CONNECTION MANAGER AUDIT LOG EXPORT ===\n")
                f.write(f"Exported at: {get_timestamp()}\n")
                f.write(f"Total entries: {len(logs)}\n\n")
                f.write(f"{'TIME':<20} | {'ACTOR':<15} | {'TARGET':<15} | {'ACTION':<22} | {'RESULT':<8} | REASON\n")
                f.write("-" * 100 + "\n")
                for r in logs:
                    f.write(f"{r.created_at:<20} | {r.actor_name:<15} | {r.target_name:<15} | {r.action:<22} | {r.result:<8} | {r.reason}\n")

            self.show_toast.emit(tr_k("admin.export_audit_ok"), "success")
        except Exception as e:
            self.show_toast.emit(tr_k("admin.export_audit_fail", error=str(e)), "error")

    def cleanup(self) -> None:
        """Stop admin refresh timer cleanly."""
        if hasattr(self, "_refresh_timer") and self._refresh_timer.isActive():
            self._refresh_timer.stop()
