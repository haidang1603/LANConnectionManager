"""
ui/resource_admin_panel.py - Phase 04 Administration Dashboard panels for
Resource Overview, Connection Sessions, File Transfers, Unified Policies,
and User Resource Summaries.
"""

from __future__ import annotations

import json
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.constants import PolicyScope, PolicyType
from app.i18n import get_language_manager
from database.database import DatabaseManager
from database.models import ResourcePolicy
from database.repository import TransferUsageRepository
from services.connection_limit_service import ConnectionLimitService
from services.permission_service import PermissionService
from services.resource_alert_service import ResourceAlertService
from services.resource_policy_service import ResourcePolicyService
from services.resource_usage_service import ResourceUsageService
from services.transfer_quota_service import TransferQuotaService
from ui.components import StatCard
from ui.themes import get_theme_manager
from utils.helpers import format_bytes, format_speed


class _PolicyEditorDialog(QDialog):
    """Modal dialog for creating or editing a unified Phase 04 ResourcePolicy."""

    def __init__(self, policy: Optional[ResourcePolicy] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._policy = policy
        tr_k = get_language_manager().tr_key
        self.setWindowTitle(tr_k("res_admin.dlg_edit_title" if policy else "res_admin.dlg_create_title"))
        self.resize(480, 360)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self._name_input = QLineEdit(policy.policy_name if policy else "")
        self._type_combo = QComboBox()
        for pt in PolicyType:
            self._type_combo.addItem(pt.value)
        if policy:
            idx = self._type_combo.findText(policy.policy_type)
            if idx >= 0:
                self._type_combo.setCurrentIndex(idx)

        self._scope_combo = QComboBox()
        for ps in PolicyScope:
            self._scope_combo.addItem(ps.value)
        if policy:
            idx = self._scope_combo.findText(policy.scope_type)
            if idx >= 0:
                self._scope_combo.setCurrentIndex(idx)

        self._scope_id_input = QLineEdit(str(policy.scope_id) if (policy and policy.scope_id is not None) else "")
        self._scope_id_input.setPlaceholderText(tr_k("res_admin.dlg_scope_ph"))

        default_cfg = policy.configuration_json if policy else json.dumps({"max_connections": 5}, indent=2)
        self._cfg_edit = QTextEdit()
        self._cfg_edit.setPlainText(default_cfg)

        form.addRow(tr_k("res_admin.dlg_name"), self._name_input)
        form.addRow(tr_k("res_admin.dlg_type"), self._type_combo)
        form.addRow(tr_k("res_admin.dlg_scope"), self._scope_combo)
        form.addRow(tr_k("res_admin.dlg_scope_id"), self._scope_id_input)
        form.addRow(tr_k("res_admin.dlg_cfg"), self._cfg_edit)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(tr_k("common.cancel"))
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton(tr_k("res_admin.dlg_save"))
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self.accept)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def get_policy(self) -> ResourcePolicy:
        raw_sid = self._scope_id_input.text().strip()
        scope_id = int(raw_sid) if raw_sid.isdigit() else None
        return ResourcePolicy(
            id=self._policy.id if self._policy else None,
            policy_name=self._name_input.text().strip(),
            policy_type=self._type_combo.currentText(),
            scope_type=self._scope_combo.currentText(),
            scope_id=scope_id,
            configuration_json=self._cfg_edit.toPlainText().strip() or "{}",
            is_enabled=self._policy.is_enabled if self._policy else True,
        )


class ResourceAdminPanel(QWidget):
    """Unified Phase 04 Resource & Access Control Administration Panel."""

    def __init__(
        self,
        db: DatabaseManager,
        actor_name: str = "admin",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db = db
        self.actor_name = actor_name
        self.policy_service = ResourcePolicyService(db)
        self.permission_service = PermissionService(db)
        self.alert_service = ResourceAlertService(db)
        self.conn_limit_service = ConnectionLimitService(
            db, policy_service=self.policy_service, alert_service=self.alert_service
        )
        self.quota_service = TransferQuotaService(
            db, policy_service=self.policy_service, alert_service=self.alert_service
        )
        self.usage_service = ResourceUsageService(
            db,
            conn_limit_service=self.conn_limit_service,
            quota_service=self.quota_service,
            policy_service=self.policy_service,
            permission_service=self.permission_service,
            alert_service=self.alert_service,
        )
        self._transfer_repo = TransferUsageRepository(db)

        self._setup_ui()
        self.refresh_all()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        top_bar = QHBoxLayout()
        self._hdr_lbl = QLabel("Resource Management & Access Control")
        self._hdr_lbl.setStyleSheet("font-size: 15px; font-weight: bold;")
        top_bar.addWidget(self._hdr_lbl)

        self._lang_mgr = get_language_manager()
        top_bar.addStretch()
        self._refresh_btn = QPushButton("Refresh Resource Data")
        self._refresh_btn.clicked.connect(self.refresh_all)
        top_bar.addWidget(self._refresh_btn)
        layout.addLayout(top_bar)

        self._sub_tabs = QTabWidget()
        self._sub_tabs.addTab(self._build_overview_tab(), "Overview & Reports")
        self._sub_tabs.addTab(self._build_connections_tab(), "Connections")
        self._sub_tabs.addTab(self._build_transfers_tab(), "File Transfers")
        self._sub_tabs.addTab(self._build_policies_tab(), "Resource Policies")
        self._sub_tabs.addTab(self._build_users_tab(), "User Resources")
        layout.addWidget(self._sub_tabs, 1)

        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

    def retranslate(self, _lang: str = "") -> None:
        if not hasattr(self, "_lang_mgr") or not hasattr(self, "_hdr_lbl"):
            return
        tr_k = self._lang_mgr.tr_key
        self._hdr_lbl.setText(tr_k("res_admin.title"))
        self._refresh_btn.setText(tr_k("res_admin.refresh"))
        self._sub_tabs.setTabText(0, tr_k("res_admin.tab_overview"))
        self._sub_tabs.setTabText(1, tr_k("res_admin.tab_connections"))
        self._sub_tabs.setTabText(2, tr_k("res_admin.tab_transfers"))
        self._sub_tabs.setTabText(3, tr_k("res_admin.tab_policies"))
        self._sub_tabs.setTabText(4, tr_k("res_admin.tab_users"))
        for card, tkey, skey in (
            (self._kpi_active_conns, "res_admin.kpi_active_conns", "res_admin.kpi_active_conns_sub"),
            (self._kpi_tcp_udp, "res_admin.kpi_tcp_udp", "res_admin.kpi_tcp_udp_sub"),
            (self._kpi_active_ft, "res_admin.kpi_active_ft", "res_admin.kpi_active_ft_sub"),
            (self._kpi_uploaded, "res_admin.kpi_uploaded", "res_admin.kpi_uploaded_sub"),
            (self._kpi_downloaded, "res_admin.kpi_downloaded", "res_admin.kpi_downloaded_sub"),
            (self._kpi_speed, "res_admin.kpi_speed", "res_admin.kpi_speed_sub"),
            (self._kpi_quota_warn, "res_admin.kpi_quota_warn", "res_admin.kpi_quota_warn_sub"),
            (self._kpi_policies, "res_admin.kpi_policies", "res_admin.kpi_policies_sub"),
            (self._kpi_violations, "res_admin.kpi_violations", "res_admin.kpi_violations_sub"),
        ):
            card.set_title(tr_k(tkey))
            card.set_subtitle(tr_k(skey))
        self._report_lbl.setText(tr_k("res_admin.report_label"))
        for idx, key in enumerate(("res_admin.preset_today", "res_admin.preset_7d", "res_admin.preset_30d")):
            if idx < self._report_preset.count():
                self._report_preset.setItemText(idx, tr_k(key))
        self._conn_proto_lbl.setText(tr_k("res_admin.protocol_lbl"))
        self._conn_ip_lbl.setText(tr_k("res_admin.ip_ver_lbl"))
        if self._conn_proto_filter.count() > 0:
            self._conn_proto_filter.setItemText(0, tr_k("common.all"))
        if self._conn_ip_filter.count() > 0:
            self._conn_ip_filter.setItemText(0, tr_k("topology.ip_all"))
        self._disc_btn.setText(tr_k("res_admin.disconnect_btn"))
        self._rejected_lbl.setText(tr_k("res_admin.rejected_hdr"))
        self._new_pol_btn.setText(tr_k("res_admin.create_policy"))
        self._edit_pol_btn.setText(tr_k("res_admin.edit_selected"))
        self._toggle_pol_btn.setText(tr_k("res_admin.toggle_selected"))
        self._del_pol_btn.setText(tr_k("res_admin.delete_selected"))
        self._violations_lbl.setText(tr_k("res_admin.violations_hdr"))
        self._active_conn_table.setHorizontalHeaderLabels([
            tr_k("res_admin.col_session_key"), tr_k("res_admin.col_user"),
            tr_k("res_admin.col_type"), tr_k("res_admin.col_protocol"),
            tr_k("res_admin.col_ver"), tr_k("res_admin.col_remote"),
            tr_k("res_admin.col_started"), tr_k("res_admin.col_status"),
        ])
        self._rejected_conn_table.setHorizontalHeaderLabels([
            tr_k("res_admin.col_user"), tr_k("res_admin.col_type"),
            tr_k("res_admin.col_protocol"), tr_k("res_admin.col_remote"),
            tr_k("res_admin.col_reason"), tr_k("res_admin.col_ts"),
        ])
        self._transfers_table.setHorizontalHeaderLabels([
            "ID", tr_k("res_admin.col_user_id"), tr_k("res_admin.col_filename"),
            tr_k("res_admin.col_direction"), tr_k("res_admin.col_declared"),
            tr_k("res_admin.col_transferred"), tr_k("res_admin.col_avg_speed"),
            tr_k("res_admin.col_status"), tr_k("res_admin.col_started"),
        ])
        self._policies_table.setHorizontalHeaderLabels([
            "ID", tr_k("res_admin.col_name"), tr_k("res_admin.col_type"),
            tr_k("res_admin.col_scope"), tr_k("res_admin.col_scope_id"),
            tr_k("res_admin.col_enabled"), tr_k("res_admin.col_cfg"),
        ])
        self._violations_table.setHorizontalHeaderLabels([
            tr_k("res_admin.col_ts"), tr_k("res_admin.col_sev"),
            tr_k("res_admin.col_type"), tr_k("res_admin.col_resource"),
            tr_k("res_admin.col_value"), tr_k("res_admin.col_threshold"),
            tr_k("res_admin.col_msg"),
        ])
        self._users_table.setHorizontalHeaderLabels([
            tr_k("res_admin.col_user"), tr_k("res_admin.col_role"),
            tr_k("res_admin.col_active_conns"), tr_k("res_admin.col_daily_up"),
            tr_k("res_admin.col_daily_down"), tr_k("res_admin.col_daily_quota"),
            tr_k("res_admin.col_monthly_quota"), tr_k("res_admin.col_perms"),
        ])
        if hasattr(self, "_report_summary_lbl") and self._sub_tabs.isVisible():
            self._refresh_report()

    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return t

    # ── Sub-tab 1: Overview & Historical Reports ───────────────────────────

    def _build_overview_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(12)

        grid = QGridLayout()
        grid.setSpacing(10)
        t = get_theme_manager().tokens
        self._kpi_active_conns = StatCard("ACTIVE CONNECTIONS", "0", "Managed sessions", t.info)
        self._kpi_tcp_udp = StatCard("TCP / UDP SESSIONS", "0 / 0", "Active protocol split", t.success)
        self._kpi_active_ft = StatCard("ACTIVE TRANSFERS", "0", "Concurrent transfers", t.primary)
        self._kpi_uploaded = StatCard("TOTAL UPLOADED", "0 B", "Recorded transfer volume", t.info)
        self._kpi_downloaded = StatCard("TOTAL DOWNLOADED", "0 B", "Recorded transfer volume", t.success)
        self._kpi_speed = StatCard("CURRENT SPEED", "0 B/s", "Active transfer rate", t.warning)
        self._kpi_quota_warn = StatCard("APPROACHING QUOTA", "0", "Users >= 80% daily quota", t.danger)
        self._kpi_policies = StatCard("ACTIVE POLICIES", "0", "Enabled unified policies", t.primary)
        self._kpi_violations = StatCard("RECENT VIOLATIONS", "0", "Resource threshold alerts", t.warning)

        cards = [
            self._kpi_active_conns, self._kpi_tcp_udp, self._kpi_active_ft,
            self._kpi_uploaded, self._kpi_downloaded, self._kpi_speed,
            self._kpi_quota_warn, self._kpi_policies, self._kpi_violations,
        ]
        for idx, card in enumerate(cards):
            grid.addWidget(card, idx // 3, idx % 3)
        layout.addLayout(grid)

        # Historical Report Controls
        rep_frame = QFrame()
        rep_frame.setObjectName("Card")
        rep_layout = QVBoxLayout(rep_frame)
        rep_top = QHBoxLayout()
        self._report_lbl = QLabel("Historical Transfer Report:")
        rep_top.addWidget(self._report_lbl)
        self._report_preset = QComboBox()
        self._report_preset.addItem("today", "today")
        self._report_preset.addItem("7d", "7d")
        self._report_preset.addItem("30d", "30d")
        self._report_preset.setCurrentIndex(1)
        self._report_preset.currentIndexChanged.connect(self._refresh_report)
        rep_top.addWidget(self._report_preset)
        rep_top.addStretch()
        rep_layout.addLayout(rep_top)

        self._report_summary_lbl = QLabel(self._lang_mgr.tr_key("res_admin.report_empty"))
        rep_layout.addWidget(self._report_summary_lbl)
        layout.addWidget(rep_frame)
        layout.addStretch()

        scroll.setWidget(w)
        return scroll

    # ── Sub-tab 2: Connection Management ───────────────────────────────────

    def _build_connections_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        flt = QHBoxLayout()
        self._conn_proto_filter = QComboBox()
        self._conn_proto_filter.addItem("ALL", "ALL")
        self._conn_proto_filter.addItem("TCP", "TCP")
        self._conn_proto_filter.addItem("UDP", "UDP")
        self._conn_proto_filter.currentIndexChanged.connect(self._refresh_connections)
        self._conn_proto_lbl = QLabel("Protocol:")
        flt.addWidget(self._conn_proto_lbl)
        flt.addWidget(self._conn_proto_filter)

        self._conn_ip_filter = QComboBox()
        self._conn_ip_filter.addItem("All IP", "all")
        self._conn_ip_filter.addItem("IPv4", "IPv4")
        self._conn_ip_filter.addItem("IPv6", "IPv6")
        self._conn_ip_filter.currentIndexChanged.connect(self._refresh_connections)
        self._conn_ip_lbl = QLabel("IP Version:")
        flt.addWidget(self._conn_ip_lbl)
        flt.addWidget(self._conn_ip_filter)
        flt.addStretch()

        self._disc_btn = QPushButton("Disconnect Selected Session")
        self._disc_btn.clicked.connect(self._disconnect_selected_session)
        flt.addWidget(self._disc_btn)
        layout.addLayout(flt)

        self._active_conn_table = self._make_table(
            ["Session Key", "User", "Type", "Protocol", "IP Ver", "Remote", "Started (UTC)", "Status"]
        )
        layout.addWidget(self._active_conn_table, 2)

        self._rejected_lbl = QLabel("Recent Rejected Connection Attempts")
        layout.addWidget(self._rejected_lbl)
        self._rejected_conn_table = self._make_table(
            ["User", "Type", "Protocol", "Remote", "Reason", "Timestamp (UTC)"]
        )
        layout.addWidget(self._rejected_conn_table, 1)
        return w

    # ── Sub-tab 3: File Transfer Management ────────────────────────────────

    def _build_transfers_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self._transfers_table = self._make_table(
            ["ID", "User ID", "Filename", "Direction", "Declared", "Transferred", "Avg Speed", "Status", "Started (UTC)"]
        )
        layout.addWidget(self._transfers_table)
        return w

    # ── Sub-tab 4: Resource Policies & Violations ──────────────────────────

    def _build_policies_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        btn_row = QHBoxLayout()
        self._new_pol_btn = QPushButton("Create Policy")
        self._new_pol_btn.setObjectName("PrimaryBtn")
        self._new_pol_btn.clicked.connect(self._create_policy)
        btn_row.addWidget(self._new_pol_btn)

        self._edit_pol_btn = QPushButton("Edit Selected")
        self._edit_pol_btn.clicked.connect(self._edit_selected_policy)
        btn_row.addWidget(self._edit_pol_btn)

        self._toggle_pol_btn = QPushButton("Enable / Disable")
        self._toggle_pol_btn.clicked.connect(self._toggle_selected_policy)
        btn_row.addWidget(self._toggle_pol_btn)

        self._del_pol_btn = QPushButton("Delete Selected")
        self._del_pol_btn.clicked.connect(self._delete_selected_policy)
        btn_row.addWidget(self._del_pol_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self._policies_table = self._make_table(
            ["ID", "Name", "Type", "Scope", "Scope ID", "Enabled", "Configuration"]
        )
        layout.addWidget(self._policies_table, 2)

        self._violations_lbl = QLabel("Recent Resource Threshold & Policy Violations")
        layout.addWidget(self._violations_lbl)
        self._violations_table = self._make_table(
            ["Timestamp (UTC)", "Severity", "Type", "Resource", "Value", "Threshold", "Message"]
        )
        layout.addWidget(self._violations_table, 1)
        return w

    # ── Sub-tab 5: User Resource Management ────────────────────────────────

    def _build_users_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        self._users_table = self._make_table(
            ["User", "Role", "Active Conns", "Daily Up", "Daily Down", "Daily Quota", "Monthly Quota", "Permissions"]
        )
        layout.addWidget(self._users_table)
        return w

    # ── Refresh Methods ────────────────────────────────────────────────────

    def refresh_all(self) -> None:
        self._refresh_overview()
        self._refresh_report()
        self._refresh_connections()
        self._refresh_transfers()
        self._refresh_policies()
        self._refresh_users()

    def _refresh_overview(self) -> None:
        s = self.usage_service.get_dashboard_summary()
        self._kpi_active_conns.set_value(str(s["active_connections"]))
        self._kpi_tcp_udp.set_value(f"{s['tcp_connections']} / {s['udp_sessions']}")
        self._kpi_active_ft.set_value(str(s["active_transfers"]))
        self._kpi_uploaded.set_value(format_bytes(s["total_uploaded_bytes"]))
        self._kpi_downloaded.set_value(format_bytes(s["total_downloaded_bytes"]))
        self._kpi_speed.set_value(format_speed(s["current_transfer_speed_bps"]))
        self._kpi_quota_warn.set_value(str(s["users_approaching_quota"]))
        self._kpi_policies.set_value(str(s["active_policies_count"]))
        self._kpi_violations.set_value(str(s["recent_violations_count"]))

    def _refresh_report(self) -> None:
        preset = self._report_preset.currentData() or "7d"
        rep = self.usage_service.get_historical_report(preset=preset)
        self._report_summary_lbl.setText(
            self._lang_mgr.tr_key(
                "res_admin.report_fmt",
                count=rep['total_transfers'],
                up=format_bytes(rep['upload_volume_bytes']),
                down=format_bytes(rep['download_volume_bytes']),
                avg=format_speed(rep['avg_speed_bps']),
                peak=format_speed(rep['peak_speed_bps']),
            )
        )

    def _refresh_connections(self) -> None:
        proto = self._conn_proto_filter.currentData() or "ALL"
        ip_code = self._conn_ip_filter.currentData() or "all"
        ip_ver = 4 if ip_code == "IPv4" else (6 if ip_code == "IPv6" else None)
        sessions = self.conn_limit_service.get_active_sessions(protocol=proto, ip_version=ip_ver)

        self._active_conn_table.setRowCount(0)
        for s in sessions:
            r = self._active_conn_table.rowCount()
            self._active_conn_table.insertRow(r)
            self._active_conn_table.setItem(r, 0, QTableWidgetItem(s.session_key))
            self._active_conn_table.setItem(r, 1, QTableWidgetItem(s.username or "—"))
            self._active_conn_table.setItem(r, 2, QTableWidgetItem(s.connection_type))
            self._active_conn_table.setItem(r, 3, QTableWidgetItem(s.protocol))
            self._active_conn_table.setItem(r, 4, QTableWidgetItem(f"IPv{s.ip_version}"))
            self._active_conn_table.setItem(r, 5, QTableWidgetItem(s.remote_address or "—"))
            self._active_conn_table.setItem(r, 6, QTableWidgetItem(s.started_at or ""))
            self._active_conn_table.setItem(r, 7, QTableWidgetItem(s.status))

        rejected = self.conn_limit_service.get_rejected_sessions(limit=50)
        self._rejected_conn_table.setRowCount(0)
        for s in rejected:
            r = self._rejected_conn_table.rowCount()
            self._rejected_conn_table.insertRow(r)
            self._rejected_conn_table.setItem(r, 0, QTableWidgetItem(s.username or "anonymous"))
            self._rejected_conn_table.setItem(r, 1, QTableWidgetItem(s.connection_type))
            self._rejected_conn_table.setItem(r, 2, QTableWidgetItem(s.protocol))
            self._rejected_conn_table.setItem(r, 3, QTableWidgetItem(s.remote_address or "—"))
            self._rejected_conn_table.setItem(r, 4, QTableWidgetItem(s.rejection_reason))
            self._rejected_conn_table.setItem(r, 5, QTableWidgetItem(s.started_at or ""))

    def _refresh_transfers(self) -> None:
        logs = self._transfer_repo.get_range(limit=200)
        self._transfers_table.setRowCount(0)
        for l in logs:
            r = self._transfers_table.rowCount()
            self._transfers_table.insertRow(r)
            self._transfers_table.setItem(r, 0, QTableWidgetItem(str(l.id or "")))
            self._transfers_table.setItem(r, 1, QTableWidgetItem(str(l.user_id or "—")))
            self._transfers_table.setItem(r, 2, QTableWidgetItem(l.filename))
            self._transfers_table.setItem(r, 3, QTableWidgetItem(l.direction))
            self._transfers_table.setItem(r, 4, QTableWidgetItem(format_bytes(l.declared_bytes)))
            self._transfers_table.setItem(r, 5, QTableWidgetItem(format_bytes(l.transferred_bytes)))
            self._transfers_table.setItem(r, 6, QTableWidgetItem(format_speed(l.avg_speed_bps)))
            self._transfers_table.setItem(r, 7, QTableWidgetItem(l.status))
            self._transfers_table.setItem(r, 8, QTableWidgetItem(l.started_at or ""))

    def _refresh_policies(self) -> None:
        policies = self.policy_service.get_all_unified_policies()
        self._policies_table.setRowCount(0)
        for p in policies:
            r = self._policies_table.rowCount()
            self._policies_table.insertRow(r)
            id_item = QTableWidgetItem(str(p.id or ""))
            id_item.setData(Qt.ItemDataRole.UserRole, p.id)
            self._policies_table.setItem(r, 0, id_item)
            self._policies_table.setItem(r, 1, QTableWidgetItem(p.policy_name))
            self._policies_table.setItem(r, 2, QTableWidgetItem(p.policy_type))
            self._policies_table.setItem(r, 3, QTableWidgetItem(p.scope_type))
            self._policies_table.setItem(r, 4, QTableWidgetItem(str(p.scope_id) if p.scope_id is not None else "—"))
            self._policies_table.setItem(
                r, 5, QTableWidgetItem(self._lang_mgr.tr_key("common.yes" if p.is_enabled else "common.no"))
            )
            self._policies_table.setItem(r, 6, QTableWidgetItem(p.configuration_json))

        alerts = self.alert_service.get_recent_alerts(limit=50)
        self._violations_table.setRowCount(0)
        for a in alerts:
            r = self._violations_table.rowCount()
            self._violations_table.insertRow(r)
            self._violations_table.setItem(r, 0, QTableWidgetItem(a.created_at or ""))
            self._violations_table.setItem(r, 1, QTableWidgetItem(a.severity))
            self._violations_table.setItem(r, 2, QTableWidgetItem(a.event_type))
            self._violations_table.setItem(r, 3, QTableWidgetItem(a.resource_type))
            self._violations_table.setItem(r, 4, QTableWidgetItem(f"{a.resource_value:.1f}"))
            self._violations_table.setItem(r, 5, QTableWidgetItem(f"{a.threshold_value:.1f}"))
            self._violations_table.setItem(r, 6, QTableWidgetItem(a.message))

    def _refresh_users(self) -> None:
        summaries = self.usage_service.get_user_resource_summaries()
        self._users_table.setRowCount(0)
        for u in summaries:
            r = self._users_table.rowCount()
            self._users_table.insertRow(r)
            self._users_table.setItem(r, 0, QTableWidgetItem(u["username"]))
            self._users_table.setItem(r, 1, QTableWidgetItem(u["role_name"]))
            self._users_table.setItem(r, 2, QTableWidgetItem(f"{u['active_connections']} / {u['max_connections']}"))
            self._users_table.setItem(r, 3, QTableWidgetItem(format_bytes(u["daily_uploaded_bytes"])))
            self._users_table.setItem(r, 4, QTableWidgetItem(format_bytes(u["daily_downloaded_bytes"])))
            self._users_table.setItem(r, 5, QTableWidgetItem(format_bytes(u["daily_quota_bytes"])))
            self._users_table.setItem(r, 6, QTableWidgetItem(format_bytes(u["monthly_quota_bytes"])))
            self._users_table.setItem(r, 7, QTableWidgetItem(f"{u['permissions_granted']} / {u['permissions_total']}"))

    # ── Actions ────────────────────────────────────────────────────────────

    def _disconnect_selected_session(self) -> None:
        row = self._active_conn_table.currentRow()
        if row < 0:
            return
        key = self._active_conn_table.item(row, 0).text()
        self.conn_limit_service.terminate_session(key, actor_name=self.actor_name)
        self.refresh_all()

    def _selected_policy_id(self) -> Optional[int]:
        row = self._policies_table.currentRow()
        if row < 0:
            return None
        return self._policies_table.item(row, 0).data(Qt.ItemDataRole.UserRole)

    def _create_policy(self) -> None:
        dlg = _PolicyEditorDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            ok, msg, _ = self.policy_service.save_unified_policy(self.actor_name, dlg.get_policy())
            if not ok:
                QMessageBox.warning(self, self._lang_mgr.tr_key("res_admin.invalid_policy"), msg)
            self.refresh_all()

    def _edit_selected_policy(self) -> None:
        pid = self._selected_policy_id()
        if pid is None:
            return
        pol = self.policy_service.unified_repo.get_by_id(pid)
        if not pol:
            return
        dlg = _PolicyEditorDialog(pol, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            ok, msg, _ = self.policy_service.save_unified_policy(self.actor_name, dlg.get_policy())
            if not ok:
                QMessageBox.warning(self, self._lang_mgr.tr_key("res_admin.invalid_policy"), msg)
            self.refresh_all()

    def _toggle_selected_policy(self) -> None:
        pid = self._selected_policy_id()
        if pid is None:
            return
        pol = self.policy_service.unified_repo.get_by_id(pid)
        if pol:
            self.policy_service.set_unified_policy_enabled(self.actor_name, pid, not pol.is_enabled)
            self.refresh_all()

    def _delete_selected_policy(self) -> None:
        pid = self._selected_policy_id()
        if pid is None:
            return
        self.policy_service.delete_unified_policy(self.actor_name, pid)
        self.refresh_all()
