"""Global Application Header Bar (Phase 05 — Theme-aware + Vector SVG Icons)."""

from __future__ import annotations

import logging

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.i18n import get_language_manager
from network.network_utils import get_active_interface
from ui.components import StatusBadge
from ui.themes import IconName, get_icon, get_pixmap, get_theme_manager

logger = logging.getLogger(__name__)


class AppHeader(QFrame):
    """Top global header showing context title, network status pill, quick actions, and user role."""

    refresh_clicked = Signal()
    theme_toggled = Signal()
    scan_requested = Signal()
    alerts_clicked = Signal()
    language_toggled = Signal()
    logout_clicked = Signal()

    def __init__(self, current_user: str = "admin", user_role: str = "Administrator", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("appHeader")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(64)

        self._theme_mgr = get_theme_manager()
        self._lang_mgr = get_language_manager()
        self._net_online = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 10, 24, 10)
        layout.setSpacing(14)

        # Left: Breadcrumb + Page Title
        title_box = QVBoxLayout()
        title_box.setContentsMargins(0, 0, 0, 0)
        title_box.setSpacing(2)

        self._breadcrumb_label = QLabel("LAN COMMAND CONSOLE", self)
        self._breadcrumb_label.setObjectName("breadcrumbLabel")
        self._breadcrumb_label.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 0.9px;")
        title_box.addWidget(self._breadcrumb_label)

        self._page_title_label = QLabel("Dashboard", self)
        self._page_title_label.setObjectName("pageTitle")
        self._page_title_label.setStyleSheet("font-size: 18px; font-weight: 700;")
        title_box.addWidget(self._page_title_label)

        layout.addLayout(title_box)
        layout.addStretch()

        # Center-Right: Active Network Telemetry Pill
        self._net_pill = QFrame(self)
        self._net_pill.setObjectName("netPill")
        self._net_pill.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        net_layout = QHBoxLayout(self._net_pill)
        net_layout.setContentsMargins(12, 5, 12, 5)
        net_layout.setSpacing(8)

        self._net_dot = QFrame(self._net_pill)
        self._net_dot.setFixedSize(8, 8)
        net_layout.addWidget(self._net_dot)

        self._net_info_label = QLabel(self._lang_mgr.tr_key("header.detecting"), self._net_pill)
        self._net_info_label.setObjectName("netInfoLabel")
        net_layout.addWidget(self._net_info_label)

        layout.addWidget(self._net_pill)
        self.update_network_info()

        # Quick Scan Button
        self._scan_btn = QPushButton(" Quick Scan", self)
        self._scan_btn.setProperty("variant", "primary")
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scan_btn.setToolTip("Run quick LAN device discovery scan")
        self._scan_btn.setIconSize(QSize(15, 15))
        self._scan_btn.clicked.connect(self.scan_requested.emit)
        layout.addWidget(self._scan_btn)

        # Refresh Button
        self._refresh_btn = QPushButton(" Refresh", self)
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.setToolTip("Refresh active page data (F5)")
        self._refresh_btn.setIconSize(QSize(15, 15))
        self._refresh_btn.clicked.connect(self.refresh_clicked.emit)
        layout.addWidget(self._refresh_btn)

        # Alerts Indicator Button
        self._alerts_btn = QPushButton("", self)
        self._alerts_btn.setObjectName("iconBtn")
        self._alerts_btn.setProperty("variant", "ghost")
        self._alerts_btn.setFixedHeight(32)
        self._alerts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._alerts_btn.setToolTip("View network alerts")
        self._alerts_btn.setIconSize(QSize(16, 16))
        self._alerts_btn.clicked.connect(self.alerts_clicked.emit)
        layout.addWidget(self._alerts_btn)

        # Theme Switcher Button
        self._theme_btn = QPushButton("", self)
        self._theme_btn.setObjectName("iconBtn")
        self._theme_btn.setProperty("variant", "ghost")
        self._theme_btn.setFixedSize(32, 32)
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.setToolTip(self._lang_mgr.tr_key("header.theme_tip"))
        self._theme_btn.setIconSize(QSize(16, 16))
        self._theme_btn.clicked.connect(self.theme_toggled.emit)
        layout.addWidget(self._theme_btn)

        # Language Switcher Button (EN / VI)
        self._lang_btn = QPushButton(self._lang_mgr.current_language.upper(), self)
        self._lang_btn.setObjectName("langBtn")
        self._lang_btn.setFixedSize(36, 32)
        self._lang_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lang_btn.setToolTip(self._lang_mgr.tr_key("header.lang_tip"))
        self._lang_btn.setStyleSheet("font-size: 11px; font-weight: 700; padding: 0px;")
        self._lang_btn.clicked.connect(self._on_lang_clicked)
        layout.addWidget(self._lang_btn)

        # User Pill
        self._user_pill = QFrame(self)
        self._user_pill.setObjectName("userPill")
        self._user_pill.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        u_layout = QHBoxLayout(self._user_pill)
        u_layout.setContentsMargins(10, 4, 10, 4)
        u_layout.setSpacing(7)

        self._user_icon = QLabel(self._user_pill)
        self._user_icon.setFixedSize(16, 16)
        u_layout.addWidget(self._user_icon)

        self._user_name_lbl = QLabel(f"{current_user}", self._user_pill)
        self._user_name_lbl.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent;")
        u_layout.addWidget(self._user_name_lbl)

        self._user_role = user_role
        self._role_badge = StatusBadge(
            self._role_display(user_role),
            "ADMIN" if user_role.lower() == "administrator" else "MEMBER",
            parent=self._user_pill,
        )
        u_layout.addWidget(self._role_badge)

        self._logout_btn = QPushButton(self._lang_mgr.tr_key("header.sign_out"), self._user_pill)
        self._logout_btn.setProperty("variant", "ghost")
        self._logout_btn.setFixedHeight(24)
        self._logout_btn.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        self._logout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._logout_btn.setToolTip(self._lang_mgr.tr_key("header.sign_out_tip"))
        self._logout_btn.clicked.connect(self.logout_clicked.emit)
        u_layout.addWidget(self._logout_btn)

        layout.addWidget(self._user_pill)

        self._theme_mgr.theme_changed.connect(self._refresh_icons)
        self._lang_mgr.language_changed.connect(self.retranslate)
        self._refresh_icons()
        self.retranslate()

    def _on_lang_clicked(self) -> None:
        self._lang_mgr.toggle_language()
        self.language_toggled.emit()

    def _role_display(self, user_role: str) -> str:
        if (user_role or "").lower() == "administrator":
            return self._lang_mgr.tr_key("header.role_admin")
        return self._lang_mgr.tr_key("header.role_member")

    def retranslate(self, _lang: str = "") -> None:
        """Update header button labels and tooltips for active language."""
        self._scan_btn.setText(self._lang_mgr.tr_key("header.quick_scan"))
        self._scan_btn.setToolTip(self._lang_mgr.tr_key("header.quick_scan_tip"))
        self._refresh_btn.setText(self._lang_mgr.tr_key("header.refresh"))
        self._refresh_btn.setToolTip(self._lang_mgr.tr_key("header.refresh_tip"))
        self._alerts_btn.setToolTip(self._lang_mgr.tr_key("header.alerts_tip"))
        self._theme_btn.setToolTip(self._lang_mgr.tr_key("header.theme_tip"))
        self._lang_btn.setText(self._lang_mgr.current_language.upper())
        self._lang_btn.setToolTip(self._lang_mgr.tr_key("header.lang_tip"))
        self._logout_btn.setText(self._lang_mgr.tr_key("header.sign_out"))
        self._logout_btn.setToolTip(self._lang_mgr.tr_key("header.sign_out_tip"))
        badge_type = "ADMIN" if (self._user_role or "").lower() == "administrator" else "MEMBER"
        self._role_badge.set_status(self._role_display(self._user_role), badge_type)
        if not self._net_online:
            self.update_network_info()

    def set_user(self, username: str, user_role: str = "Member") -> None:
        """Update active signed-in username and role badge."""
        self._user_role = user_role or "Member"
        self._user_name_lbl.setText(username or "guest")
        badge_type = "ADMIN" if self._user_role.lower() == "administrator" else "MEMBER"
        self._role_badge.set_status(self._role_display(self._user_role), badge_type)

    def set_title(self, title: str, breadcrumb: str = "") -> None:
        """Update displayed title and category breadcrumb."""
        self._page_title_label.setText(title)
        crumb = breadcrumb or self._lang_mgr.tr_key("header.default_crumb")
        self._breadcrumb_label.setText(crumb.upper())

    def set_unread_alerts(self, count: int) -> None:
        """Update unread alert count indicator."""
        if count > 0:
            self._alerts_btn.setText(f" {count}")
        else:
            self._alerts_btn.setText("")

    def update_network_info(self) -> None:
        """Query active interface and update telemetry pill."""
        try:
            iface = get_active_interface()
            if iface:
                ip = iface.get("ipv4", "N/A")
                name = iface.get("name", "N/A")
                netmask = iface.get("netmask", "24")
                self._net_info_label.setText(f"{name}  |  {ip}/{netmask}")
                self._net_online = True
            else:
                self._net_info_label.setText(self._lang_mgr.tr_key("header.no_lan"))
                self._net_online = False
        except Exception as exc:
            logger.debug("Failed to detect active interface for header: %s", exc)
            self._net_info_label.setText(self._lang_mgr.tr_key("header.lan_offline"))
            self._net_online = False
        self._update_net_dot()

    def _update_net_dot(self) -> None:
        t = self._theme_mgr.tokens
        color = t.success if self._net_online else t.danger
        self._net_dot.setStyleSheet(f"background-color: {color}; border-radius: 4px;")

    def _refresh_icons(self, _theme: str = "") -> None:
        t = self._theme_mgr.tokens
        self._scan_btn.setIcon(get_icon(IconName.SCAN, color=t.text_on_primary, size=15))
        self._refresh_btn.setIcon(get_icon(IconName.REFRESH, color=t.text_primary, size=15))
        self._alerts_btn.setIcon(get_icon(IconName.ALERTS, color=t.text_secondary, size=16))
        theme_icon = IconName.SUN if self._theme_mgr.current_theme == "dark" else IconName.MOON
        self._theme_btn.setIcon(get_icon(theme_icon, color=t.text_secondary, size=16))
        self._user_icon.setPixmap(get_pixmap(IconName.USER, color=t.text_secondary, size=15))
        self._update_net_dot()
