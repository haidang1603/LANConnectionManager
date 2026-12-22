"""Logs page with filtering, search, export, and enterprise terminal table."""
import logging

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QPushButton, QTableWidget, QTableWidgetItem,
    QComboBox, QLineEdit, QHeaderView, QAbstractItemView,
    QFileDialog, QScrollArea, QStackedWidget,
    QCheckBox, QDateEdit
)
from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QBrush

from app.i18n import get_language_manager
from services.monitoring_service import MonitoringService
from utils.logger import memory_handler
from ui.components import (
    StatusBadge, SearchBar, DataTable, EmptyStateWidget, SectionHeader, ConfirmDialog
)
from ui.themes import IconName, get_theme_manager

logger = logging.getLogger(__name__)


class LogsPage(QWidget):
    """Application logs viewer page."""

    show_toast = Signal(str, str)

    def __init__(self, monitoring_service: MonitoringService, parent=None):
        super().__init__(parent)
        self._mon_service = monitoring_service
        self._last_record_count = 0

        self._lang_mgr = get_language_manager()
        self._setup_ui()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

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
        self._page_header = SectionHeader(
            "System Logs & Diagnostic Console",
            "Real-time event logging, socket operations, security moderation, and audit trails"
        )
        layout.addWidget(self._page_header)

        # Controls Card
        controls_frame = QFrame()
        controls_frame.setObjectName("toolbarCard")
        controls_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        c_layout = QHBoxLayout(controls_frame)
        c_layout.setContentsMargins(16, 12, 16, 12)
        c_layout.setSpacing(10)

        self._lvl_lbl = QLabel("Level:")
        self._lvl_lbl.setProperty("role", "muted")
        self._lvl_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        c_layout.addWidget(self._lvl_lbl)

        self._level_filter = QComboBox()
        self._level_filter.addItem("ALL LEVELS", "ALL")
        for lvl in ("DEBUG", "INFO", "WARNING", "ERROR"):
            self._level_filter.addItem(lvl, lvl)
        self._level_filter.currentIndexChanged.connect(self._load_logs)
        c_layout.addWidget(self._level_filter)

        self._module_filter = QComboBox()
        self._module_filter.addItem("All Users / Modules", "ALL")
        self._module_filter.currentIndexChanged.connect(self._load_logs)
        c_layout.addWidget(self._module_filter)

        self._date_filter_chk = QCheckBox("Date:")
        self._date_filter_chk.toggled.connect(self._load_logs)
        c_layout.addWidget(self._date_filter_chk)

        self._date_from = QDateEdit(QDate.currentDate().addDays(-7))
        self._date_from.setCalendarPopup(True)
        self._date_from.setDisplayFormat("yyyy-MM-dd")
        self._date_from.dateChanged.connect(lambda _d: self._load_logs() if self._date_filter_chk.isChecked() else None)
        c_layout.addWidget(self._date_from)

        self._date_to = QDateEdit(QDate.currentDate())
        self._date_to.setCalendarPopup(True)
        self._date_to.setDisplayFormat("yyyy-MM-dd")
        self._date_to.dateChanged.connect(lambda _d: self._load_logs() if self._date_filter_chk.isChecked() else None)
        c_layout.addWidget(self._date_to)

        self._search_input = SearchBar("Search logs by keyword, source, or message...")
        self._search_input.text_changed.connect(self._filter_logs)
        c_layout.addWidget(self._search_input, 1)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setCursor(Qt.PointingHandCursor)
        self._refresh_btn.clicked.connect(self._load_logs)
        c_layout.addWidget(self._refresh_btn)

        self._export_btn = QPushButton("Export File")
        self._export_btn.setCursor(Qt.PointingHandCursor)
        self._export_btn.clicked.connect(self._export_logs)
        c_layout.addWidget(self._export_btn)

        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setProperty("variant", "danger")
        self._clear_btn.setCursor(Qt.PointingHandCursor)
        self._clear_btn.clicked.connect(self._clear_logs)
        c_layout.addWidget(self._clear_btn)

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
            icon=IconName.LOGS
        )
        self._view_stack.addWidget(self._empty_state)

        layout.addWidget(self._view_stack, 1)

    def _refresh_module_filter(self) -> None:
        log_repo = getattr(self._mon_service, "log_repo", None)
        if log_repo is None or not hasattr(log_repo, "get_modules"):
            return
        try:
            current = self._module_filter.currentData()
            modules = log_repo.get_modules()
            self._module_filter.blockSignals(True)
            self._module_filter.clear()
            self._module_filter.addItem(self._lang_mgr.tr_key("logs.all_modules"), "ALL")
            for mod in modules:
                self._module_filter.addItem(mod, mod)
            idx = self._module_filter.findData(current)
            if idx >= 0:
                self._module_filter.setCurrentIndex(idx)
            self._module_filter.blockSignals(False)
        except Exception as e:
            logger.debug("LogsPage module filter load error: %s", e)

    def _load_logs(self) -> None:
        """Load logs from database (with module/date filters) and memory handler."""
        self._refresh_module_filter()
        lvl_code = self._level_filter.currentData() or "ALL"
        level = None if lvl_code == "ALL" else str(lvl_code)

        mod_data = self._module_filter.currentData() if hasattr(self, "_module_filter") else "ALL"
        mod_arg = None if mod_data in (None, "ALL") else str(mod_data)
        use_date = hasattr(self, "_date_filter_chk") and self._date_filter_chk.isChecked()
        start_d = self._date_from.date().toString("yyyy-MM-dd") if use_date else None
        end_d = self._date_to.date().toString("yyyy-MM-dd") if use_date else None

        log_repo = getattr(self._mon_service, "log_repo", None)
        if (use_date or mod_arg) and log_repo is not None and hasattr(log_repo, "get_filtered"):
            records = log_repo.get_filtered(
                level=level,
                query=self._search_input.text().strip() or None,
                user_or_module=mod_arg,
                start_date=start_d,
                end_date=end_d,
                limit=500,
            )
            self._last_record_count = memory_handler.record_count
            self._populate_table(records)
            return

        records = memory_handler.get_records(level=level)
        if not records and log_repo is not None and hasattr(log_repo, "get_filtered"):
            records = log_repo.get_filtered(level=level, limit=200)
        self._last_record_count = len(records)
        self._populate_table(records)

    def retranslate(self, _lang: str = "") -> None:
        """Retranslate LogsPage controls for active language."""
        tr_k = self._lang_mgr.tr_key
        self._page_header.set_text(tr_k("logs.title"), tr_k("logs.subtitle"))
        self._lvl_lbl.setText(tr_k("logs.level"))
        if self._level_filter.count() > 0:
            self._level_filter.setItemText(0, tr_k("logs.all_levels"))
        if self._module_filter.count() > 0:
            self._module_filter.setItemText(0, tr_k("logs.all_modules"))
        self._date_filter_chk.setText(tr_k("logs.date_filter"))
        self._refresh_btn.setText(tr_k("logs.refresh"))
        self._export_btn.setText(tr_k("logs.export"))
        self._clear_btn.setText(tr_k("logs.clear"))
        self._search_input._input.setPlaceholderText(tr_k("logs.search_placeholder"))
        self._table.setHorizontalHeaderLabels([
            tr_k("logs.col_ts"),
            tr_k("logs.col_sev"),
            tr_k("logs.col_src"),
            tr_k("logs.col_msg"),
        ])
        self._empty_state.set_content(tr_k("logs.empty_title"), tr_k("logs.empty_msg"))
        if self._table.rowCount() == 0:
            self._count_label.setText(tr_k("logs.count_zero"))
        else:
            self._filter_logs()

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
            self._count_label.setText(self._lang_mgr.tr_key("logs.count_zero"))
            return

        self._view_stack.setCurrentWidget(self._table)
        self._table.setRowCount(len(records))

        mono_font = QFont("Consolas", 10)
        tokens = get_theme_manager().tokens

        for i, rec in enumerate(records):
            ts = rec.get('timestamp', '') if isinstance(rec, dict) else getattr(rec, 'timestamp', '')
            lvl = rec.get('level', 'INFO') if isinstance(rec, dict) else getattr(rec, 'level', 'INFO')
            src = (rec.get('module') or rec.get('source') or 'app') if isinstance(rec, dict) else getattr(rec, 'source', 'app')
            msg = rec.get('message', '') if isinstance(rec, dict) else getattr(rec, 'message', '')

            # Timestamp
            t_item = QTableWidgetItem(str(ts))
            t_item.setFont(mono_font)
            t_item.setForeground(QBrush(QColor(tokens.text_secondary)))
            self._table.setItem(i, 0, t_item)

            # Severity badge
            lvl_badge = StatusBadge(str(lvl), str(lvl))
            self._table.setCellWidget(i, 1, lvl_badge)

            # Source / Logger
            s_item = QTableWidgetItem(str(src))
            s_item.setFont(mono_font)
            s_item.setForeground(QBrush(QColor(tokens.info)))
            self._table.setItem(i, 2, s_item)

            # Message
            m_item = QTableWidgetItem(str(msg))
            m_item.setForeground(QBrush(QColor(tokens.text_primary)))
            self._table.setItem(i, 3, m_item)

        self._count_label.setText(self._lang_mgr.tr_key("logs.count_loaded", count=len(records)))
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

        tr_k = self._lang_mgr.tr_key
        total = self._table.rowCount()
        self._count_label.setText(
            tr_k("logs.count_filtered", visible=visible, total=total)
            if search else tr_k("logs.count_loaded", count=total)
        )

    def _export_logs(self) -> None:
        """Export logs to a text file."""
        tr_k = self._lang_mgr.tr_key
        file_path, _ = QFileDialog.getSaveFileName(
            self, tr_k("logs.export_title"), "lan_manager_logs.txt",
            tr_k("common.text_files_filter")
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
                self.show_toast.emit(tr_k("logs.export_ok", count=len(records)), "success")
            except OSError as e:
                self.show_toast.emit(tr_k("logs.export_fail", error=str(e)), "error")

    def _clear_logs(self) -> None:
        """Clear memory log records."""
        tr_k = self._lang_mgr.tr_key
        dialog = ConfirmDialog(
            tr_k("logs.clear_title"),
            tr_k("logs.clear_msg"),
            confirm_label=tr_k("logs.clear_confirm"),
            danger=True,
            parent=self
        )
        if dialog.exec():
            memory_handler.clear()
            self._load_logs()
            self.show_toast.emit(tr_k("logs.cleared_toast"), "info")

    def refresh(self) -> None:
        """Refresh logs data."""
        self._load_logs()

    def cleanup(self) -> None:
        """Stop auto-refresh timer cleanly."""
        if hasattr(self, "_refresh_timer") and self._refresh_timer.isActive():
            self._refresh_timer.stop()
