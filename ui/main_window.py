"""Main window with sidebar navigation and stacked content pages."""
import logging
from typing import Optional

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QPushButton, QLabel, QStackedWidget, QFrame,
    QStatusBar, QApplication
)
from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QRect
from PySide6.QtGui import QFont, QIcon

from app.config import config
from app.constants import NAV_ITEMS
from network.network_utils import get_local_ip, get_active_interface
from database.database import DatabaseManager
from services.device_service import DeviceService
from services.connection_service import ConnectionService
from services.monitoring_service import MonitoringService
from services.member_service import MemberService
from services.block_service import BlockManagementService
from network.traffic_monitor import TrafficMonitor

from ui.components import AppSidebar, NotificationToast
from ui.header import AppHeader
from ui.themes import get_theme_manager
from ui.dashboard import DashboardPage
from ui.admin_page import AdminPage
from ui.devices_page import DevicesPage
from ui.connections_page import ConnectionsPage
from ui.monitor_page import MonitorPage
from ui.logs_page import LogsPage
from ui.settings_page import SettingsPage
from ui.utilities_page import UtilitiesPage
from ui.topology_page import TopologyPage
from ui.alerts_page import AlertsPage

logger = logging.getLogger(__name__)


class ToastNotification(NotificationToast):
    """Backwards-compatible toast wrapper delegating to NotificationToast."""

    def __init__(self, parent, message: str, toast_type: str = "info"):
        variant_map = {"error": "danger", "success": "success", "warning": "warning", "info": "info"}
        super().__init__(message=message, variant=variant_map.get(toast_type, "info"), parent=parent)


class MainWindow(QMainWindow):
    """Main application window with collapsible sidebar navigation and theme management."""

    def __init__(self, authenticated_member=None, session_token: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("LAN Connection Manager")
        self.setMinimumSize(1100, 680)
        self.resize(config.window_width, config.window_height)

        # Initialize services
        self.db = DatabaseManager.get_instance(config.db_path)
        self.device_service = DeviceService(self.db)
        self.connection_service = ConnectionService(self.db)
        self.monitoring_service = MonitoringService(self.db)
        self.member_service = MemberService(self.db)
        self.block_service = BlockManagementService(self.db)
        self.traffic_monitor = TrafficMonitor()

        # Authenticated session (falls back cleanly to default admin when instantiated in tests)
        self._current_member = authenticated_member
        if self._current_member is None:
            try:
                self._current_member = self.member_service.get_member_by_username("admin")
            except Exception as exc:
                logger.debug("Failed to resolve default admin member: %s", exc)
                self._current_member = None
        self._session_token = session_token

        # Centralized ThemeManager & LanguageManager
        self._theme_mgr = get_theme_manager(config.theme)
        self._current_theme = self._theme_mgr.current_theme
        from app.i18n import get_language_manager
        from database.repository import SettingsRepository
        saved_lang = None
        try:
            saved_lang = SettingsRepository(self.db).get("language", None)
        except Exception as exc:
            logger.debug("Failed to read saved language setting: %s", exc)
        self._lang_mgr = get_language_manager(saved_lang)
        self._current_page_key = "dashboard"

        # Build UI
        self._setup_ui()
        self._apply_theme(self._current_theme)
        self._connect_signals()

        # Start traffic monitor
        self.traffic_monitor.configure(interval=1.0)
        self.traffic_monitor.start()

        # Log startup
        self.monitoring_service.log_event(
            "INFO", "main", "Application started"
        )
        logger.info("Main window initialized")

    def _setup_ui(self) -> None:
        """Build the main window layout."""
        central = QWidget()
        central.setObjectName("centralContainer")
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ─── Collapsible Sidebar ────────────────
        self._sidebar = AppSidebar(NAV_ITEMS, parent=central)
        self._sidebar.nav_clicked.connect(self._navigate)
        self._nav_buttons = self._sidebar.buttons()
        self._host_ip_label = self._sidebar.host_label()
        self._update_host_ip()
        main_layout.addWidget(self._sidebar)

        # ─── Content Area ───────────────────────
        content_area = QFrame()
        content_area.setObjectName("content_area")
        content_layout = QVBoxLayout(content_area)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # Top Header Bar
        uname = getattr(self._current_member, "username", "admin") if self._current_member else "admin"
        urole = getattr(self._current_member, "role_name", "Administrator") if self._current_member else "Administrator"
        self._header = AppHeader(current_user=uname, user_role=urole)
        self._header.refresh_clicked.connect(self._refresh_current_page)
        self._header.theme_toggled.connect(self._toggle_theme)
        self._header.scan_requested.connect(self._on_quick_scan)
        self._header.alerts_clicked.connect(lambda: self._navigate("alerts"))
        self._header.logout_clicked.connect(self._handle_logout)
        content_layout.addWidget(self._header)

        # Stacked widget for pages
        self._stack = QStackedWidget()
        self._stack.setObjectName("pageStack")

        self._pages: dict[str, QWidget] = {}

        # Create pages
        self._pages['connections'] = ConnectionsPage(
            self.connection_service, self.monitoring_service, db=self.db
        )
        self._pages['dashboard'] = DashboardPage(
            self.device_service,
            self.monitoring_service,
            self.traffic_monitor,
            service_status_provider=self._pages['connections'].get_service_statuses,
            transfer_count_provider=self._pages['connections'].active_transfer_count,
        )
        self._pages['admin'] = AdminPage(
            self.db, self.device_service, self.monitoring_service, self.traffic_monitor
        )
        self._pages['devices'] = DevicesPage(self.device_service, self.db)
        self._pages['topology'] = TopologyPage(self.db)
        self._pages['alerts'] = AlertsPage(self.db)
        self._pages['utilities'] = UtilitiesPage()
        self._pages['monitor'] = MonitorPage(self.traffic_monitor, db=self.db)
        self._pages['logs'] = LogsPage(self.monitoring_service)
        self._pages['settings'] = SettingsPage(self.db)

        for page in self._pages.values():
            self._stack.addWidget(page)

        self._apply_role_access()

        content_layout.addWidget(self._stack, 1)
        main_layout.addWidget(content_area, 1)

        # ─── Status Bar ─────────────────────────
        status_bar = QStatusBar()
        self.setStatusBar(status_bar)
        try:
            iface = get_active_interface()
            if iface:
                status_bar.showMessage(
                    f"  ●  ONLINE  │  IF: {iface.get('name','N/A')}  │  IP: {iface.get('ipv4','N/A')}  │  NET: {iface.get('netmask','N/A')}"
                )
            else:
                status_bar.showMessage("  ●  Ready")
        except Exception as exc:
            logger.debug("Failed to read active interface for status bar: %s", exc)
            status_bar.showMessage("  ●  Ready")

        # Navigate to dashboard by default
        self._navigate("dashboard")

    def _refresh_current_page(self) -> None:
        """Trigger refresh on the currently visible page."""
        current = self._stack.currentWidget()
        if hasattr(current, 'refresh'):
            current.refresh()
        if hasattr(self, '_header'):
            self._header.update_network_info()
        self._update_host_ip()

    def _toggle_theme(self) -> None:
        """Toggle between dark and light themes."""
        new_theme = "light" if self._current_theme == "dark" else "dark"
        self._apply_theme(new_theme)

    def _connect_signals(self) -> None:
        """Connect inter-page signals."""
        # Language Manager signal
        self._lang_mgr.language_changed.connect(self._on_language_changed)

        # Settings page theme change
        settings_page = self._pages.get('settings')
        if settings_page and hasattr(settings_page, 'theme_changed'):
            settings_page.theme_changed.connect(self._apply_theme)

        # Connect admin policy change to chat moderation in connections page
        admin_page = self._pages.get('admin')
        conn_page = self._pages.get('connections')
        if admin_page and conn_page:
            admin_page.policy_changed.connect(
                lambda user, allow: conn_page.set_chat_restricted(not allow)
                if hasattr(conn_page, '_chat_username') and conn_page._chat_username.text().strip() == user
                else None
            )

        # Immediately kick active TCP/Chat sessions when a device is blocked
        devices_page = self._pages.get('devices')
        if devices_page and conn_page and hasattr(devices_page, 'device_blocked'):
            devices_page.device_blocked.connect(conn_page.disconnect_blocked_device)

        # Connect dashboard quick action navigation
        dashboard_page = self._pages.get('dashboard')
        if dashboard_page and hasattr(dashboard_page, 'navigate_requested'):
            dashboard_page.navigate_requested.connect(self._navigate)

        # Connect toast signals from pages
        for page in self._pages.values():
            if hasattr(page, 'show_toast') and getattr(page, 'show_toast') is not None:
                try:
                    page.show_toast.connect(self._show_toast)
                except Exception as exc:
                    logger.debug("Failed to connect show_toast signal on %s: %s", type(page).__name__, exc)

    def _on_quick_scan(self) -> None:
        """Navigate to Devices page and trigger a scan."""
        self._navigate("devices")
        devices_page = self._pages.get("devices")
        if devices_page and hasattr(devices_page, "_start_scan"):
            devices_page._start_scan()

    def _navigate(self, key: str) -> None:
        """Navigate to a page.

        Args:
            key: Page key from NAV_ITEMS.
        """
        if key in self._pages:
            self._current_page_key = key
            self._stack.setCurrentWidget(self._pages[key])

            # Update active state via AppSidebar
            if hasattr(self, "_sidebar"):
                self._sidebar.set_active(key)
            else:
                for k, btn in self._nav_buttons.items():
                    btn.setProperty("active", k == key)
                    btn.style().unpolish(btn)
                    btn.style().polish(btn)

            # Update header title & breadcrumb (translated)
            self._update_header_for_page(key)

            # Refresh page data
            page = self._pages[key]
            if hasattr(page, 'refresh'):
                page.refresh()

            self.statusBar().showMessage(
                f"{self._lang_mgr.tr_key(f'nav.{key}')}"
            )

    def _update_header_for_page(self, key: str) -> None:
        """Update header title and breadcrumb for a page key in the active language."""
        if not hasattr(self, "_header"):
            return
        t_key = f"page.{key}.title"
        c_key = f"page.{key}.crumb"
        p_title = self._lang_mgr.tr_key(t_key)
        p_crumb = self._lang_mgr.tr_key(c_key)
        if p_title == t_key:
            p_title = key.capitalize()
        if p_crumb == c_key:
            p_crumb = "LAN COMMAND CONSOLE"
        self._header.set_title(p_title, p_crumb)

    def _on_language_changed(self, lang: str) -> None:
        """Update header and persist language choice when language switches."""
        self._update_header_for_page(self._current_page_key)
        from database.repository import SettingsRepository
        try:
            SettingsRepository(self.db).set("language", lang, "appearance")
        except Exception as exc:
            logger.debug("Failed to persist language setting: %s", exc)

    def _update_host_ip(self) -> None:
        """Update host IP display in sidebar."""
        try:
            iface = get_active_interface()
            if iface:
                self._host_ip_label.setText(
                    f"  {iface.get('ipv4', 'N/A')}"
                )
            else:
                self._host_ip_label.setText("  N/A")
        except Exception as exc:
            logger.debug("Failed to update host IP in sidebar: %s", exc)
            self._host_ip_label.setText("  N/A")

    def _apply_theme(self, theme: str) -> None:
        """Apply a theme stylesheet via ThemeManager.

        Args:
            theme: 'dark' or 'light'.
        """
        self._current_theme = self._theme_mgr.set_theme(theme)
        self._update_host_ip()

        # Save preference
        from database.repository import SettingsRepository
        try:
            settings_repo = SettingsRepository(self.db)
            settings_repo.set("theme", self._current_theme, "appearance")
        except Exception as exc:
            logger.debug("Failed to persist theme setting: %s", exc)

        logger.info("Theme changed to %s", self._current_theme)

    def _apply_role_access(self) -> None:
        """Enable or restrict admin navigation based on active user role."""
        if not self._current_member:
            return
        is_admin = getattr(self._current_member, "role_id", 2) == 1
        admin_btn = self._nav_buttons.get("admin")
        if admin_btn is not None:
            admin_btn.setVisible(is_admin)
        conn_page = self._pages.get("connections")
        if conn_page and hasattr(conn_page, "set_current_user"):
            conn_page.set_current_user(self._current_member)
        devices_page = self._pages.get("devices")
        if devices_page and hasattr(devices_page, "set_current_user"):
            devices_page.set_current_user(self._current_member)
        if not is_admin and self._current_page_key == "admin":
            self._navigate("dashboard")

    def _handle_logout(self) -> None:
        """Sign out the current user and prompt LoginDialog to switch accounts."""
        from ui.dialogs.admin_dialogs import LoginDialog
        if self._session_token:
            try:
                self.member_service.logout(self._session_token)
            except Exception as exc:
                logger.debug("Failed to close member session on logout: %s", exc)
            self._session_token = None

        dlg = LoginDialog(self.member_service, parent=self)
        if dlg.exec() and dlg.authenticated_member is not None:
            self._current_member = dlg.authenticated_member
            self._session_token = dlg.session_token
            uname = self._current_member.username
            urole = self._current_member.role_name or "Member"
            self._header.set_user(uname, urole)
            self._apply_role_access()
            self.monitoring_service.log_event("INFO", "auth", f"User switched session to '{uname}'")
            self._show_toast(f"Signed in as {uname} ({urole})", "success")

    def _show_toast(self, message: str, toast_type: str = "info") -> None:
        """Show a toast notification.

        Args:
            message: Notification message.
            toast_type: 'success', 'error', 'warning', 'info'.
        """
        toast = ToastNotification(self, message, toast_type)
        toast.setParent(self)

        # Position toast at top-right
        x = self.width() - toast.width() - 20
        y = 20
        toast.move(x, y)
        toast.show()
        toast.raise_()

    def resizeEvent(self, event) -> None:
        """Handle window resize."""
        super().resizeEvent(event)

    def closeEvent(self, event) -> None:
        """Clean up on close."""
        logger.info("Application closing...")

        # Stop traffic monitor
        if self.traffic_monitor.is_running:
            self.traffic_monitor.stop()
            self.traffic_monitor.wait(2000)

        # Stop any running services in pages
        for page in self._pages.values():
            if hasattr(page, 'cleanup'):
                page.cleanup()

        # Log shutdown
        self.monitoring_service.log_event(
            "INFO", "main", "Application closed"
        )

        # Close database
        self.db.close()

        event.accept()
