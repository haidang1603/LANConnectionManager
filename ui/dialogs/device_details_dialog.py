"""
ui/dialogs/device_details_dialog.py - Detailed device inspection & classification dialog
with 5 tabs: Overview, Network Addresses, Discovery Information, History, and Events.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.constants import DeviceType
from database.database import DatabaseManager as Database
from database.models import Device
from database.repository import (
    DeviceObservationRepository,
    DeviceRepository,
)
from services.device_history_service import DeviceHistoryService
from services.device_identification_service import DeviceIdentificationService
from services.network_event_service import NetworkEventService


class DeviceDetailsDialog(QDialog):
    """Modal dialog displaying device overview, addresses, observations, history, and events."""

    def __init__(
        self,
        device: Device,
        db: Database,
        can_edit: bool = True,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._device = device
        self._db = db
        self._can_edit = can_edit
        self._device_repo = DeviceRepository(db)
        self._obs_repo = DeviceObservationRepository(db)
        self._history_service = DeviceHistoryService(db)
        self._event_service = NetworkEventService(db)
        self._id_service = DeviceIdentificationService(db)

        self.setWindowTitle(f"Device Details — {device.display_name or device.hostname or device.ip_address}")
        self.resize(780, 540)
        self._setup_ui()
        self._load_data()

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
        self._lbl_vendor = QLabel(self._device.vendor or "Unknown")
        self._lbl_status = QLabel(self._device.status or "UNKNOWN")
        self._lbl_method = QLabel(self._device.last_discovery_method or "—")
        self._lbl_first = QLabel((self._device.first_discovered or "—")[:19].replace("T", " "))
        self._lbl_last = QLabel((self._device.last_seen or "—")[:19].replace("T", " "))
        self._lbl_last_resp = QLabel(
            (self._device.last_successful_response or "—")[:19].replace("T", " ")
        )

        form.addRow("Display Name:", self._display_name_input)
        form.addRow("Device Type:", self._type_combo)
        form.addRow("Primary IP:", self._lbl_ip)
        form.addRow("IP Version:", self._lbl_ver)
        form.addRow("MAC Address:", self._lbl_mac)
        form.addRow("Hostname:", self._lbl_host)
        form.addRow("Vendor (OUI):", self._lbl_vendor)
        form.addRow("Status:", self._lbl_status)
        form.addRow("Last Discovery Method:", self._lbl_method)
        form.addRow("First Seen:", self._lbl_first)
        form.addRow("Last Seen:", self._lbl_last)
        form.addRow("Last Successful Response:", self._lbl_last_resp)

        ov_layout.addLayout(form)

        if self._can_edit:
            save_row = QHBoxLayout()
            save_row.addStretch()
            self._save_btn = QPushButton("Save Classification & Name")
            self._save_btn.setObjectName("PrimaryBtn")
            self._save_btn.clicked.connect(self._save_overview)
            save_row.addWidget(self._save_btn)
            ov_layout.addLayout(save_row)
        ov_layout.addStretch()

        self._tabs.addTab(self._overview_tab, "Overview")

        # Tab 2: Network Addresses
        self._addr_table = self._create_table(["IP Address", "Version", "Primary", "First Seen", "Last Seen"])
        self._tabs.addTab(self._addr_table, "Network Addresses")

        # Tab 3: Discovery Information
        self._obs_table = self._create_table(
            ["Timestamp", "Method", "Status", "Latency (ms)", "Loss %", "Open Ports", "Interface"]
        )
        self._tabs.addTab(self._obs_table, "Discovery Information")

        # Tab 4: History
        self._history_table = self._create_table(["Timestamp", "Event Type", "Old Value", "New Value", "Details"])
        self._tabs.addTab(self._history_table, "History")

        # Tab 5: Events
        self._events_table = self._create_table(["Timestamp", "Severity", "Type", "Message", "Read"])
        self._tabs.addTab(self._events_table, "Events")

        # Bottom close button
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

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
            self._addr_table.setItem(r, 2, QTableWidgetItem("Yes" if a.is_primary else "No"))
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
            self._events_table.setItem(r, 4, QTableWidgetItem("Yes" if ev.is_read else "Unread"))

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
        QMessageBox.information(self, "Saved", "Device classification and display name updated.")
