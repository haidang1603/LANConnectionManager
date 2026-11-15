"""Settings page for network, appearance, logging, and database configuration."""
import logging
import os
from datetime import datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QPushButton, QSpinBox, QComboBox, QGroupBox,
    QFormLayout, QFileDialog, QScrollArea, QApplication
)
from PySide6.QtCore import Qt, Signal

from app.i18n import get_language_manager
from database.database import DatabaseManager
from database.repository import SettingsRepository
from ui.components import SectionHeader, ConfirmDialog

logger = logging.getLogger(__name__)


class SettingsPage(QWidget):
    """Application settings page with professional cards and validation."""

    show_toast = Signal(str, str)
    theme_changed = Signal(str)
    language_changed = Signal(str)

    def __init__(self, db: DatabaseManager, parent=None):
        super().__init__(parent)
        self._db = db
        self._settings_repo = SettingsRepository(db)
        self._lang_mgr = get_language_manager()
        self._setup_ui()
        self._load_settings()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

    def _setup_ui(self) -> None:
        """Build settings page layout."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(20)

        # Header
        self._page_header = SectionHeader(
            self._lang_mgr.tr_key("settings.title"),
            self._lang_mgr.tr_key("settings.subtitle"),
        )
        layout.addWidget(self._page_header)

        # ─── Group 1: Network & Socket Engine ───
        net_card = QFrame()
        net_card.setObjectName("card")
        net_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        net_card_layout = QVBoxLayout(net_card)
        net_card_layout.setContentsMargins(22, 18, 22, 18)
        net_card_layout.setSpacing(14)

        self._net_header = SectionHeader(
            self._lang_mgr.tr_key("settings.net_title"),
            self._lang_mgr.tr_key("settings.net_sub"),
        )
        net_card_layout.addWidget(self._net_header)

        net_form = QFormLayout()
        net_form.setSpacing(12)
        net_form.setLabelAlignment(Qt.AlignLeft)

        self._scan_timeout = QSpinBox()
        self._scan_timeout.setRange(1, 30)
        self._scan_timeout.setValue(1)
        self._scan_timeout.setSuffix(" sec")
        self._scan_timeout.setFixedWidth(140)
        net_form.addRow("Scan Timeout:", self._scan_timeout)

        self._default_port = QSpinBox()
        self._default_port.setRange(1, 65535)
        self._default_port.setValue(5000)
        self._default_port.setFixedWidth(140)
        net_form.addRow("Default TCP Port:", self._default_port)

        self._udp_port = QSpinBox()
        self._udp_port.setRange(1, 65535)
        self._udp_port.setValue(5001)
        self._udp_port.setFixedWidth(140)
        net_form.addRow("Default UDP Port:", self._udp_port)

        self._scan_threads = QSpinBox()
        self._scan_threads.setRange(10, 200)
        self._scan_threads.setValue(50)
        self._scan_threads.setSuffix(" threads")
        self._scan_threads.setFixedWidth(140)
        net_form.addRow("Concurrent Scan Threads:", self._scan_threads)

        net_card_layout.addLayout(net_form)
        layout.addWidget(net_card)

        # ─── Group 2: Appearance & Theme ────────
        app_card = QFrame()
        app_card.setObjectName("card")
        app_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        app_card_layout = QVBoxLayout(app_card)
        app_card_layout.setContentsMargins(22, 18, 22, 18)
        app_card_layout.setSpacing(14)

        self._app_header = SectionHeader(
            self._lang_mgr.tr_key("settings.theme_title"),
            self._lang_mgr.tr_key("settings.theme_sub"),
        )
        app_card_layout.addWidget(self._app_header)

        app_form = QFormLayout()
        app_form.setSpacing(12)

        self._theme_combo = QComboBox()
        self._theme_combo.addItems(["dark", "light"])
        self._theme_combo.setFixedWidth(160)
        self._theme_combo.currentTextChanged.connect(self._on_theme_changed)
        from ui.themes import get_theme_manager
        get_theme_manager().theme_changed.connect(self._sync_theme_combo)
        self._theme_label = QLabel(self._lang_mgr.tr_key("settings.active_theme"))
        app_form.addRow(self._theme_label, self._theme_combo)

        self._lang_combo = QComboBox()
        self._lang_combo.addItem("English", "en")
        self._lang_combo.addItem("Tiếng Việt", "vi")
        self._lang_combo.setFixedWidth(160)
        self._lang_combo.currentIndexChanged.connect(self._on_language_changed)
        self._lang_label = QLabel(self._lang_mgr.tr_key("settings.language"))
        app_form.addRow(self._lang_label, self._lang_combo)

        app_card_layout.addLayout(app_form)
        layout.addWidget(app_card)

        # ─── Group 3: Database & Storage ────────
        db_card = QFrame()
        db_card.setObjectName("card")
        db_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        db_card_layout = QVBoxLayout(db_card)
        db_card_layout.setContentsMargins(22, 18, 22, 18)
        db_card_layout.setSpacing(14)

        self._db_header = SectionHeader(
            self._lang_mgr.tr_key("settings.db_title"),
            self._lang_mgr.tr_key("settings.db_sub"),
        )
        db_card_layout.addWidget(self._db_header)

        db_form = QFormLayout()
        db_form.setSpacing(12)

        db_path_val = getattr(self._db, 'db_path', 'data/lan_manager.db')
        self._db_path_label = QLabel(str(db_path_val))
        self._db_path_label.setProperty("role", "mono")
        self._db_path_label.setStyleSheet("font-size: 12px;")
        db_form.addRow("Database Path:", self._db_path_label)

        self._backup_btn = QPushButton(self._lang_mgr.tr_key("settings.backup_btn"))
        self._backup_btn.setCursor(Qt.PointingHandCursor)
        self._backup_btn.clicked.connect(self._backup_database)
        db_form.addRow("Backup:", self._backup_btn)

        db_card_layout.addLayout(db_form)
        layout.addWidget(db_card)

        # ─── Bottom Actions Row ─────────────────
        actions_row = QHBoxLayout()
        actions_row.setSpacing(12)
        actions_row.addStretch()

        self._reset_btn = QPushButton(self._lang_mgr.tr_key("settings.reset_btn"))
        self._reset_btn.setCursor(Qt.PointingHandCursor)
        self._reset_btn.clicked.connect(self._reset_defaults)
        actions_row.addWidget(self._reset_btn)

        self._save_btn = QPushButton(self._lang_mgr.tr_key("settings.save_btn"))
        self._save_btn.setProperty("variant", "primary")
        self._save_btn.setCursor(Qt.PointingHandCursor)
        self._save_btn.clicked.connect(self._save_settings)
        actions_row.addWidget(self._save_btn)

        layout.addLayout(actions_row)
        layout.addStretch()

        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def _load_settings(self) -> None:
        """Load settings from database."""
        try:
            self._scan_timeout.setValue(
                int(self._settings_repo.get("scan_timeout", "1"))
            )
            self._default_port.setValue(
                int(self._settings_repo.get("default_port", "5000"))
            )
            self._udp_port.setValue(
                int(self._settings_repo.get("udp_port", "5001"))
            )
            self._scan_threads.setValue(
                int(self._settings_repo.get("scan_threads", "50"))
            )

            theme = self._settings_repo.get("theme", "dark")
            idx = self._theme_combo.findText(theme)
            if idx >= 0:
                self._theme_combo.setCurrentIndex(idx)

            lang = self._settings_repo.get("language", self._lang_mgr.current_language)
            self._sync_lang_combo(lang)
        except Exception as e:
            logger.error("Failed to load settings: %s", e)

    def _save_settings(self) -> None:
        """Save settings to database."""
        try:
            self._settings_repo.set("scan_timeout", str(self._scan_timeout.value()))
            self._settings_repo.set("default_port", str(self._default_port.value()))
            self._settings_repo.set("udp_port", str(self._udp_port.value()))
            self._settings_repo.set("scan_threads", str(self._scan_threads.value()))
            self._settings_repo.set("theme", self._theme_combo.currentText())
            lang_code = self._lang_combo.currentData() or "en"
            self._settings_repo.set("language", lang_code)

            self.show_toast.emit(self._lang_mgr.tr_key("settings.saved_toast"), "success")
            logger.info("Settings saved")
        except Exception as e:
            self.show_toast.emit(f"Failed to save settings: {str(e)}", "error")

    def _on_theme_changed(self, theme: str) -> None:
        """Handle theme dropdown change."""
        self.theme_changed.emit(theme)

    def _sync_theme_combo(self, theme: str) -> None:
        """Sync dropdown without re-emitting when theme is toggled elsewhere."""
        idx = self._theme_combo.findText(theme)
        if idx >= 0 and self._theme_combo.currentIndex() != idx:
            self._theme_combo.blockSignals(True)
            self._theme_combo.setCurrentIndex(idx)
            self._theme_combo.blockSignals(False)

    def _on_language_changed(self, _index: int) -> None:
        lang = self._lang_combo.currentData() or "en"
        self._lang_mgr.set_language(lang)
        self.language_changed.emit(lang)

    def _sync_lang_combo(self, lang: str) -> None:
        idx = self._lang_combo.findData(lang)
        if idx >= 0 and self._lang_combo.currentIndex() != idx:
            self._lang_combo.blockSignals(True)
            self._lang_combo.setCurrentIndex(idx)
            self._lang_combo.blockSignals(False)

    def retranslate(self, lang: str = "") -> None:
        """Retranslate settings page labels and buttons."""
        if lang:
            self._sync_lang_combo(lang)
        tr_k = self._lang_mgr.tr_key
        self._page_header.set_text(tr_k("settings.title"), tr_k("settings.subtitle"))
        self._net_header.set_text(tr_k("settings.net_title"), tr_k("settings.net_sub"))
        self._app_header.set_text(tr_k("settings.theme_title"), tr_k("settings.theme_sub"))
        self._theme_label.setText(tr_k("settings.active_theme"))
        self._lang_label.setText(tr_k("settings.language"))
        self._db_header.set_text(tr_k("settings.db_title"), tr_k("settings.db_sub"))
        self._backup_btn.setText(tr_k("settings.backup_btn"))
        self._reset_btn.setText(tr_k("settings.reset_btn"))
        self._save_btn.setText(tr_k("settings.save_btn"))

    def _reset_defaults(self) -> None:
        """Reset settings to default values."""
        dialog = ConfirmDialog(
            "Reset Preferences",
            "Are you sure you want to restore default configuration settings for ports and timeouts?",
            confirm_label="Reset",
            danger=False,
            parent=self
        )
        if dialog.exec():
            self._scan_timeout.setValue(1)
            self._default_port.setValue(5000)
            self._udp_port.setValue(5001)
            self._scan_threads.setValue(50)
            self._theme_combo.setCurrentText("dark")
            self._save_settings()

    def _backup_database(self) -> None:
        """Backup database file."""
        source = getattr(self._db, 'db_path', 'data/lan_manager.db')
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"lan_manager_backup_{timestamp}.db"

        file_path, _ = QFileDialog.getSaveFileName(
            self, "Backup Database", default_name,
            "SQLite Database (*.db);;All Files (*)"
        )
        if file_path:
            import shutil
            try:
                shutil.copy2(source, file_path)
                self.show_toast.emit("Database backup created successfully", "success")
                logger.info("Database backed up to: %s", file_path)
            except OSError as e:
                self.show_toast.emit(f"Backup failed: {str(e)}", "error")
