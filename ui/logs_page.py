"""Logs page with filtering, search, export, and enterprise terminal table."""
import logging

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QPushButton, QTableWidget, QTableWidgetItem,
    QComboBox, QLineEdit, QHeaderView, QAbstractItemView,
    QFileDialog, QScrollArea, QStackedWidget
)
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QBrush

from services.monitoring_service import MonitoringService
from utils.logger import memory_handler
from ui.components import (
    StatusBadge, SearchBar, DataTable, EmptyStateWidget, SectionHeader, ConfirmDialog
)

logger = logging.getLogger(__name__)


class LogsPage(QWidget):
    """Application logs viewer page."""

    show_toast = Signal(str, str)

    def __init__(self, monitoring_service: MonitoringService, parent=None):
        super().__init__(parent)
        self._mon_service = monitoring_service
        self._last_record_count = 0

        self._setup_ui()

        # Auto-refresh timer
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._incremental_load)
        self._refresh_timer.start(3000)

        # Initial load
        self._load_logs()

    def _setup_ui(self) -> None:
        """Build logs page layout."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 20, 28, 28)
        layout.setSpacing(16)

        # Header
        header = SectionHeader(
            "System Logs & Diagnostic Console",
            "Real-time event logging, socket operations, security moderation, and audit trails"
        )
        layout.addWidget(header)

        # Controls Card
        controls_frame = QFrame()
        controls_frame.setObjectName("toolbarCard")
        controls_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        c_layout = QHBoxLayout(controls_frame)
        c_layout.setContentsMargins(16, 12, 16, 12)
        c_layout.setSpacing(12)

        lvl_lbl = QLabel("Level:")
        lvl_lbl.setProperty("role", "muted")
        lvl_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        c_layout.addWidget(lvl_lbl)

        self._level_filter = QComboBox()
        self._level_filter.addItems(["ALL LEVELS", "DEBUG", "INFO", "WARNING", "ERROR"])
        self._level_filter.currentIndexChanged.connect(self._load_logs)
        c_layout.addWidget(self._level_filter)

        self._search_input = SearchBar("Search logs by keyword, source, or message...")
        self._search_input.text_changed.connect(self._filter_logs)
        c_layout.addWidget(self._search_input, 1)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.clicked.connect(self._load_logs)
        c_layout.addWidget(refresh_btn)

        export_btn = QPushButton("Export File")
        export_btn.setCursor(Qt.PointingHandCursor)
        export_btn.clicked.connect(self._export_logs)
        c_layout.addWidget(export_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setProperty("variant", "danger")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_logs)
        c_layout.addWidget(clear_btn)

        layout.addWidget(controls_frame)

        # Meta counter row
        meta_row = QHBoxLayout()
        self._count_label = QLabel("0 entries recorded")
        self._count_label.setProperty("role", "muted")
        self._count_label.setStyleSheet("font-size: 12px; font-weight: 500;")
        meta_row.addWidget(self._count_label)
        meta_row.addStretch()
        layout.addLayout(meta_row)

        # View Stack (Table vs Empty State)
        self._view_stack = QStackedWidget()

        # Log Table
        self._table = DataTable(["Timestamp", "Severity", "Source", "Log Message"])
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Interactive)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.setColumnWidth(2, 130)

        self._view_stack.addWidget(self._table)

        # Empty State
        self._empty_state = EmptyStateWidget(
            title="Log Stream Is Empty",
            message="No system logs or diagnostic events have been recorded yet.",
            icon="📝"
        )
        self._view_stack.addWidget(self._empty_state)

        layout.addWidget(self._view_stack, 1)

    def _load_logs(self) -> None:
        """Load logs from memory handler and database."""
        raw_level = self._level_filter.currentText()
        level = None if "ALL" in raw_level else raw_level

        records = memory_handler.get_records(level=level)
        self._last_record_count = len(records)
        self._populate_table(records)

    def _incremental_load(self) -> None:
        """Lightweight check: only re-populate if record count changed."""
        current_count = memory_handler.record_count
        if current_count != self._last_record_count:
            self._load_logs()

    def _populate_table(self, records: list) -> None:
        """Populate table with log records."""
        self._table.setRowCount(0)
        if not records:
            self._view_stack.setCurrentWidget(self._empty_state)
            self._count_label.setText("0 entries recorded")
            return

        self._view_stack.setCurrentWidget(self._table)
        self._table.setRowCount(len(records))

        mono_font = QFont("Consolas", 10)

        for i, rec in enumerate(records):
            ts = rec.get('timestamp', '') if isinstance(rec, dict) else getattr(rec, 'timestamp', '')
            lvl = rec.get('level', 'INFO') if isinstance(rec, dict) else getattr(rec, 'level', 'INFO')
            src = (rec.get('module') or rec.get('source') or 'app') if isinstance(rec, dict) else getattr(rec, 'source', 'app')
            msg = rec.get('message', '') if isinstance(rec, dict) else getattr(rec, 'message', '')

            # Timestamp
            t_item = QTableWidgetItem(str(ts))
            t_item.setFont(mono_font)
            t_item.setForeground(QBrush(QColor("#94a3b8")))
            self._table.setItem(i, 0, t_item)

            # Severity badge
            lvl_badge = StatusBadge(str(lvl), str(lvl))
            self._table.setCellWidget(i, 1, lvl_badge)

            # Source / Logger
            s_item = QTableWidgetItem(str(src))
            s_item.setFont(mono_font)
            s_item.setForeground(QBrush(QColor("#38bdf8")))
            self._table.setItem(i, 2, s_item)

            # Message
            m_item = QTableWidgetItem(str(msg))
            m_item.setForeground(QBrush(QColor("#e2e8f0")))
            self._table.setItem(i, 3, m_item)

        self._count_label.setText(f"{len(records)} entries loaded")
        self._filter_logs()

    def _filter_logs(self, query: str = "") -> None:
        """Filter table rows based on search input."""
        search = self._search_input.text().lower()
        visible = 0

        for row in range(self._table.rowCount()):
            match = True
            if search:
                match = False
                for col in range(self._table.columnCount()):
                    item = self._table.item(row, col)
                    if item and search in item.text().lower():
                        match = True
                        break
            self._table.setRowHidden(row, not match)
            if match:
                visible += 1

        self._count_label.setText(
            f"Showing {visible} of {self._table.rowCount()} entries"
            if search else f"{self._table.rowCount()} entries loaded"
        )

    def _export_logs(self) -> None:
        """Export logs to a text file."""
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Export System Logs", "lan_manager_logs.txt",
            "Text Files (*.txt);;All Files (*)"
        )
        if file_path:
            records = memory_handler.get_records()
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(f"=== LAN Connection Manager Diagnostic Logs ===\n\n")
                    for r in records:
                        ts = r.get('timestamp', '') if isinstance(r, dict) else getattr(r, 'timestamp', '')
                        lvl = r.get('level', 'INFO') if isinstance(r, dict) else getattr(r, 'level', 'INFO')
                        src = (r.get('module') or r.get('source') or 'app') if isinstance(r, dict) else getattr(r, 'source', 'app')
                        msg = r.get('message', '') if isinstance(r, dict) else getattr(r, 'message', '')
                        f.write(f"[{ts}] [{lvl:<7}] [{src}] {msg}\n")
                self.show_toast.emit(f"Exported {len(records)} logs successfully", "success")
            except OSError as e:
                self.show_toast.emit(f"Export failed: {str(e)}", "error")

    def _clear_logs(self) -> None:
        """Clear memory log records."""
        dialog = ConfirmDialog(
            "Clear System Logs",
            "Are you sure you want to clear the active memory log records? Diagnostic entries will be removed from view.",
            confirm_label="Clear Logs",
            danger=True,
            parent=self
        )
        if dialog.exec():
            memory_handler.clear()
            self._load_logs()
            self.show_toast.emit("Log records cleared", "info")

    def refresh(self) -> None:
        """Refresh logs data."""
        self._load_logs()
