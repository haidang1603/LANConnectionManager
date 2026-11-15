"""Tests for the Redesigned Enterprise UI/UX Components and Pages."""
import os
import unittest
import tempfile
import shutil

os.environ['QT_QPA_PLATFORM'] = 'offscreen'

from PySide6.QtWidgets import QApplication

# Ensure QApplication singleton exists for widget testing
_app = QApplication.instance() or QApplication([])

from database.database import DatabaseManager
from services.device_service import DeviceService
from services.monitoring_service import MonitoringService
from services.connection_service import ConnectionService
from network.traffic_monitor import TrafficMonitor

from ui.components import (
    StatusBadge, StatCard, SearchBar, DataTable,
    EmptyStateWidget, SectionHeader, ConfirmDialog
)
from ui.header import AppHeader
from ui.dashboard import DashboardPage
from ui.devices_page import DevicesPage
from ui.monitor_page import MonitorPage
from ui.logs_page import LogsPage
from ui.settings_page import SettingsPage
from ui.main_window import MainWindow


class TestUIComponents(unittest.TestCase):
    """Test individual enterprise UI components."""

    def test_status_badge_presets(self):
        """Test StatusBadge correctly renders standard network/user states."""
        badge = StatusBadge("ONLINE")
        self.assertEqual(badge._label.text(), "ONLINE")

        badge.set_status("BLOCKED")
        self.assertEqual(badge._label.text(), "BLOCKED")

        badge_tcp = StatusBadge("TCP", "TCP")
        self.assertEqual(badge_tcp._label.text(), "TCP")

        badge_muted = StatusBadge("MUTED", "MUTED")
        self.assertEqual(badge_muted._label.text(), "MUTED")

    def test_stat_card_updates(self):
        """Test StatCard value and subtitle updates."""
        card = StatCard("Active Sockets", "12", "Live TCP/UDP", "#0ea5e9")
        self.assertEqual(card._value_lbl.text(), "12")
        self.assertEqual(card._sub_lbl.text(), "Live TCP/UDP")

        card.set_value("25")
        card.set_subtitle("Updated sockets")
        self.assertEqual(card._value_lbl.text(), "25")
        self.assertEqual(card._sub_lbl.text(), "Updated sockets")

    def test_search_bar_signals(self):
        """Test SearchBar emits text_changed and clears."""
        search = SearchBar("Search testing...")
        emitted_texts = []
        search.text_changed.connect(lambda t: emitted_texts.append(t))

        search._input.setText("192.168.1.1")
        self.assertEqual(search.text(), "192.168.1.1")
        self.assertIn("192.168.1.1", emitted_texts)

        search.clear()
        self.assertEqual(search.text(), "")

    def test_app_header_updates(self):
        """Test AppHeader title and network telemetry updates."""
        header = AppHeader(current_user="admin", user_role="Administrator")
        self.assertEqual(header._user_name_lbl.text(), "admin")

        header.set_title("Test Title", "TEST CATEGORY")
        self.assertEqual(header._page_title_label.text(), "Test Title")
        self.assertEqual(header._breadcrumb_label.text(), "TEST CATEGORY")

        header.update_network_info()
        self.assertTrue(len(header._net_info_label.text()) > 0)


class TestUIPagesIntegration(unittest.TestCase):
    """Test full page instantiations and interactions."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_ui.db")
        DatabaseManager._instance = None
        self.db = DatabaseManager(self.db_path)
        self.device_service = DeviceService(self.db)
        self.monitoring_service = MonitoringService(self.db)
        self.conn_service = ConnectionService(self.db)
        self.traffic_monitor = TrafficMonitor()

    def tearDown(self):
        self.db.close()
        DatabaseManager._instance = None
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_dashboard_page(self):
        """Test DashboardPage initialization and refresh."""
        page = DashboardPage(self.device_service, self.monitoring_service, self.traffic_monitor)
        self.assertIsNotNone(page._total_card)
        self.assertIsNotNone(page._online_card)
        self.assertIsNotNone(page._active_card)
        page.refresh()

    def test_devices_page(self):
        """Test DevicesPage initialization, search filter, and mode toggles."""
        page = DevicesPage(self.device_service, self.db)
        self.assertIsNotNone(page._table)
        self.assertIsNotNone(page._search_input)

        # Mode toggles
        page._on_mode_changed(1)  # Subnet CIDR
        self.assertFalse(page._subnet_input.isHidden())
        page._on_mode_changed(2)  # Range
        self.assertFalse(page._start_ip.isHidden())
        page._on_mode_changed(0)  # Auto
        self.assertTrue(page._subnet_input.isHidden())

        page.refresh()

    def test_monitor_page(self):
        """Test MonitorPage charts and stats."""
        page = MonitorPage(self.traffic_monitor)
        self.assertIsNotNone(page._download_chart)
        self.assertIsNotNone(page._upload_chart)
        page.refresh()

    def test_logs_page(self):
        """Test LogsPage loading and search filter."""
        page = LogsPage(self.monitoring_service)
        self.assertIsNotNone(page._table)
        page.refresh()

    def test_settings_page(self):
        """Test SettingsPage loading and defaults."""
        page = SettingsPage(self.db)
        self.assertIsNotNone(page._scan_timeout)
        self.assertIsNotNone(page._theme_combo)

    def test_main_window_navigation(self):
        """Test MainWindow navigation between all pages."""
        win = MainWindow()
        self.assertIsNotNone(win._header)

        # Navigate through all tabs
        for nav_key in ["dashboard", "admin", "devices", "connections", "monitor", "logs", "settings"]:
            win._navigate(nav_key)
            self.assertEqual(win._stack.currentWidget(), win._pages[nav_key])

        # Test theme toggle
        initial_theme = win._current_theme
        win._toggle_theme()
        self.assertNotEqual(win._current_theme, initial_theme)

        win.close()


if __name__ == "__main__":
    unittest.main()
