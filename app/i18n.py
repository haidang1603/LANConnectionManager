"""Bilingual internationalization (English / Vietnamese) manager for LAN Connection Manager."""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import QObject, QSettings, Signal


SUPPORTED_LANGUAGES = ("en", "vi")

TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "en": {
        # Navigation & Sidebar
        "nav.dashboard": "Dashboard",
        "nav.admin": "LAN Admin",
        "nav.devices": "Devices",
        "nav.topology": "Topology",
        "nav.alerts": "Alerts",
        "nav.connections": "Connections",
        "nav.utilities": "Utilities",
        "nav.monitor": "Monitor",
        "nav.logs": "System Logs",
        "nav.settings": "Settings",
        "sidebar.section.core": "CORE",
        "sidebar.section.operations": "OPERATIONS",
        "sidebar.section.administration": "ADMINISTRATION",
        "sidebar.brand_sub": "Dual-Stack v5.0",
        "sidebar.collapse": "Collapse sidebar",
        "sidebar.expand": "Expand sidebar",
        "sidebar.host": "Host: Dual-Stack",

        # Header & Page Titles
        "header.quick_scan": " Quick Scan",
        "header.quick_scan_tip": "Run quick LAN device discovery scan",
        "header.refresh": " Refresh",
        "header.refresh_tip": "Refresh active page data (F5)",
        "header.alerts_tip": "View network alerts",
        "header.theme_tip": "Toggle Light / Dark theme",
        "header.lang_tip": "Switch language (English / Tiếng Việt)",
        "header.no_lan": "No Active LAN",
        "header.lan_offline": "LAN Offline",
        "header.detecting": "Detecting LAN...",

        "page.dashboard.title": "System Overview & Telemetry",
        "page.dashboard.crumb": "LAN Command Center",
        "page.admin.title": "LAN Administration & Access Control",
        "page.admin.crumb": "Security & Governance",
        "page.devices.title": "Hardware Discovery & ARP/NDP Scanner",
        "page.devices.crumb": "Subnet Inventory",
        "page.topology.title": "Network Topology & Link Map",
        "page.topology.crumb": "Discovery & Mapping",
        "page.alerts.title": "Network Alerts & Change Events",
        "page.alerts.crumb": "Monitoring & Incidents",
        "page.connections.title": "Socket & Connection Manager",
        "page.connections.crumb": "Networking Services",
        "page.utilities.title": "Dual-Stack Network Utilities",
        "page.utilities.crumb": "Diagnostics & Tools",
        "page.monitor.title": "Bandwidth & Traffic Velocity",
        "page.monitor.crumb": "Performance Telemetry",
        "page.logs.title": "Diagnostic Events & System Logs",
        "page.logs.crumb": "Security Audit Trail",
        "page.settings.title": "Application Preferences",
        "page.settings.crumb": "Engine Configuration",

        # Dashboard
        "dashboard.total_devices": "Total Devices",
        "dashboard.total_devices_sub": "Discovered hosts",
        "dashboard.online_devices": "Online Devices",
        "dashboard.online_devices_sub": "Reachable via ICMP",
        "dashboard.offline_devices": "Offline Devices",
        "dashboard.offline_devices_sub": "Unreachable / Idle",
        "dashboard.established_sockets": "Established Sockets",
        "dashboard.established_sockets_sub": "Active TCP connections",
        "dashboard.stale_devices": "Stale Devices",
        "dashboard.stale_devices_sub": "Missed recent probe",
        "dashboard.new_devices": "Newly Discovered",
        "dashboard.new_devices_sub": "Recent new-device events",
        "dashboard.unread_alerts": "Unread Alerts",
        "dashboard.unread_alerts_sub": "Network change events",
        "dashboard.net_adapter_title": "Local Network Adapter",
        "dashboard.net_adapter_sub": "Current physical/virtual adapter configuration and addressing",
        "dashboard.throughput_title": "Network Throughput & I/O",
        "dashboard.throughput_sub": "Real-time bandwidth velocity and total packet counters",
        "dashboard.download_rate": "Download Rate",
        "dashboard.download_rate_sub": "Incoming bandwidth",
        "dashboard.upload_rate": "Upload Rate",
        "dashboard.upload_rate_sub": "Outgoing bandwidth",
        "dashboard.total_recv": "Total Received",
        "dashboard.total_recv_sub": "Cumulative RX",
        "dashboard.total_sent": "Total Sent",
        "dashboard.total_sent_sub": "Cumulative TX",
        "dashboard.sparkline_title": "LIVE RX / TX (KB/s)",
        "dashboard.activity_title": "System Activity & Diagnostics",
        "dashboard.activity_sub": "Latest network events, scan discoveries, and socket alerts",
        "dashboard.quick_ops_title": "Quick Operations",
        "dashboard.quick_ops_sub": "One-click shortcuts to key administrative tools",
        "dashboard.quick_scan": "  Launch LAN Scanner",
        "dashboard.quick_admin": "  Open LAN Admin Console",
        "dashboard.quick_conn": "  Active Connections & Sockets",
        "dashboard.quick_mon": "  Real-Time Bandwidth Monitor",
        "dashboard.quick_util": "  Dual-Stack Network Utilities",

        # Devices Page
        "devices.title": "Dual-Stack Device Discovery (ARP & NDP)",
        "devices.subtitle": "Scan IPv4/IPv6 devices, inspect NDP Neighbor Cache, and verify ICMP/ICMPv6 latency",
        "devices.scan_target": "Scan Target:",
        "devices.start_scan": "Start Scan",
        "devices.stop": "Stop",
        "devices.refresh": "Refresh",
        "devices.ready": "Ready to scan",
        "devices.allocate": "Allocate Resources",
        "devices.block": "Block / Unblock",

        # Monitor Page
        "monitor.title": "Bandwidth & Throughput Telemetry",
        "monitor.subtitle": "Continuous real-time capture of interface ingress/egress velocities and packet counters",

        # Logs Page
        "logs.title": "System Logs & Diagnostic Console",
        "logs.subtitle": "Real-time event logging, socket operations, security moderation, and audit trails",
        "logs.level": "Level:",
        "logs.refresh": "Refresh",
        "logs.export": "Export File",
        "logs.clear": "Clear",
        "logs.search_placeholder": "Search logs by keyword, source, or message...",

        # Settings Page
        "settings.title": "Application Preferences & Configuration",
        "settings.subtitle": "Fine-tune network scan engine, socket port allocations, visual presentation, and database persistence",
        "settings.net_title": "Network & Discovery Parameters",
        "settings.net_sub": "Subnet scanner timeouts and default listening ports",
        "settings.theme_title": "Visual Theme & Language",
        "settings.theme_sub": "Adjust dark/light presentation modes and interface language",
        "settings.active_theme": "Active Theme:",
        "settings.language": "Language:",
        "settings.db_title": "Database Persistence Engine",
        "settings.db_sub": "Local SQLite repository path and snapshot backup/restore tools",
        "settings.backup_btn": "Create Backup Snapshot",
        "settings.restore_btn": "Restore Database",
        "settings.health_btn": "Run Health Check",
        "settings.reset_btn": "Reset Defaults",
        "settings.save_btn": "Save Preferences",
        "settings.saved_toast": "Preferences saved successfully",
        "settings.tab_general": "General & Appearance",
        "settings.tab_network": "Network & Scanner",
        "settings.tab_transfer": "File Transfer & Limits",
        "settings.tab_system": "Security & System",

        # Alerts / Topology / Utilities / Connections / Admin
        "alerts.title": "Alert Center & Network Change Events",
        "topology.title": "Network Topology Map",
        "utilities.title": "Dual-Stack Network Utilities",
        "connections.title": "Socket & Connection Manager",
        "connections.chat_mute": "Mute User",
        "connections.chat_block": "Block User",
        "connections.chat_delete": "Delete User",
        "connections.chat_filter": "Speech Filter Rules",
        "admin.title": "LAN Administration & Access Control",

        # Common
        "common.cancel": "Cancel",
        "common.confirm": "Confirm",
        "common.retry": "Retry",
    },
    "vi": {
        # Navigation & Sidebar
        "nav.dashboard": "Tổng quan",
        "nav.admin": "Quản trị LAN",
        "nav.devices": "Thiết bị",
        "nav.topology": "Sơ đồ mạng",
        "nav.alerts": "Cảnh báo",
        "nav.connections": "Kết nối",
        "nav.utilities": "Tiện ích",
        "nav.monitor": "Giám sát",
        "nav.logs": "Nhật ký",
        "nav.settings": "Cài đặt",
        "sidebar.section.core": "CỐT LÕI",
        "sidebar.section.operations": "VẬN HÀNH",
        "sidebar.section.administration": "QUẢN TRỊ",
        "sidebar.brand_sub": "Dual-Stack v5.0",
        "sidebar.collapse": "Thu gọn thanh bên",
        "sidebar.expand": "Mở rộng thanh bên",
        "sidebar.host": "Máy chủ: Dual-Stack",

        # Header & Page Titles
        "header.quick_scan": " Quét nhanh",
        "header.quick_scan_tip": "Chạy quét nhanh thiết bị trong mạng LAN",
        "header.refresh": " Làm mới",
        "header.refresh_tip": "Làm mới dữ liệu trang hiện tại (F5)",
        "header.alerts_tip": "Xem cảnh báo mạng",
        "header.theme_tip": "Chuyển đổi giao diện Sáng / Tối",
        "header.lang_tip": "Đổi ngôn ngữ (Tiếng Việt / English)",
        "header.no_lan": "Không có mạng LAN",
        "header.lan_offline": "LAN ngoại tuyến",
        "header.detecting": "Đang dò mạng LAN...",

        "page.dashboard.title": "Tổng quan hệ thống & Đo lường",
        "page.dashboard.crumb": "Trung tâm điều khiển LAN",
        "page.admin.title": "Quản trị LAN & Kiểm soát truy cập",
        "page.admin.crumb": "Bảo mật & Chính sách",
        "page.devices.title": "Khám phá thiết bị & Quét ARP/NDP",
        "page.devices.crumb": "Danh sách mạng con",
        "page.topology.title": "Sơ đồ mạng & Bản đồ liên kết",
        "page.topology.crumb": "Phát hiện & Ánh xạ",
        "page.alerts.title": "Cảnh báo mạng & Sự kiện thay đổi",
        "page.alerts.crumb": "Giám sát & Sự cố",
        "page.connections.title": "Quản lý Socket & Kết nối",
        "page.connections.crumb": "Dịch vụ mạng",
        "page.utilities.title": "Tiện ích mạng Dual-Stack",
        "page.utilities.crumb": "Chẩn đoán & Công cụ",
        "page.monitor.title": "Băng thông & Tốc độ lưu lượng",
        "page.monitor.crumb": "Đo lường hiệu năng",
        "page.logs.title": "Sự kiện chẩn đoán & Nhật ký hệ thống",
        "page.logs.crumb": "Nhật ký kiểm toán",
        "page.settings.title": "Tùy chọn ứng dụng",
        "page.settings.crumb": "Cấu hình hệ thống",

        # Dashboard
        "dashboard.total_devices": "Tổng thiết bị",
        "dashboard.total_devices_sub": "Máy chủ đã phát hiện",
        "dashboard.online_devices": "Đang trực tuyến",
        "dashboard.online_devices_sub": "Phản hồi qua ICMP",
        "dashboard.offline_devices": "Ngoại tuyến",
        "dashboard.offline_devices_sub": "Không phản hồi / Chờ",
        "dashboard.established_sockets": "Socket đang mở",
        "dashboard.established_sockets_sub": "Kết nối TCP hoạt động",
        "dashboard.stale_devices": "Thiết bị gián đoạn",
        "dashboard.stale_devices_sub": "Bỏ lỡ lần dò gần nhất",
        "dashboard.new_devices": "Mới phát hiện",
        "dashboard.new_devices_sub": "Sự kiện thiết bị mới",
        "dashboard.unread_alerts": "Cảnh báo chưa đọc",
        "dashboard.unread_alerts_sub": "Sự kiện thay đổi mạng",
        "dashboard.net_adapter_title": "Bộ điều hợp mạng cục bộ",
        "dashboard.net_adapter_sub": "Cấu hình và địa chỉ IPv4/IPv6 hiện tại của card mạng",
        "dashboard.throughput_title": "Lưu lượng mạng & I/O",
        "dashboard.throughput_sub": "Tốc độ băng thông thời gian thực và tổng gói tin",
        "dashboard.download_rate": "Tốc độ tải xuống",
        "dashboard.download_rate_sub": "Băng thông nhận vào",
        "dashboard.upload_rate": "Tốc độ tải lên",
        "dashboard.upload_rate_sub": "Băng thông gửi đi",
        "dashboard.total_recv": "Tổng đã nhận",
        "dashboard.total_recv_sub": "Tổng RX tích lũy",
        "dashboard.total_sent": "Tổng đã gửi",
        "dashboard.total_sent_sub": "Tổng TX tích lũy",
        "dashboard.sparkline_title": "LƯU LƯỢNG RX / TX (KB/s)",
        "dashboard.activity_title": "Hoạt động hệ thống & Chẩn đoán",
        "dashboard.activity_sub": "Các sự kiện mạng, kết quả quét và cảnh báo mới nhất",
        "dashboard.quick_ops_title": "Thao tác nhanh",
        "dashboard.quick_ops_sub": "Truy cập nhanh các công cụ quản trị chính",
        "dashboard.quick_scan": "  Mở trình quét LAN",
        "dashboard.quick_admin": "  Bảng điều khiển Quản trị LAN",
        "dashboard.quick_conn": "  Kết nối & Socket hoạt động",
        "dashboard.quick_mon": "  Giám sát băng thông trực tiếp",
        "dashboard.quick_util": "  Tiện ích mạng Dual-Stack",

        # Devices Page
        "devices.title": "Khám phá thiết bị Dual-Stack (ARP & NDP)",
        "devices.subtitle": "Quét thiết bị IPv4/IPv6, kiểm tra bộ đệm NDP và đo độ trễ ICMP/ICMPv6",
        "devices.scan_target": "Mục tiêu quét:",
        "devices.start_scan": "Bắt đầu quét",
        "devices.stop": "Dừng",
        "devices.refresh": "Làm mới",
        "devices.ready": "Sẵn sàng quét",
        "devices.allocate": "Cấp tài nguyên (MB)",
        "devices.block": "Chặn / Bỏ chặn",

        # Monitor Page
        "monitor.title": "Đo lường băng thông & Lưu lượng",
        "monitor.subtitle": "Theo dõi liên tục tốc độ vào/ra và bộ đếm gói tin theo thời gian thực",

        # Logs Page
        "logs.title": "Nhật ký hệ thống & Bảng chẩn đoán",
        "logs.subtitle": "Ghi nhận sự kiện thời gian thực, thao tác socket, bảo mật và kiểm toán",
        "logs.level": "Mức độ:",
        "logs.refresh": "Làm mới",
        "logs.export": "Xuất tệp",
        "logs.clear": "Xóa",
        "logs.search_placeholder": "Tìm nhật ký theo từ khóa, nguồn hoặc nội dung...",

        # Settings Page
        "settings.title": "Tùy chọn & Cấu hình ứng dụng",
        "settings.subtitle": "Tinh chỉnh bộ quét mạng, cổng socket mặc định, giao diện và lưu trữ cơ sở dữ liệu",
        "settings.net_title": "Tham số Mạng & Khám phá",
        "settings.net_sub": "Thời gian chờ quét mạng con và cổng lắng nghe mặc định",
        "settings.theme_title": "Giao diện & Ngôn ngữ",
        "settings.theme_sub": "Chọn chế độ Sáng/Tối và ngôn ngữ hiển thị (Tiếng Việt / English)",
        "settings.active_theme": "Giao diện:",
        "settings.language": "Ngôn ngữ:",
        "settings.db_title": "Hệ thống lưu trữ cơ sở liệu",
        "settings.db_sub": "Đường dẫn SQLite cục bộ và công cụ sao lưu / khôi phục dữ liệu",
        "settings.backup_btn": "Tạo bản sao lưu",
        "settings.restore_btn": "Khôi phục dữ liệu",
        "settings.health_btn": "Kiểm tra hệ thống",
        "settings.reset_btn": "Khôi phục mặc định",
        "settings.save_btn": "Lưu tùy chọn",
        "settings.saved_toast": "Đã lưu tùy chọn thành công",
        "settings.tab_general": "Chung & Giao diện",
        "settings.tab_network": "Mạng & Quét thiết bị",
        "settings.tab_transfer": "Truyền tệp & Hạn mức",
        "settings.tab_system": "Bảo mật & Hệ thống",

        # Alerts / Topology / Utilities / Connections / Admin
        "alerts.title": "Trung tâm cảnh báo & Sự kiện mạng",
        "topology.title": "Bản đồ cấu trúc mạng",
        "utilities.title": "Tiện ích mạng Dual-Stack",
        "connections.title": "Quản lý Socket & Kết nối",
        "connections.chat_mute": "Cấm chat (Mute)",
        "connections.chat_block": "Chặn tài khoản",
        "connections.chat_delete": "Xóa người dùng",
        "connections.chat_filter": "Lọc phát ngôn",
        "admin.title": "Quản trị LAN & Phân quyền",

        # Common
        "common.cancel": "Hủy",
        "common.confirm": "Xác nhận",
        "common.retry": "Thử lại",
    },
}


class LanguageManager(QObject):
    """Manages active UI language ('en' / 'vi'), persistence, and live retranslation signals."""

    language_changed = Signal(str)

    def __init__(self, initial_language: Optional[str] = None, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._settings = QSettings("LANConnectionManager", "DesktopApp")
        if initial_language is None:
            saved = self._settings.value("ui/language", "en")
            initial_language = str(saved) if saved else "en"
        self._current_language: str = self._normalize(initial_language)

    @staticmethod
    def _normalize(lang: str | None) -> str:
        val = (lang or "").strip().lower()
        return "vi" if val.startswith("vi") else "en"

    @property
    def current_language(self) -> str:
        return self._current_language

    def set_language(self, lang: str) -> str:
        """Set active language ('en' or 'vi'), persist, and emit language_changed."""
        normalized = self._normalize(lang)
        self._current_language = normalized
        self._settings.setValue("ui/language", normalized)
        self.language_changed.emit(normalized)
        return normalized

    def toggle_language(self) -> str:
        """Toggle between English ('en') and Vietnamese ('vi')."""
        next_lang = "vi" if self._current_language == "en" else "en"
        return self.set_language(next_lang)

    def tr_key(self, key: str, **kwargs) -> str:
        """Translate a key in the active language, falling back to English then key."""
        lang_map = TRANSLATIONS.get(self._current_language, TRANSLATIONS["en"])
        text = lang_map.get(key) or TRANSLATIONS["en"].get(key) or key
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text


_DEFAULT_LANG_MANAGER: Optional[LanguageManager] = None


def get_language_manager(initial_language: Optional[str] = None) -> LanguageManager:
    """Return the shared LanguageManager singleton."""
    global _DEFAULT_LANG_MANAGER
    if _DEFAULT_LANG_MANAGER is None:
        _DEFAULT_LANG_MANAGER = LanguageManager(initial_language=initial_language)
    elif initial_language is not None and initial_language.strip().lower() in SUPPORTED_LANGUAGES:
        _DEFAULT_LANG_MANAGER._current_language = LanguageManager._normalize(initial_language)
    return _DEFAULT_LANG_MANAGER


def tr(key: str, **kwargs) -> str:
    """Convenience shorthand for translating a UI key in the active language."""
    return get_language_manager().tr_key(key, **kwargs)
