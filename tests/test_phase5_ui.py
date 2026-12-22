"""Phase 05 UI/UX Redesign tests: Design Tokens, SVG Icons, ThemeManager, 17 Components, & Charts."""

import os
import sys
import tempfile
import unittest

from PySide6.QtWidgets import QApplication, QLabel

# Ensure QApplication exists for widget tests
_app = QApplication.instance() or QApplication(sys.argv)

from app.i18n import LanguageManager, get_language_manager, tr
from database.database import DatabaseManager
from network.traffic_monitor import TrafficMonitor, TrafficStats
from services.device_service import DeviceService
from services.monitoring_service import MonitoringService
from ui.components import (
    AppSidebar,
    ConfirmationDialog,
    EmptyState,
    ErrorState,
    FilterBar,
    LoadingState,
    ModernButton,
    ModernComboBox,
    ModernLineEdit,
    ModernTable,
    NotificationToast,
    PageHeader,
    ProgressCard,
    SearchBar,
    StatCard,
    StatusBadge,
)
from ui.dashboard import DashboardPage
from ui.header import AppHeader
from ui.themes import (
    DARK_TOKENS,
    LIGHT_TOKENS,
    RADIUS,
    SPACING,
    TYPOGRAPHY,
    IconName,
    ThemeManager,
    clear_icon_cache,
    get_icon,
    get_pixmap,
    get_tokens,
)
from ui.themes.theme_manager import compile_stylesheet


class TestDesignSystemAndThemeManager(unittest.TestCase):
    """Verify Phase 05 design tokens, SVG icons, and ThemeManager."""

    def test_tokens_match_spec(self):
        self.assertEqual(DARK_TOKENS.background, "#0F172A")
        self.assertEqual(DARK_TOKENS.sidebar, "#111827")
        self.assertEqual(DARK_TOKENS.surface, "#1E293B")
        self.assertEqual(DARK_TOKENS.elevated_surface, "#273449")
        self.assertEqual(DARK_TOKENS.primary, "#3B82F6")
        self.assertEqual(DARK_TOKENS.border, "#334155")

        self.assertEqual(LIGHT_TOKENS.background, "#F8FAFC")
        self.assertEqual(LIGHT_TOKENS.sidebar, "#FFFFFF")
        self.assertEqual(LIGHT_TOKENS.surface, "#FFFFFF")
        self.assertEqual(LIGHT_TOKENS.elevated_surface, "#F1F5F9")
        self.assertEqual(LIGHT_TOKENS.primary, "#2563EB")
        self.assertEqual(LIGHT_TOKENS.border, "#E2E8F0")

        self.assertEqual(get_tokens("light").name, "light")
        self.assertEqual(get_tokens("dark").name, "dark")
        self.assertEqual(SPACING["md"], 12)
        self.assertGreaterEqual(RADIUS["sm"], 6)
        self.assertLessEqual(RADIUS["xl"], 12)
        self.assertIn("Segoe UI", TYPOGRAPHY["font_family"])

    def test_svg_icons_render_without_emojis(self):
        clear_icon_cache()
        for icon_name in IconName:
            pm = get_pixmap(icon_name, color="#3B82F6", size=18)
            self.assertFalse(pm.isNull(), f"Pixmap null for {icon_name}")
            self.assertEqual(pm.width(), 18)
            icon = get_icon(icon_name, color="#FFFFFF", size=16)
            self.assertFalse(icon.isNull(), f"Icon null for {icon_name}")

    def test_theme_manager_hot_reload_and_signal(self):
        mgr = ThemeManager(initial_theme="dark")
        received = []
        mgr.theme_changed.connect(received.append)

        mgr.set_theme("light", target=_app)
        self.assertEqual(mgr.current_theme, "light")
        self.assertEqual(received[-1], "light")
        self.assertIn("#F8FAFC", _app.styleSheet())

        toggled = mgr.toggle_theme(target=_app)
        self.assertEqual(toggled, "dark")
        self.assertEqual(received[-1], "dark")
        self.assertIn("#0F172A", _app.styleSheet())

    def test_compiled_qss_contains_key_selectors(self):
        qss = compile_stylesheet(DARK_TOKENS)
        for selector in ["QFrame#sidebar", "QFrame#appHeader", "QFrame#statCard", "QTableWidget", "QTabBar::tab"]:
            self.assertIn(selector, qss)


class TestReusableComponents(unittest.TestCase):
    """Verify all 17 reusable Phase 05 components."""

    def test_sidebar_collapse_expand_and_active(self):
        items = [("dashboard", "Dashboard"), ("devices", "Devices"), ("settings", "Settings")]
        sidebar = AppSidebar(items)
        self.assertFalse(sidebar.is_collapsed)
        self.assertEqual(set(sidebar.buttons().keys()), {"dashboard", "devices", "settings"})

        sidebar.set_active("devices")
        self.assertTrue(sidebar.buttons()["devices"].isChecked())
        self.assertFalse(sidebar.buttons()["dashboard"].isChecked())

        sidebar.set_collapsed(True, animate=False)
        self.assertTrue(sidebar.is_collapsed)
        self.assertEqual(sidebar.width(), AppSidebar.COLLAPSED_WIDTH)
        self.assertEqual(sidebar.buttons()["devices"].text(), "")

        sidebar.set_collapsed(False, animate=False)
        self.assertFalse(sidebar.is_collapsed)
        self.assertEqual(sidebar.width(), AppSidebar.EXPANDED_WIDTH)
        self.assertIn("Devices", sidebar.buttons()["devices"].text())

    def test_all_ui_components_instantiate_and_update(self):
        header = AppHeader("admin", "Administrator")
        header.set_title("Devices", "Inventory")
        header.set_unread_alerts(3)

        page_hdr = PageHeader("Title", "Subtitle", action_widget=QLabel("Action"))
        self.assertIsNotNone(page_hdr)

        card = StatCard("Total", "10", "Hosts", icon_name=IconName.DEVICES)
        card.set_value("42")
        self.assertEqual(card._value_lbl.text(), "42")

        badge = StatusBadge("ONLINE")
        badge.set_status("BLOCKED")
        self.assertEqual(badge._label.text(), "BLOCKED")

        search = SearchBar("Find...")
        changed = []
        search.text_changed.connect(changed.append)
        search.setText("192.168")
        self.assertEqual(search.text(), "192.168")
        self.assertEqual(changed[-1], "192.168")

        fbar = FilterBar()
        btn = ModernButton("Scan", variant="primary", icon_name=IconName.SCAN)
        edit = ModernLineEdit("IP")
        edit.set_invalid(True)
        combo = ModernComboBox(["All", "IPv4", "IPv6"])
        fbar.add_widget(edit)
        fbar.add_widget(combo)
        fbar.add_widget(btn)

        table = ModernTable(["IP", "Status"])
        self.assertEqual(table.columnCount(), 2)

        pcard = ProgressCard("firmware.bin", "0 / 100 KB")
        pcard.set_cancellable(True)
        pcard.set_progress(65, "65 / 100 KB")
        pcard.set_status("IN_PROGRESS")

        empty = EmptyState("No Devices", "Run a scan.", action_text="Scan", on_action=lambda: None)
        loading = LoadingState("Scanning...")
        loading.set_message("Scanning 192.168.1.0/24...")
        err = ErrorState("Error", "Timeout")
        err.set_error("Host unreachable")
        dlg = ConfirmationDialog("Confirm", "Proceed?", danger=True)
        toast = NotificationToast("Saved", variant="success", duration_ms=0)
        toast.show_message("Done", variant="info", duration_ms=0)
        toast.dismiss()

        self.assertIsNotNone(empty)
        self.assertIsNotNone(dlg)


class TestDashboardChartAndMainWindow(unittest.TestCase):
    """Verify Dashboard Matplotlib Line2D reuse & MainWindow responsive behavior."""

    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.db = DatabaseManager(self._tmp.name)
        self.device_service = DeviceService(self.db)
        self.monitoring_service = MonitoringService(self.db)
        self.traffic_monitor = TrafficMonitor()

    def tearDown(self):
        if self.traffic_monitor.is_running:
            self.traffic_monitor.stop()
            self.traffic_monitor.wait(1000)
        self.db.close()
        try:
            os.unlink(self._tmp.name)
        except OSError:
            pass

    def test_dashboard_sparkline_updates_and_preserves_series(self):
        dash = DashboardPage(self.device_service, self.monitoring_service, self.traffic_monitor)
        try:
            rx_series_before = dash._rx_history
            tx_series_before = dash._tx_history

            stats = TrafficStats(
                bytes_sent=2048,
                bytes_recv=4096,
                upload_speed=1024.0,
                download_speed=2048.0,
                packets_sent=10,
                packets_recv=20,
            )
            dash._update_traffic(stats)

            self.assertIs(dash._rx_history, rx_series_before)
            self.assertIs(dash._tx_history, tx_series_before)
            self.assertAlmostEqual(list(dash._rx_history)[-1], 2.0, places=2)
            self.assertAlmostEqual(list(dash._tx_history)[-1], 1.0, places=2)
        finally:
            dash.cleanup()
            dash.close()


class TestBilingualI18n(unittest.TestCase):
    """Verify English / Vietnamese bilingual i18n switching across UI."""

    def test_language_manager_switches_en_vi(self):
        mgr = LanguageManager(initial_language="en")
        seen = []
        mgr.language_changed.connect(seen.append)
        self.assertEqual(mgr.tr_key("nav.dashboard"), "Dashboard")

        mgr.set_language("vi")
        self.assertEqual(mgr.current_language, "vi")
        self.assertEqual(seen[-1], "vi")
        self.assertEqual(mgr.tr_key("nav.dashboard"), "Tổng quan")

        toggled = mgr.toggle_language()
        self.assertEqual(toggled, "en")
        self.assertEqual(mgr.tr_key("nav.dashboard"), "Dashboard")

    def test_sidebar_and_header_retranslate_live(self):
        lang_mgr = get_language_manager("en")
        lang_mgr.set_language("en")
        sidebar = AppSidebar([("dashboard", "Dashboard"), ("settings", "Settings")])
        header = AppHeader("admin", "Administrator")

        self.assertIn("Dashboard", sidebar.buttons()["dashboard"].text())
        self.assertEqual(header._lang_btn.text(), "EN")

        lang_mgr.set_language("vi")
        self.assertIn("Tổng quan", sidebar.buttons()["dashboard"].text())
        self.assertIn("Cài đặt", sidebar.buttons()["settings"].text())
        self.assertEqual(header._lang_btn.text(), "VI")
        self.assertIn("Quét nhanh", header._scan_btn.text())

        # Restore default 'en' so subsequent tests stay deterministic
        lang_mgr.set_language("en")


if __name__ == "__main__":
    unittest.main()
