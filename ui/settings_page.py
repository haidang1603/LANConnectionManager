"""Settings page with grouped tabs for Appearance, Network, File Transfer, Security & System."""

import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.config import config
from app.i18n import get_language_manager
from database.database import DatabaseManager
from database.repository import SettingsRepository
from ui.components import ConfirmDialog, SectionHeader

logger = logging.getLogger(__name__)


class SettingsPage(QWidget):
    """Application settings page with professional tabs, validation, backup/restore, and health check."""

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
        """Build tabbed settings page layout."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 24)
        outer.setSpacing(16)

        self._page_header = SectionHeader(
            self._lang_mgr.tr_key("settings.title"),
            self._lang_mgr.tr_key("settings.subtitle"),
        )
        outer.addWidget(self._page_header)

        self._tabs = QTabWidget()
        outer.addWidget(self._tabs, 1)

        # ─── Tab 1: General & Appearance ───────────────────────────────────
        tab_app = QWidget()
        app_scroll = QScrollArea()
        app_scroll.setWidgetResizable(True)
        app_scroll.setFrameShape(QFrame.NoFrame)
        app_inner = QWidget()
        app_v = QVBoxLayout(app_inner)
        app_v.setContentsMargins(16, 16, 16, 16)
        app_v.setSpacing(16)

        app_card = QFrame()
        app_card.setObjectName("card")
        app_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        app_card_layout = QVBoxLayout(app_card)
        app_card_layout.setContentsMargins(20, 16, 20, 16)
        app_card_layout.setSpacing(12)

        self._app_header = SectionHeader(
            self._lang_mgr.tr_key("settings.theme_title"),
            self._lang_mgr.tr_key("settings.theme_sub"),
        )
        app_card_layout.addWidget(self._app_header)

        app_form = QFormLayout()
        app_form.setSpacing(12)

        self._theme_combo = QComboBox()
        self._theme_combo.addItem(self._lang_mgr.tr_key("settings.theme_dark"), "dark")
        self._theme_combo.addItem(self._lang_mgr.tr_key("settings.theme_light"), "light")
        self._theme_combo.setFixedWidth(160)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_changed)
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

        self._toasts_chk = QCheckBox("Enable in-app toast notifications")
        self._toasts_chk.setChecked(True)
        self._notif_label = QLabel("Notifications:")
        app_form.addRow(self._notif_label, self._toasts_chk)

        self._chat_history_chk = QCheckBox("Persist LAN Chat messages in SQLite history")
        self._chat_history_chk.setChecked(True)
        self._chat_label = QLabel("LAN Chat:")
        app_form.addRow(self._chat_label, self._chat_history_chk)

        app_card_layout.addLayout(app_form)
        app_v.addWidget(app_card)
        app_v.addStretch()
        app_scroll.setWidget(app_inner)
        tl1 = QVBoxLayout(tab_app)
        tl1.setContentsMargins(0, 0, 0, 0)
        tl1.addWidget(app_scroll)
        self._tabs.addTab(tab_app, "General & Appearance")

        # ─── Tab 2: Network & Scanner ──────────────────────────────────────
        tab_net = QWidget()
        net_scroll = QScrollArea()
        net_scroll.setWidgetResizable(True)
        net_scroll.setFrameShape(QFrame.NoFrame)
        net_inner = QWidget()
        net_v = QVBoxLayout(net_inner)
        net_v.setContentsMargins(16, 16, 16, 16)
        net_v.setSpacing(16)

        net_card = QFrame()
        net_card.setObjectName("card")
        net_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        net_card_layout = QVBoxLayout(net_card)
        net_card_layout.setContentsMargins(20, 16, 20, 16)
        net_card_layout.setSpacing(12)

        self._net_header = SectionHeader(
            self._lang_mgr.tr_key("settings.net_title"),
            self._lang_mgr.tr_key("settings.net_sub"),
        )
        net_card_layout.addWidget(self._net_header)

        net_form = QFormLayout()
        net_form.setSpacing(12)

        self._scan_timeout = QSpinBox()
        self._scan_timeout.setRange(1, 30)
        self._scan_timeout.setValue(1)
        self._scan_timeout.setSuffix(" sec")
        self._scan_timeout.setFixedWidth(160)
        self._lbl_scan_timeout = QLabel("Scan Timeout:")
        net_form.addRow(self._lbl_scan_timeout, self._scan_timeout)

        self._default_port = QSpinBox()
        self._default_port.setRange(1, 65535)
        self._default_port.setValue(5000)
        self._default_port.setFixedWidth(160)
        self._lbl_default_port = QLabel("Default TCP Port:")
        net_form.addRow(self._lbl_default_port, self._default_port)

        self._udp_port = QSpinBox()
        self._udp_port.setRange(1, 65535)
        self._udp_port.setValue(5001)
        self._udp_port.setFixedWidth(160)
        self._lbl_udp_port = QLabel("Default UDP Port:")
        net_form.addRow(self._lbl_udp_port, self._udp_port)

        self._scan_threads = QSpinBox()
        self._scan_threads.setRange(10, 200)
        self._scan_threads.setValue(50)
        self._scan_threads.setSuffix(" threads")
        self._scan_threads.setFixedWidth(160)
        self._lbl_scan_threads = QLabel("Concurrent Scan Threads:")
        net_form.addRow(self._lbl_scan_threads, self._scan_threads)

        self._discovery_interval = QSpinBox()
        self._discovery_interval.setRange(10, 3600)
        self._discovery_interval.setValue(60)
        self._discovery_interval.setSuffix(" sec")
        self._discovery_interval.setFixedWidth(160)
        self._lbl_discovery_interval = QLabel("Discovery Interval:")
        net_form.addRow(self._lbl_discovery_interval, self._discovery_interval)

        self._stale_threshold = QSpinBox()
        self._stale_threshold.setRange(1, 20)
        self._stale_threshold.setValue(3)
        self._stale_threshold.setSuffix(" missed probes")
        self._stale_threshold.setFixedWidth(160)
        self._lbl_stale_threshold = QLabel("Device Stale Threshold:")
        net_form.addRow(self._lbl_stale_threshold, self._stale_threshold)

        net_card_layout.addLayout(net_form)
        net_v.addWidget(net_card)
        net_v.addStretch()
        net_scroll.setWidget(net_inner)
        tl2 = QVBoxLayout(tab_net)
        tl2.setContentsMargins(0, 0, 0, 0)
        tl2.addWidget(net_scroll)
        self._tabs.addTab(tab_net, "Network & Scanner")

        # ─── Tab 3: File Transfer & Limits ─────────────────────────────────
        tab_ft = QWidget()
        ft_scroll = QScrollArea()
        ft_scroll.setWidgetResizable(True)
        ft_scroll.setFrameShape(QFrame.NoFrame)
        ft_inner = QWidget()
        ft_v = QVBoxLayout(ft_inner)
        ft_v.setContentsMargins(16, 16, 16, 16)
        ft_v.setSpacing(16)

        ft_card = QFrame()
        ft_card.setObjectName("card")
        ft_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        ft_layout = QVBoxLayout(ft_card)
        ft_layout.setContentsMargins(20, 16, 20, 16)
        ft_layout.setSpacing(12)

        self._ft_header = SectionHeader(
            "File Transfer & Resource Defaults",
            "Default size limits, bandwidth throttling, daily quota, and save folder"
        )
        ft_layout.addWidget(self._ft_header)

        ft_form = QFormLayout()
        ft_form.setSpacing(12)

        self._max_upload_mb = QSpinBox()
        self._max_upload_mb.setRange(1, 10240)
        self._max_upload_mb.setValue(100)
        self._max_upload_mb.setSuffix(" MB")
        self._max_upload_mb.setFixedWidth(160)
        self._lbl_max_upload_mb = QLabel("Max Upload Size:")
        ft_form.addRow(self._lbl_max_upload_mb, self._max_upload_mb)

        self._max_upload_kbps = QSpinBox()
        self._max_upload_kbps.setRange(0, 1000000)
        self._max_upload_kbps.setValue(0)
        self._max_upload_kbps.setSuffix(" KB/s (0=unlimited)")
        self._max_upload_kbps.setFixedWidth(200)
        self._lbl_max_upload_kbps = QLabel("Max Upload Speed:")
        ft_form.addRow(self._lbl_max_upload_kbps, self._max_upload_kbps)

        self._max_download_kbps = QSpinBox()
        self._max_download_kbps.setRange(0, 1000000)
        self._max_download_kbps.setValue(0)
        self._max_download_kbps.setSuffix(" KB/s (0=unlimited)")
        self._max_download_kbps.setFixedWidth(200)
        self._lbl_max_download_kbps = QLabel("Max Download Speed:")
        ft_form.addRow(self._lbl_max_download_kbps, self._max_download_kbps)

        self._daily_quota_mb = QSpinBox()
        self._daily_quota_mb.setRange(0, 102400)
        self._daily_quota_mb.setValue(1024)
        self._daily_quota_mb.setSuffix(" MB (0=unlimited)")
        self._daily_quota_mb.setFixedWidth(200)
        self._lbl_daily_quota_mb = QLabel("Default Daily Quota:")
        ft_form.addRow(self._lbl_daily_quota_mb, self._daily_quota_mb)

        dir_row = QHBoxLayout()
        self._download_dir_edit = QLineEdit(str(Path.home() / "Downloads"))
        dir_row.addWidget(self._download_dir_edit, 1)
        self._dir_browse_btn = QPushButton("Browse...")
        self._dir_browse_btn.clicked.connect(self._browse_download_dir)
        dir_row.addWidget(self._dir_browse_btn)
        self._lbl_receive_dir = QLabel("Receive Directory:")
        ft_form.addRow(self._lbl_receive_dir, dir_row)

        ft_layout.addLayout(ft_form)
        ft_v.addWidget(ft_card)
        ft_v.addStretch()
        ft_scroll.setWidget(ft_inner)
        tl3 = QVBoxLayout(tab_ft)
        tl3.setContentsMargins(0, 0, 0, 0)
        tl3.addWidget(ft_scroll)
        self._tabs.addTab(tab_ft, "File Transfer & Limits")

        # ─── Tab 4: Security & System ──────────────────────────────────────
        tab_sys = QWidget()
        sys_scroll = QScrollArea()
        sys_scroll.setWidgetResizable(True)
        sys_scroll.setFrameShape(QFrame.NoFrame)
        sys_inner = QWidget()
        sys_v = QVBoxLayout(sys_inner)
        sys_v.setContentsMargins(16, 16, 16, 16)
        sys_v.setSpacing(16)

        sec_card = QFrame()
        sec_card.setObjectName("card")
        sec_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sec_layout = QVBoxLayout(sec_card)
        sec_layout.setContentsMargins(20, 16, 20, 16)
        sec_layout.setSpacing(12)

        self._sec_header = SectionHeader(
            "Security & Authentication",
            "Session lifetime and password rules"
        )
        sec_layout.addWidget(self._sec_header)

        sec_form = QFormLayout()
        sec_form.setSpacing(12)

        self._session_timeout_min = QSpinBox()
        self._session_timeout_min.setRange(5, 10080)
        self._session_timeout_min.setValue(1440)
        self._session_timeout_min.setSuffix(" min")
        self._session_timeout_min.setFixedWidth(160)
        self._lbl_session_timeout = QLabel("Session Timeout:")
        sec_form.addRow(self._lbl_session_timeout, self._session_timeout_min)

        self._min_pw_len = QSpinBox()
        self._min_pw_len.setRange(4, 64)
        self._min_pw_len.setValue(6)
        self._min_pw_len.setSuffix(" chars")
        self._min_pw_len.setFixedWidth(160)
        self._lbl_min_pw_len = QLabel("Min Password Length:")
        sec_form.addRow(self._lbl_min_pw_len, self._min_pw_len)

        sec_layout.addLayout(sec_form)
        sys_v.addWidget(sec_card)

        db_card = QFrame()
        db_card.setObjectName("card")
        db_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        db_card_layout = QVBoxLayout(db_card)
        db_card_layout.setContentsMargins(20, 16, 20, 16)
        db_card_layout.setSpacing(12)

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
        self._lbl_db_path = QLabel("Database Path:")
        db_form.addRow(self._lbl_db_path, self._db_path_label)

        self._version_label = QLabel(f"{config.app_name} v{config.app_version}")
        self._version_label.setProperty("role", "mono")
        self._lbl_app_version = QLabel("Application Version:")
        db_form.addRow(self._lbl_app_version, self._version_label)

        db_btns = QHBoxLayout()
        self._backup_btn = QPushButton(self._lang_mgr.tr_key("settings.backup_btn"))
        self._backup_btn.setCursor(Qt.PointingHandCursor)
        self._backup_btn.clicked.connect(self._backup_database)
        db_btns.addWidget(self._backup_btn)

        self._restore_btn = QPushButton(self._lang_mgr.tr_key("settings.restore_btn"))
        self._restore_btn.setProperty("variant", "danger")
        self._restore_btn.setCursor(Qt.PointingHandCursor)
        self._restore_btn.clicked.connect(self._restore_database)
        db_btns.addWidget(self._restore_btn)

        self._health_btn = QPushButton(self._lang_mgr.tr_key("settings.health_btn"))
        self._health_btn.setCursor(Qt.PointingHandCursor)
        self._health_btn.clicked.connect(self._run_health_check)
        db_btns.addWidget(self._health_btn)
        db_btns.addStretch()
        self._lbl_db_actions = QLabel("Database & Diagnostics:")
        db_form.addRow(self._lbl_db_actions, db_btns)

        self._health_checked = False
        self._health_label = QLabel("Health status: Not checked yet")
        self._health_label.setProperty("role", "muted")
        self._health_label.setWordWrap(True)
        self._lbl_sys_health = QLabel("System Health:")
        db_form.addRow(self._lbl_sys_health, self._health_label)

        db_card_layout.addLayout(db_form)
        sys_v.addWidget(db_card)
        sys_v.addStretch()
        sys_scroll.setWidget(sys_inner)
        tl4 = QVBoxLayout(tab_sys)
        tl4.setContentsMargins(0, 0, 0, 0)
        tl4.addWidget(sys_scroll)
        self._tabs.addTab(tab_sys, "Security & System")

        # ─── Bottom Actions Row ────────────────────────────────────────────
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

        outer.addLayout(actions_row)

    def _browse_download_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, self._lang_mgr.tr_key("settings.dlg_select_dir"))
        if folder:
            self._download_dir_edit.setText(folder)

    def _load_settings(self) -> None:
        """Load settings from database."""
        try:
            self._scan_timeout.setValue(int(self._settings_repo.get("scan_timeout", "1")))
            self._default_port.setValue(int(self._settings_repo.get("default_port", "5000")))
            self._udp_port.setValue(int(self._settings_repo.get("udp_port", "5001")))
            self._scan_threads.setValue(int(self._settings_repo.get("scan_threads", "50")))
            self._discovery_interval.setValue(int(self._settings_repo.get("discovery_interval", "60")))
            self._stale_threshold.setValue(int(self._settings_repo.get("stale_threshold", "3")))

            self._max_upload_mb.setValue(int(self._settings_repo.get("max_upload_mb", "100")))
            self._max_upload_kbps.setValue(int(self._settings_repo.get("max_upload_kbps", "0")))
            self._max_download_kbps.setValue(int(self._settings_repo.get("max_download_kbps", "0")))
            self._daily_quota_mb.setValue(int(self._settings_repo.get("daily_quota_mb", "1024")))
            dl_dir = self._settings_repo.get("download_dir", str(Path.home() / "Downloads"))
            self._download_dir_edit.setText(dl_dir)

            self._session_timeout_min.setValue(int(self._settings_repo.get("session_timeout_min", "1440")))
            self._min_pw_len.setValue(int(self._settings_repo.get("min_pw_len", "6")))
            self._toasts_chk.setChecked(
                str(self._settings_repo.get("enable_toasts", "true")).lower() in ("1", "true", "yes")
            )
            self._chat_history_chk.setChecked(
                str(self._settings_repo.get("chat_save_history", "true")).lower() in ("1", "true", "yes")
            )

            theme = self._settings_repo.get("theme", "dark")
            idx = self._theme_combo.findData(theme)
            if idx >= 0:
                self._theme_combo.setCurrentIndex(idx)

            lang = self._settings_repo.get("language", self._lang_mgr.current_language)
            self._sync_lang_combo(lang)
        except Exception as e:
            logger.error("Failed to load settings: %s", e)

    def _save_settings(self) -> None:
        """Save all settings to database."""
        try:
            self._settings_repo.set("scan_timeout", str(self._scan_timeout.value()), "network")
            self._settings_repo.set("default_port", str(self._default_port.value()), "network")
            self._settings_repo.set("udp_port", str(self._udp_port.value()), "network")
            self._settings_repo.set("scan_threads", str(self._scan_threads.value()), "network")
            self._settings_repo.set("discovery_interval", str(self._discovery_interval.value()), "network")
            self._settings_repo.set("stale_threshold", str(self._stale_threshold.value()), "network")

            self._settings_repo.set("max_upload_mb", str(self._max_upload_mb.value()), "transfer")
            self._settings_repo.set("max_upload_kbps", str(self._max_upload_kbps.value()), "transfer")
            self._settings_repo.set("max_download_kbps", str(self._max_download_kbps.value()), "transfer")
            self._settings_repo.set("daily_quota_mb", str(self._daily_quota_mb.value()), "transfer")
            self._settings_repo.set("download_dir", self._download_dir_edit.text().strip(), "transfer")

            self._settings_repo.set("session_timeout_min", str(self._session_timeout_min.value()), "security")
            self._settings_repo.set("min_pw_len", str(self._min_pw_len.value()), "security")
            self._settings_repo.set("enable_toasts", "true" if self._toasts_chk.isChecked() else "false", "notifications")
            self._settings_repo.set("chat_save_history", "true" if self._chat_history_chk.isChecked() else "false", "notifications")

            self._settings_repo.set("theme", self._theme_combo.currentData() or "dark", "appearance")
            lang_code = self._lang_combo.currentData() or "en"
            self._settings_repo.set("language", lang_code, "appearance")

            self.show_toast.emit(self._lang_mgr.tr_key("settings.saved_toast"), "success")
            logger.info("Settings saved")
        except Exception as e:
            self.show_toast.emit(self._lang_mgr.tr_key("settings.save_fail", error=str(e)), "error")

    def _on_theme_changed(self, _index: int) -> None:
        theme = self._theme_combo.currentData() or "dark"
        self.theme_changed.emit(theme)

    def _sync_theme_combo(self, theme: str) -> None:
        idx = self._theme_combo.findData(theme)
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
        """Retranslate settings page labels, tabs, suffixes, and buttons."""
        if lang:
            self._sync_lang_combo(lang)
        tr_k = self._lang_mgr.tr_key
        self._page_header.set_text(tr_k("settings.title"), tr_k("settings.subtitle"))
        self._net_header.set_text(tr_k("settings.net_title"), tr_k("settings.net_sub"))
        self._app_header.set_text(tr_k("settings.theme_title"), tr_k("settings.theme_sub"))
        self._theme_label.setText(tr_k("settings.active_theme"))
        if self._theme_combo.count() >= 2:
            self._theme_combo.setItemText(0, tr_k("settings.theme_dark"))
            self._theme_combo.setItemText(1, tr_k("settings.theme_light"))
        self._lang_label.setText(tr_k("settings.language"))
        self._notif_label.setText(tr_k("settings.notif_label"))
        self._toasts_chk.setText(tr_k("settings.notif_chk"))
        self._chat_label.setText(tr_k("settings.chat_label"))
        self._chat_history_chk.setText(tr_k("settings.chat_chk"))
        self._lbl_scan_timeout.setText(tr_k("settings.scan_timeout"))
        self._lbl_default_port.setText(tr_k("settings.default_tcp_port"))
        self._lbl_udp_port.setText(tr_k("settings.default_udp_port"))
        self._lbl_scan_threads.setText(tr_k("settings.scan_threads"))
        self._lbl_discovery_interval.setText(tr_k("settings.discovery_interval"))
        self._lbl_stale_threshold.setText(tr_k("settings.stale_threshold"))
        self._scan_timeout.setSuffix(tr_k("settings.suf_sec"))
        self._scan_threads.setSuffix(tr_k("settings.suf_threads"))
        self._discovery_interval.setSuffix(tr_k("settings.suf_sec"))
        self._stale_threshold.setSuffix(tr_k("settings.suf_missed"))
        self._ft_header.set_text(tr_k("settings.ft_title"), tr_k("settings.ft_sub"))
        self._lbl_max_upload_mb.setText(tr_k("settings.max_upload_size"))
        self._lbl_max_upload_kbps.setText(tr_k("settings.max_upload_speed"))
        self._lbl_max_download_kbps.setText(tr_k("settings.max_download_speed"))
        self._lbl_daily_quota_mb.setText(tr_k("settings.daily_quota"))
        self._max_upload_kbps.setSuffix(tr_k("settings.suf_kbps_unlim"))
        self._max_download_kbps.setSuffix(tr_k("settings.suf_kbps_unlim"))
        self._daily_quota_mb.setSuffix(tr_k("settings.suf_mb_unlim"))
        self._lbl_receive_dir.setText(tr_k("settings.receive_dir"))
        self._dir_browse_btn.setText(tr_k("common.browse"))
        self._sec_header.set_text(tr_k("settings.sec_title"), tr_k("settings.sec_sub"))
        self._lbl_session_timeout.setText(tr_k("settings.session_timeout"))
        self._lbl_min_pw_len.setText(tr_k("settings.min_pw_len"))
        self._session_timeout_min.setSuffix(tr_k("settings.suf_min"))
        self._min_pw_len.setSuffix(tr_k("settings.suf_chars"))
        self._db_header.set_text(tr_k("settings.db_title"), tr_k("settings.db_sub"))
        self._lbl_db_path.setText(tr_k("settings.db_path"))
        self._lbl_app_version.setText(tr_k("settings.app_version"))
        self._lbl_db_actions.setText(tr_k("settings.db_actions"))
        self._lbl_sys_health.setText(tr_k("settings.sys_health"))
        if not self._health_checked:
            self._health_label.setText(tr_k("settings.health_not_checked"))
        self._backup_btn.setText(tr_k("settings.backup_btn"))
        self._restore_btn.setText(tr_k("settings.restore_btn"))
        self._health_btn.setText(tr_k("settings.health_btn"))
        self._reset_btn.setText(tr_k("settings.reset_btn"))
        self._save_btn.setText(tr_k("settings.save_btn"))
        self._tabs.setTabText(0, tr_k("settings.tab_general"))
        self._tabs.setTabText(1, tr_k("settings.tab_network"))
        self._tabs.setTabText(2, tr_k("settings.tab_transfer"))
        self._tabs.setTabText(3, tr_k("settings.tab_system"))

    def _reset_defaults(self) -> None:
        """Reset settings to default values."""
        tr_k = self._lang_mgr.tr_key
        dialog = ConfirmDialog(
            tr_k("settings.reset_title"),
            tr_k("settings.reset_msg"),
            confirm_label=tr_k("settings.reset_confirm"),
            danger=False,
            parent=self
        )
        if dialog.exec():
            self._scan_timeout.setValue(1)
            self._default_port.setValue(5000)
            self._udp_port.setValue(5001)
            self._scan_threads.setValue(50)
            self._discovery_interval.setValue(60)
            self._stale_threshold.setValue(3)
            self._max_upload_mb.setValue(100)
            self._max_upload_kbps.setValue(0)
            self._max_download_kbps.setValue(0)
            self._daily_quota_mb.setValue(1024)
            self._session_timeout_min.setValue(1440)
            self._min_pw_len.setValue(6)
            self._theme_combo.setCurrentIndex(0)
            self._save_settings()

    def _backup_database(self) -> None:
        """Backup SQLite database file."""
        tr_k = self._lang_mgr.tr_key
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"lan_manager_backup_{timestamp}.db"
        file_path, _ = QFileDialog.getSaveFileName(
            self, tr_k("settings.backup_title"), default_name,
            tr_k("settings.sqlite_save_filter")
        )
        if file_path:
            if self._db.backup(file_path):
                self.show_toast.emit(tr_k("settings.backup_ok"), "success")
                logger.info("Database backed up to: %s", file_path)
            else:
                self.show_toast.emit(tr_k("settings.backup_fail"), "error")

    def _restore_database(self) -> None:
        """Restore SQLite database from a validated backup snapshot."""
        tr_k = self._lang_mgr.tr_key
        file_path, _ = QFileDialog.getOpenFileName(
            self, tr_k("settings.restore_title"), "",
            tr_k("settings.sqlite_open_filter")
        )
        if not file_path:
            return
        dlg = ConfirmDialog(
            tr_k("settings.restore_confirm_title"),
            tr_k("settings.restore_confirm_msg", name=os.path.basename(file_path)),
            confirm_label=tr_k("settings.restore_confirm_btn"),
            danger=True,
            parent=self,
        )
        if dlg.exec():
            if self._db.restore(file_path):
                self._load_settings()
                self.show_toast.emit(tr_k("settings.restore_ok"), "success")
            else:
                self.show_toast.emit(tr_k("settings.restore_fail"), "error")

    def _run_health_check(self) -> str:
        """Inspect DB integrity, active network interface, IPv4/IPv6 readiness, and free disk space."""
        checks: list[str] = []
        try:
            row = self._db.fetch_one("PRAGMA integrity_check")
            db_ok = bool(row and str(row[0]).lower() == "ok")
            checks.append(f"SQLite: {'OK' if db_ok else 'ERROR'}")
        except Exception as exc:
            checks.append(f"SQLite: ERROR ({exc})")

        try:
            from network.network_utils import get_active_interface
            iface = get_active_interface()
            if iface:
                v4 = iface.get("ipv4") or "N/A"
                v6 = iface.get("ipv6_primary") or "N/A"
                checks.append(f"NIC: {iface.get('name', '?')} (IPv4={v4}, IPv6={v6})")
            else:
                checks.append("NIC: Offline")
        except Exception as exc:
            checks.append(f"NIC: ERROR ({exc})")

        try:
            db_dir = Path(getattr(self._db, "db_path", ".")).resolve().parent
            usage = shutil.disk_usage(str(db_dir))
            free_gb = usage.free / (1024 ** 3)
            checks.append(f"Disk Free: {free_gb:.1f} GB")
        except Exception as exc:
            logger.debug("Failed to inspect disk usage: %s", exc)

        summary = " | ".join(checks)
        self._health_checked = True
        self._health_label.setText(summary)
        self.show_toast.emit(self._lang_mgr.tr_key("settings.health_done"), "info")
        return summary
