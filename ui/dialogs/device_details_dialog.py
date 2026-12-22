"""
ui/dialogs/device_details_dialog.py - Detailed device inspection & classification dialog
with 6 tabs: Overview, Network Addresses, Discovery Information, History, Events, and Resource Allocation.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.constants import DeviceType
from app.i18n import get_language_manager
from database.database import DatabaseManager as Database
from database.models import Device
from database.repository import (
    DeviceObservationRepository,
    DeviceRepository,
)
from services.device_history_service import DeviceHistoryService
from services.device_identification_service import DeviceIdentificationService
from services.device_resource_service import DeviceResourceService
from services.network_event_service import NetworkEventService


class DeviceDetailsDialog(QDialog):
    """Modal dialog displaying device overview, addresses, observations, history, and events."""

    def __init__(
        self,
        device: Device,
        db: Database,
        can_edit: bool = False,
        can_allocate: Optional[bool] = None,
        initial_tab: int = 0,
        actor_name: str = "",
        actor_member_id: Optional[int] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._device = device
        self._db = db
        self._can_edit = bool(can_edit)
        self._can_allocate = bool(can_edit if can_allocate is None else can_allocate)
        self._actor_name = actor_name
        self._actor_member_id = actor_member_id
        self._device_repo = DeviceRepository(db)
        self._obs_repo = DeviceObservationRepository(db)
        self._history_service = DeviceHistoryService(db)
        self._event_service = NetworkEventService(db)
        self._lang_mgr = get_language_manager()
        self._id_service = DeviceIdentificationService(db)
        self._resource_service = DeviceResourceService(db)

        self.setWindowTitle(
            f"{self._lang_mgr.tr_key('device_details.title')} — "
            f"{device.display_name or device.hostname or device.ip_address}"
        )
        self.resize(780, 560)
        self._setup_ui()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()
        self._load_data()
        if 0 <= initial_tab < self._tabs.count():
            self._tabs.setCurrentIndex(initial_tab)

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        header = QLabel(
            f"{self._device.display_name or self._device.hostname or self._device.ip_address}  "
            f"({self._device.ip_address})"
        )
        header.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(header)

        self._tabs = QTabWidget()
        layout.addWidget(self._tabs)

        # Tab 1: Overview
        self._overview_tab = QWidget()
        ov_layout = QVBoxLayout(self._overview_tab)
        form = QFormLayout()
        form.setSpacing(8)

        self._display_name_input = QLineEdit(self._device.display_name or "")
        self._display_name_input.setPlaceholderText("Optional friendly display name")
        self._display_name_input.setEnabled(self._can_edit)

        self._type_combo = QComboBox()
        for dt in DeviceType:
            self._type_combo.addItem(dt.value)
        idx = self._type_combo.findText(self._device.device_type or DeviceType.UNKNOWN.value)
        if idx >= 0:
            self._type_combo.setCurrentIndex(idx)
        self._type_combo.setEnabled(self._can_edit)

        self._lbl_ip = QLabel(self._device.ip_address or "—")
        self._lbl_ver = QLabel(f"IPv{self._device.ip_version or 4}")
        self._lbl_mac = QLabel(self._device.mac_address or "—")
        self._lbl_host = QLabel(self._device.hostname or "—")
        self._lbl_vendor = QLabel(self._device.vendor or self._lang_mgr.tr_key("common.unknown"))
        self._lbl_status = QLabel(self._device.status or "UNKNOWN")
        self._lbl_method = QLabel(self._device.last_discovery_method or "—")
        self._lbl_first = QLabel((self._device.first_discovered or "—")[:19].replace("T", " "))
        self._lbl_last = QLabel((self._device.last_seen or "—")[:19].replace("T", " "))
        self._lbl_last_resp = QLabel(
            (self._device.last_successful_response or "—")[:19].replace("T", " ")
        )

        self._ov_form = form
        self._ov_labels = [
            ("device_details.display_name", self._display_name_input),
            ("device_details.device_type", self._type_combo),
            ("device_details.primary_ip", self._lbl_ip),
            ("device_details.ip_version", self._lbl_ver),
            ("device_details.mac_address", self._lbl_mac),
            ("device_details.hostname", self._lbl_host),
            ("device_details.vendor", self._lbl_vendor),
            ("device_details.status", self._lbl_status),
            ("device_details.last_method", self._lbl_method),
            ("device_details.first_seen", self._lbl_first),
            ("device_details.last_seen", self._lbl_last),
            ("device_details.last_response", self._lbl_last_resp),
        ]
        for key, widget in self._ov_labels:
            lbl = QLabel(self._lang_mgr.tr_key(key))
            widget.setProperty("_i18n_lbl", lbl)
            form.addRow(lbl, widget)

        ov_layout.addLayout(form)

        if self._can_edit:
            save_row = QHBoxLayout()
            save_row.addStretch()
            self._save_btn = QPushButton(self._lang_mgr.tr_key("device_details.save_overview"))
            self._save_btn.setObjectName("PrimaryBtn")
            self._save_btn.clicked.connect(self._save_overview)
            save_row.addWidget(self._save_btn)
            ov_layout.addLayout(save_row)
        ov_layout.addStretch()

        self._tabs.addTab(self._overview_tab, self._lang_mgr.tr_key("device_details.tab_overview"))

        # Tab 2: Network Addresses
        self._addr_table = self._create_table(["IP Address", "Version", "Primary", "First Seen", "Last Seen"])
        self._tabs.addTab(self._addr_table, self._lang_mgr.tr_key("device_details.tab_addresses"))

        # Tab 3: Discovery Information
        self._obs_table = self._create_table(
            ["Timestamp", "Method", "Status", "Latency (ms)", "Loss %", "Open Ports", "Interface"]
        )
        self._tabs.addTab(self._obs_table, self._lang_mgr.tr_key("device_details.tab_discovery"))

        # Tab 4: History
        self._history_table = self._create_table(["Timestamp", "Event Type", "Old Value", "New Value", "Details"])
        self._tabs.addTab(self._history_table, self._lang_mgr.tr_key("device_details.tab_history"))

        # Tab 5: Events
        self._events_table = self._create_table(["Timestamp", "Severity", "Type", "Message", "Read"])
        self._tabs.addTab(self._events_table, self._lang_mgr.tr_key("device_details.tab_events"))

        # Tab 6: Resource Allocation & Permissions
        self._alloc_tab = QWidget()
        al_layout = QVBoxLayout(self._alloc_tab)
        al_form = QFormLayout()
        al_form.setSpacing(10)

        self._quota_mb_spin = QDoubleSpinBox()
        self._quota_mb_spin.setRange(0.0, 1048576.0)
        self._quota_mb_spin.setDecimals(2)
        self._quota_mb_spin.setSingleStep(50.0)
        self._quota_mb_spin.setSuffix(self._lang_mgr.tr_key("device_details.suffix_mb_unlimited"))
        self._quota_mb_spin.setEnabled(self._can_allocate)
        self._lbl_quota_row = QLabel(self._lang_mgr.tr_key("device_details.quota_mb"))
        al_form.addRow(self._lbl_quota_row, self._quota_mb_spin)

        usage_row = QHBoxLayout()
        self._usage_lbl = QLabel("")
        usage_row.addWidget(self._usage_lbl)
        self._usage_bar = QProgressBar()
        self._usage_bar.setRange(0, 100)
        self._usage_bar.setValue(0)
        usage_row.addWidget(self._usage_bar, 1)
        self._reset_usage_btn = QPushButton(self._lang_mgr.tr_key("device_details.reset_usage"))
        self._reset_usage_btn.setEnabled(self._can_allocate)
        self._reset_usage_btn.clicked.connect(self._reset_device_usage)
        usage_row.addWidget(self._reset_usage_btn)
        self._lbl_usage_row = QLabel(self._lang_mgr.tr_key("device_details.current_usage"))
        al_form.addRow(self._lbl_usage_row, usage_row)

        self._dev_max_file_spin = QDoubleSpinBox()
        self._dev_max_file_spin.setRange(0.0, 102400.0)
        self._dev_max_file_spin.setDecimals(2)
        self._dev_max_file_spin.setSuffix(self._lang_mgr.tr_key("device_details.suffix_mb_unlimited"))
        self._dev_max_file_spin.setEnabled(self._can_allocate)
        self._lbl_max_file_row = QLabel(self._lang_mgr.tr_key("device_details.max_file_size"))
        al_form.addRow(self._lbl_max_file_row, self._dev_max_file_spin)

        self._dev_bw_spin = QSpinBox()
        self._dev_bw_spin.setRange(0, 1000000)
        self._dev_bw_spin.setSuffix(self._lang_mgr.tr_key("device_details.suffix_kbps_unlimited"))
        self._dev_bw_spin.setEnabled(self._can_allocate)
        self._lbl_bw_row = QLabel(self._lang_mgr.tr_key("device_details.bandwidth_limit"))
        al_form.addRow(self._lbl_bw_row, self._dev_bw_spin)

        self._dev_conn_spin = QSpinBox()
        self._dev_conn_spin.setRange(0, 500)
        self._dev_conn_spin.setSuffix(self._lang_mgr.tr_key("device_details.suffix_unlimited"))
        self._dev_conn_spin.setEnabled(self._can_allocate)
        self._lbl_conn_row = QLabel(self._lang_mgr.tr_key("device_details.max_connections"))
        al_form.addRow(self._lbl_conn_row, self._dev_conn_spin)

        perms_row = QHBoxLayout()
        self._chk_dev_chat = QCheckBox(self._lang_mgr.tr_key("device_details.allow_chat"))
        self._chk_dev_send = QCheckBox(self._lang_mgr.tr_key("device_details.allow_send"))
        self._chk_dev_recv = QCheckBox(self._lang_mgr.tr_key("device_details.allow_recv"))
        self._chk_dev_tcp = QCheckBox(self._lang_mgr.tr_key("device_details.allow_tcp"))
        self._chk_dev_udp = QCheckBox(self._lang_mgr.tr_key("device_details.allow_udp"))
        for chk in (self._chk_dev_chat, self._chk_dev_send, self._chk_dev_recv, self._chk_dev_tcp, self._chk_dev_udp):
            chk.setChecked(True)
            chk.setEnabled(self._can_allocate)
            perms_row.addWidget(chk)
        self._lbl_perms_row = QLabel(self._lang_mgr.tr_key("device_details.permissions"))
        al_form.addRow(self._lbl_perms_row, perms_row)

        al_layout.addLayout(al_form)
        if self._can_allocate:
            save_alloc_row = QHBoxLayout()
            save_alloc_row.addStretch()
            self._save_alloc_btn = QPushButton(self._lang_mgr.tr_key("device_details.save_alloc"))
            self._save_alloc_btn.setProperty("variant", "primary")
            self._save_alloc_btn.clicked.connect(self._save_allocation)
            save_alloc_row.addWidget(self._save_alloc_btn)
            al_layout.addLayout(save_alloc_row)
        else:
            self._ro_note = QLabel(self._lang_mgr.tr_key("device_details.readonly_note"))
            self._ro_note.setProperty("role", "muted")
            self._ro_note.setWordWrap(True)
            al_layout.addWidget(self._ro_note)
        al_layout.addStretch()

        self._tabs.addTab(self._alloc_tab, self._lang_mgr.tr_key("device_details.tab_allocation"))

        # Bottom close button
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._close_btn = QPushButton(self._lang_mgr.tr_key("device_details.close"))
        self._close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self._close_btn)
        layout.addLayout(btn_row)

    def retranslate(self, _lang: str = "") -> None:
        """Apply active EN/VI language strings to all tabs, labels, and controls."""
        tr_k = self._lang_mgr.tr_key
        name = self._device.display_name or self._device.hostname or self._device.ip_address
        self.setWindowTitle(f"{tr_k('device_details.title')} — {name}")
        self._display_name_input.setPlaceholderText(tr_k("device_details.display_name_ph"))
        for key, widget in self._ov_labels:
            lbl = widget.property("_i18n_lbl")
            if lbl is not None:
                lbl.setText(tr_k(key))
        if hasattr(self, "_save_btn"):
            self._save_btn.setText(tr_k("device_details.save_overview"))
        self._tabs.setTabText(0, tr_k("device_details.tab_overview"))
        self._tabs.setTabText(1, tr_k("device_details.tab_addresses"))
        self._tabs.setTabText(2, tr_k("device_details.tab_discovery"))
        self._tabs.setTabText(3, tr_k("device_details.tab_history"))
        self._tabs.setTabText(4, tr_k("device_details.tab_events"))
        self._tabs.setTabText(5, tr_k("device_details.tab_allocation"))
        self._addr_table.setHorizontalHeaderLabels([
            tr_k("device_details.addr_col_ip"),
            tr_k("device_details.addr_col_ver"),
            tr_k("device_details.addr_col_primary"),
            tr_k("device_details.addr_col_first"),
            tr_k("device_details.addr_col_last"),
        ])
        self._obs_table.setHorizontalHeaderLabels([
            tr_k("device_details.obs_col_ts"),
            tr_k("device_details.obs_col_method"),
            tr_k("device_details.obs_col_status"),
            tr_k("device_details.obs_col_latency"),
            tr_k("device_details.obs_col_loss"),
            tr_k("device_details.obs_col_ports"),
            tr_k("device_details.obs_col_iface"),
        ])
        self._history_table.setHorizontalHeaderLabels([
            tr_k("device_details.hist_col_ts"),
            tr_k("device_details.hist_col_type"),
            tr_k("device_details.hist_col_old"),
            tr_k("device_details.hist_col_new"),
            tr_k("device_details.hist_col_details"),
        ])
        self._events_table.setHorizontalHeaderLabels([
            tr_k("device_details.ev_col_ts"),
            tr_k("device_details.ev_col_sev"),
            tr_k("device_details.ev_col_type"),
            tr_k("device_details.ev_col_msg"),
            tr_k("device_details.ev_col_read"),
        ])
        self._lbl_vendor.setText(self._device.vendor or tr_k("common.unknown"))
        self._lbl_quota_row.setText(tr_k("device_details.quota_mb"))
        self._lbl_usage_row.setText(tr_k("device_details.current_usage"))
        self._reset_usage_btn.setText(tr_k("device_details.reset_usage"))
        self._lbl_max_file_row.setText(tr_k("device_details.max_file_size"))
        self._lbl_bw_row.setText(tr_k("device_details.bandwidth_limit"))
        self._lbl_conn_row.setText(tr_k("device_details.max_connections"))
        self._lbl_perms_row.setText(tr_k("device_details.permissions"))
        self._quota_mb_spin.setSuffix(tr_k("device_details.suffix_mb_unlimited"))
        self._dev_max_file_spin.setSuffix(tr_k("device_details.suffix_mb_unlimited"))
        self._dev_bw_spin.setSuffix(tr_k("device_details.suffix_kbps_unlimited"))
        self._dev_conn_spin.setSuffix(tr_k("device_details.suffix_unlimited"))
        self._chk_dev_chat.setText(tr_k("device_details.allow_chat"))
        self._chk_dev_send.setText(tr_k("device_details.allow_send"))
        self._chk_dev_recv.setText(tr_k("device_details.allow_recv"))
        self._chk_dev_tcp.setText(tr_k("device_details.allow_tcp"))
        self._chk_dev_udp.setText(tr_k("device_details.allow_udp"))
        if hasattr(self, "_save_alloc_btn"):
            self._save_alloc_btn.setText(tr_k("device_details.save_alloc"))
        if hasattr(self, "_ro_note"):
            self._ro_note.setText(tr_k("device_details.readonly_note"))
        self._close_btn.setText(tr_k("device_details.close"))
        self._load_allocation()

    def _detach_signals(self) -> None:
        """Detach singleton LanguageManager signal when dialog closes."""
        try:
            self._lang_mgr.language_changed.disconnect(self.retranslate)
        except (RuntimeError, TypeError):
            pass

    def done(self, result: int) -> None:
        self._detach_signals()
        super().done(result)

    def closeEvent(self, event) -> None:
        self._detach_signals()
        super().closeEvent(event)

    @staticmethod
    def _create_table(headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return table

    def _load_data(self) -> None:
        if self._device.id is None:
            return

        # Addresses
        addrs = self._device_repo.get_addresses(self._device.id)
        self._addr_table.setRowCount(0)
        for a in addrs:
            r = self._addr_table.rowCount()
            self._addr_table.insertRow(r)
            self._addr_table.setItem(r, 0, QTableWidgetItem(a.ip_address))
            self._addr_table.setItem(r, 1, QTableWidgetItem(f"IPv{a.ip_version}"))
            self._addr_table.setItem(
                r, 2, QTableWidgetItem(self._lang_mgr.tr_key("common.yes" if a.is_primary else "common.no"))
            )
            self._addr_table.setItem(r, 3, QTableWidgetItem((a.first_seen or "")[:19].replace("T", " ")))
            self._addr_table.setItem(r, 4, QTableWidgetItem((a.last_seen or "")[:19].replace("T", " ")))

        # Observations
        obs_list = self._obs_repo.get_by_device(self._device.id, limit=100)
        self._obs_table.setRowCount(0)
        for o in obs_list:
            r = self._obs_table.rowCount()
            self._obs_table.insertRow(r)
            self._obs_table.setItem(r, 0, QTableWidgetItem((o.observed_at or "")[:19].replace("T", " ")))
            self._obs_table.setItem(r, 1, QTableWidgetItem(o.discovery_method))
            self._obs_table.setItem(r, 2, QTableWidgetItem(o.observation_status))
            self._obs_table.setItem(r, 3, QTableWidgetItem(f"{o.latency_ms:.1f}" if o.latency_ms is not None else "—"))
            self._obs_table.setItem(r, 4, QTableWidgetItem("—"))
            self._obs_table.setItem(r, 5, QTableWidgetItem(o.open_ports or "—"))
            self._obs_table.setItem(r, 6, QTableWidgetItem(self._device.interface_name or "—"))

        # History
        history = self._history_service.get_device_history(self._device.id, limit=200)
        self._history_table.setRowCount(0)
        for h in history:
            r = self._history_table.rowCount()
            self._history_table.insertRow(r)
            self._history_table.setItem(r, 0, QTableWidgetItem((h.created_at or "")[:19].replace("T", " ")))
            self._history_table.setItem(r, 1, QTableWidgetItem(h.event_type))
            self._history_table.setItem(r, 2, QTableWidgetItem(h.old_value or "—"))
            self._history_table.setItem(r, 3, QTableWidgetItem(h.new_value or "—"))
            self._history_table.setItem(r, 4, QTableWidgetItem(h.description or ""))

        # Events
        events = self._event_service.get_events(device_id=self._device.id, limit=200)
        self._events_table.setRowCount(0)
        for ev in events:
            r = self._events_table.rowCount()
            self._events_table.insertRow(r)
            self._events_table.setItem(r, 0, QTableWidgetItem((ev.created_at or "")[:19].replace("T", " ")))
            self._events_table.setItem(r, 1, QTableWidgetItem(ev.severity))
            self._events_table.setItem(r, 2, QTableWidgetItem(ev.event_type))
            self._events_table.setItem(r, 3, QTableWidgetItem(ev.title))
            self._events_table.setItem(
                r, 4, QTableWidgetItem(self._lang_mgr.tr_key("common.yes" if ev.is_read else "common.unread"))
            )

        self._load_allocation()

    def _load_allocation(self) -> None:
        alloc = self._resource_service.get_allocation(
            device_id=self._device.id, ip_address=self._device.ip_address
        )
        tr_k = self._lang_mgr.tr_key
        if not alloc:
            self._usage_lbl.setText(
                tr_k("device_details.used_fmt", used=0.0, quota=tr_k("device_details.unlimited"))
            )
            self._usage_bar.setValue(0)
            return
        quota_mb = float(alloc.get("allocated_quota_mb", 0.0) or 0.0)
        used_mb = float(alloc.get("used_bytes", 0) or 0) / (1024 * 1024)
        self._quota_mb_spin.setValue(quota_mb)
        self._dev_max_file_spin.setValue(float(alloc.get("max_file_size_mb", 0.0) or 0.0))
        self._dev_bw_spin.setValue(int(alloc.get("max_bandwidth_kbps", 0) or 0))
        self._dev_conn_spin.setValue(int(alloc.get("max_connections", 0) or 0))
        self._chk_dev_chat.setChecked(bool(alloc.get("allow_chat", 1)))
        self._chk_dev_send.setChecked(bool(alloc.get("allow_file_send", 1)))
        self._chk_dev_recv.setChecked(bool(alloc.get("allow_file_receive", 1)))
        self._chk_dev_tcp.setChecked(bool(alloc.get("allow_tcp", 1)))
        self._chk_dev_udp.setChecked(bool(alloc.get("allow_udp", 1)))

        if quota_mb > 0:
            pct = min(100, int((used_mb / quota_mb) * 100))
            self._usage_lbl.setText(
                tr_k("device_details.used_fmt", used=used_mb, quota=f"{quota_mb:.2f} MB")
            )
            self._usage_bar.setValue(pct)
        else:
            self._usage_lbl.setText(
                tr_k("device_details.used_fmt", used=used_mb, quota=tr_k("device_details.unlimited"))
            )
            self._usage_bar.setValue(0)

    def _save_allocation(self) -> None:
        ok, msg = self._resource_service.allocate_resources(
            actor_name=self._actor_name,
            actor_member_id=self._actor_member_id,
            device_id=self._device.id,
            ip_address=self._device.ip_address,
            mac_address=self._device.mac_address or "",
            allocated_quota_mb=self._quota_mb_spin.value(),
            max_file_size_mb=self._dev_max_file_spin.value(),
            max_bandwidth_kbps=self._dev_bw_spin.value(),
            max_connections=self._dev_conn_spin.value(),
            allow_chat=self._chk_dev_chat.isChecked(),
            allow_file_send=self._chk_dev_send.isChecked(),
            allow_file_receive=self._chk_dev_recv.isChecked(),
            allow_tcp=self._chk_dev_tcp.isChecked(),
            allow_udp=self._chk_dev_udp.isChecked(),
        )
        if ok:
            self._load_allocation()
            QMessageBox.information(self, self._lang_mgr.tr_key("device_details.saved_title"), msg)
        else:
            QMessageBox.warning(self, self._lang_mgr.tr_key("device_details.denied_title"), msg)

    def _reset_device_usage(self) -> None:
        if self._device.id is None:
            return
        ok, msg = self._resource_service.reset_device_usage(
            actor_name=self._actor_name,
            actor_member_id=self._actor_member_id,
            device_id=self._device.id,
        )
        if ok:
            self._load_allocation()
            QMessageBox.information(self, self._lang_mgr.tr_key("device_details.reset_title"), msg)
        else:
            QMessageBox.warning(self, self._lang_mgr.tr_key("device_details.denied_title"), msg)

    def _save_overview(self) -> None:
        if self._device.id is None:
            return
        new_type = self._type_combo.currentText()
        new_name = self._display_name_input.text().strip()
        self._device_repo.update_classification(
            device_id=self._device.id,
            device_type=new_type,
            display_name=new_name,
        )
        self._device.device_type = new_type
        self._device.display_name = new_name
        QMessageBox.information(
            self,
            self._lang_mgr.tr_key("device_details.saved_title"),
            self._lang_mgr.tr_key("device_details.saved_overview"),
        )
