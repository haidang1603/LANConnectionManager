"""
ui/alerts_page.py - Network Alert Center page for Phase 03.
Displays network change events with severity/type/unread filtering, search,
mark-as-read actions, and event detail inspection.
"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.constants import EventSeverity
from database.database import DatabaseManager as Database
from database.models import NetworkEvent
from services.network_event_service import NetworkEventService


_SEVERITY_COLORS = {
    EventSeverity.INFO.value: "#38BDF8",
    EventSeverity.WARNING.value: "#F59E0B",
    EventSeverity.CRITICAL.value: "#EF4444",
}


class AlertsPage(QWidget):
    """Alert Center for viewing and managing network events."""

    unread_count_changed = Signal(int)

    def __init__(self, db: Database, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._db = db
        self._event_service = NetworkEventService(db)
        self._events: List[NetworkEvent] = []
        self._setup_ui()
        self.refresh()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        # Header
        top_row = QHBoxLayout()
        self._page_title_lbl = QLabel("Network Alerts & Events")
        self._page_title_lbl.setObjectName("sectionTitle")
        top_row.addWidget(self._page_title_lbl)
        top_row.addStretch()

        self._unread_badge = QLabel("0 unread")
        self._unread_badge.setObjectName("statusBadge")
        self._unread_badge.setProperty("variant", "info")
        top_row.addWidget(self._unread_badge)

        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

        self._mark_read_btn = QPushButton("Mark Selected Read")
        self._mark_read_btn.clicked.connect(self._mark_selected_read)
        top_row.addWidget(self._mark_read_btn)

        self._mark_all_btn = QPushButton("Mark All Read")
        self._mark_all_btn.setObjectName("PrimaryBtn")
        self._mark_all_btn.clicked.connect(self._mark_all_read)
        top_row.addWidget(self._mark_all_btn)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self.refresh)
        top_row.addWidget(self._refresh_btn)

        layout.addLayout(top_row)

        # Filters
        filter_row = QHBoxLayout()
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search IP, message, or event type...")
        self._search_input.textChanged.connect(self.refresh)
        filter_row.addWidget(self._search_input, 2)

        self._severity_combo = QComboBox()
        self._severity_combo.addItems(["All Severities", EventSeverity.INFO.value, EventSeverity.WARNING.value, EventSeverity.CRITICAL.value])
        self._severity_combo.currentIndexChanged.connect(self.refresh)
        filter_row.addWidget(self._severity_combo)

        self._type_combo = QComboBox()
        self._type_combo.addItems([
            "All Event Types",
            "NEW_DEVICE",
            "DEVICE_RECOVERED",
            "DEVICE_STALE",
            "DEVICE_UNREACHABLE",
            "IP_CHANGED",
            "MAC_CHANGED",
            "HOSTNAME_CHANGED",
            "INTERFACE_UP",
            "INTERFACE_DOWN",
            "GATEWAY_CHANGED",
            "DISCOVERY_FAILED",
        ])
        self._type_combo.currentIndexChanged.connect(self.refresh)
        filter_row.addWidget(self._type_combo)

        self._unread_only_cb = QCheckBox("Unread only")
        self._unread_only_cb.stateChanged.connect(self.refresh)
        filter_row.addWidget(self._unread_only_cb)

        layout.addLayout(filter_row)

        # Events table
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["Timestamp", "Severity", "Type", "IP Address", "Message", "Status"])
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self._table, 3)

        # Event details pane
        detail_frame = QFrame()
        detail_frame.setObjectName("Card")
        detail_layout = QVBoxLayout(detail_frame)
        detail_layout.setContentsMargins(12, 10, 12, 10)
        detail_title = QLabel("Event Details")
        detail_title.setStyleSheet("font-weight: bold;")
        detail_layout.addWidget(detail_title)

        self._details_text = QTextEdit()
        self._details_text.setReadOnly(True)
        self._details_text.setMaximumHeight(110)
        self._details_text.setPlaceholderText("Select an event above to inspect details.")
        detail_layout.addWidget(self._details_text)
        layout.addWidget(detail_frame, 1)

    def retranslate(self, _lang: str = "") -> None:
        if hasattr(self, "_lang_mgr") and hasattr(self, "_page_title_lbl"):
            self._page_title_lbl.setText(self._lang_mgr.tr_key("alerts.title"))

    def refresh(self) -> None:
        sev = self._severity_combo.currentText()
        severity_filter = None if sev == "All Severities" else sev
        ev_type = self._type_combo.currentText()
        type_filter = None if ev_type == "All Event Types" else ev_type
        unread_only = self._unread_only_cb.isChecked()
        search = self._search_input.text().strip()

        self._events = self._event_service.get_events(
            severity=severity_filter,
            event_type=type_filter,
            unread_only=unread_only,
            search=search,
            limit=300,
        )

        self._table.setRowCount(0)
        for ev in self._events:
            r = self._table.rowCount()
            self._table.insertRow(r)
            ts_item = QTableWidgetItem((ev.created_at or "")[:19].replace("T", " "))
            ts_item.setData(Qt.ItemDataRole.UserRole, ev.id)
            sev_item = QTableWidgetItem(ev.severity)
            sev_item.setForeground(QColor(_SEVERITY_COLORS.get(ev.severity, "#E2E8F0")))
            type_item = QTableWidgetItem(ev.event_type)
            ip_item = QTableWidgetItem(ev.device_label or "—")
            msg_item = QTableWidgetItem(ev.title)
            status_item = QTableWidgetItem("Read" if ev.is_read else "Unread")

            if not ev.is_read:
                bold = QFont()
                bold.setBold(True)
                for item in (ts_item, sev_item, type_item, ip_item, msg_item, status_item):
                    item.setFont(bold)

            self._table.setItem(r, 0, ts_item)
            self._table.setItem(r, 1, sev_item)
            self._table.setItem(r, 2, type_item)
            self._table.setItem(r, 3, ip_item)
            self._table.setItem(r, 4, msg_item)
            self._table.setItem(r, 5, status_item)

        unread = self._event_service.count_unread()
        self._unread_badge.setText(f"{unread} unread")
        self.unread_count_changed.emit(unread)

    def _on_selection_changed(self) -> None:
        row = self._table.currentRow()
        if row < 0 or row >= len(self._events):
            self._details_text.clear()
            return
        ev = self._events[row]
        self._details_text.setPlainText(
            f"Event: {ev.event_type} [{ev.severity}]\n"
            f"Timestamp: {ev.created_at}\n"
            f"Device / IP: {ev.device_label or 'N/A'}\n"
            f"Message: {ev.title}\n"
            f"Details: {ev.description or 'None'}"
        )

    def _mark_selected_read(self) -> None:
        row = self._table.currentRow()
        if row < 0 or row >= len(self._events):
            return
        ev = self._events[row]
        if ev.id is not None:
            self._event_service.mark_read(ev.id)
            self.refresh()

    def _mark_all_read(self) -> None:
        self._event_service.mark_all_read()
        self.refresh()
