"""Dashboard page with network overview, enterprise statistics, and live telemetry."""
from collections import deque
import logging

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QScrollArea, QTableWidgetItem, QVBoxLayout, QWidget,
)

from services.device_service import DeviceService
from services.monitoring_service import MonitoringService
from network.traffic_monitor import TrafficMonitor
from network.network_utils import (
    get_active_interface, get_subnet_info, get_default_gateway,
)
from utils.helpers import format_bytes, format_speed
from ui.components import (
    ModernButton, ModernTable, StatCard, StatusBadge, SectionHeader,
    COLOR_ONLINE, COLOR_OFFLINE, COLOR_CYAN, COLOR_WARNING, COLOR_ACCENT, COLOR_PURPLE,
)
from ui.themes import IconName, get_icon, get_theme_manager

logger = logging.getLogger(__name__)


class InfoRow(QFrame):
    """Key-value technical telemetry row with SVG copy-to-clipboard action."""

    MONO_KEYS = {"IPv4 Address", "IPv6 Address", "Subnet Mask", "Gateway", "Network", "CIDR", "Interface"}

    def __init__(self, key: str, value: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("elevatedCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._key = key
        self._value = value or "—"
        self._theme_mgr = get_theme_manager()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 10, 7)
        layout.setSpacing(8)

        key_label = QLabel(key.upper(), self)
        key_label.setProperty("role", "muted")
        key_label.setStyleSheet("font-size: 11px; font-weight: 700; letter-spacing: 0.5px; min-width: 105px;")
        layout.addWidget(key_label)

        self._value_label = QLabel(self._value, self)
        self._value_label.setProperty("role", "mono")
        self._value_label.setStyleSheet("font-size: 12px; font-weight: 600;")
        layout.addWidget(self._value_label, 1)

        self._copy_btn = QPushButton("", self)
        self._copy_btn.setObjectName("iconBtn")
        self._copy_btn.setProperty("variant", "ghost")
        self._copy_btn.setFixedSize(24, 24)
        self._copy_btn.setToolTip(f"Copy {key}")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setIconSize(QSize(13, 13))
        self._copy_btn.clicked.connect(self._copy_value)
        layout.addWidget(self._copy_btn)

        self._theme_mgr.theme_changed.connect(self._refresh_theme)
        self._refresh_theme()

    def _refresh_theme(self, _theme: str = "") -> None:
        t = self._theme_mgr.tokens
        self._value_label.setStyleSheet(f"color: {t.primary}; font-size: 12px; font-weight: 600;")
        self._copy_btn.setIcon(get_icon(IconName.LOGS, color=t.text_secondary, size=13))

    def set_value(self, value: str) -> None:
        self._value = value or "—"
        self._value_label.setText(self._value)

    def _copy_value(self):
        if self._value and self._value != "—":
            QApplication.clipboard().setText(self._value)


class DualTrafficSparkline(QWidget):
    """Lightweight theme-aware dual-line QPainter sparkline for RX/TX throughput."""

    def __init__(self, rx_history: deque, tx_history: deque, parent=None):
        super().__init__(parent)
        self._rx_history = rx_history
        self._tx_history = tx_history
        self._theme_mgr = get_theme_manager()
        self.setFixedHeight(120)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self._theme_mgr.tokens
        w, h = self.width(), self.height()
        pad_x, pad_y = 10, 18

        painter.setPen(QPen(QColor(t.border), 1))
        painter.setBrush(QColor(t.background))
        painter.drawRoundedRect(0, 0, w - 1, h - 1, 8, 8)

        painter.setPen(QColor(t.text_secondary))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.drawText(QRectF(pad_x, 4, w - 2 * pad_x, 14), Qt.AlignmentFlag.AlignLeft, "LIVE RX / TX (KB/s)")

        plot_w = max(w - 2 * pad_x, 1)
        plot_h = max(h - pad_y - 8, 1)
        peak = max(max(self._rx_history, default=0.0), max(self._tx_history, default=0.0), 10.0)

        for series, color in ((self._rx_history, t.chart_rx), (self._tx_history, t.chart_tx)):
            pts = list(series)
            if len(pts) < 2:
                continue
            step = plot_w / (len(pts) - 1)
            painter.setPen(QPen(QColor(color), 1.8))
            for i in range(len(pts) - 1):
                x1 = pad_x + i * step
                y1 = pad_y + plot_h - (pts[i] / peak) * plot_h
                x2 = pad_x + (i + 1) * step
                y2 = pad_y + plot_h - (pts[i + 1] / peak) * plot_h
                painter.drawLine(int(x1), int(y1), int(x2), int(y2))

        painter.end()


class DashboardPage(QWidget):
    """Enterprise dashboard with network overview and statistics."""

    show_toast = Signal(str, str)
    navigate_requested = Signal(str)

    def __init__(self, device_service: DeviceService,
                 monitoring_service: MonitoringService,
                 traffic_monitor: TrafficMonitor,
                 service_status_provider=None,
                 transfer_count_provider=None,
                 parent=None):
        super().__init__(parent)
        self._device_service = device_service
        self._monitoring_service = monitoring_service
        self._traffic_monitor = traffic_monitor
        self._service_status_provider = service_status_provider
        self._transfer_count_provider = transfer_count_provider

        # Cache for network info (refreshed less frequently)
        self._cached_iface = None
        self._cached_gateway = None
        self._net_refresh_counter = 0
        self._NET_REFRESH_INTERVAL = 12

        self._theme_mgr = get_theme_manager()
        self._rx_history: deque[float] = deque([0.0] * 30, maxlen=30)
        self._tx_history: deque[float] = deque([0.0] * 30, maxlen=30)
        self._x_axis = list(range(30))

        self._setup_ui()
        self._connect_signals()

        # Auto-refresh timer
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self.refresh)
        self._refresh_timer.start(5000)

        # Initial data load
        self.refresh()

    def _setup_ui(self) -> None:
        """Build dashboard layout."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(20)

        # ─── Top Row: 4 Primary KPI Cards ──────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(16)

        self._total_card = StatCard("Total Devices", "0", "Discovered hosts", COLOR_CYAN, icon_name=IconName.DEVICES)
        self._online_card = StatCard("Online Devices", "0", "Reachable via ICMP", COLOR_ONLINE, icon_name=IconName.CHECK_CIRCLE)
        self._offline_card = StatCard("Offline Devices", "0", "Unreachable / Idle", COLOR_OFFLINE, icon_name=IconName.X_CIRCLE)
        self._active_card = StatCard("Established Sockets", "0", "Active TCP connections", COLOR_ACCENT, icon_name=IconName.CONNECTIONS)

        kpi_row.addWidget(self._total_card)
        kpi_row.addWidget(self._online_card)
        kpi_row.addWidget(self._offline_card)
        kpi_row.addWidget(self._active_card)
        layout.addLayout(kpi_row)

        # ─── Phase 03/06 Monitoring Indicators ───
        phase3_row = QHBoxLayout()
        phase3_row.setSpacing(16)
        self._stale_card = StatCard("Stale Devices", "0", "Missed recent probe", COLOR_WARNING, icon_name=IconName.ALERT_TRIANGLE)
        self._new_devices_card = StatCard("Newly Discovered", "0", "Recent new-device events", COLOR_CYAN, icon_name=IconName.PLUS)
        self._unread_alerts_card = StatCard("Unread Alerts", "0", "Network change events", COLOR_OFFLINE, icon_name=IconName.ALERTS)
        self._transfers_card = StatCard("Active Transfers", "0", "Ongoing & queued files", COLOR_PURPLE, icon_name=IconName.UPLOAD)
        phase3_row.addWidget(self._stale_card)
        phase3_row.addWidget(self._new_devices_card)
        phase3_row.addWidget(self._unread_alerts_card)
        phase3_row.addWidget(self._transfers_card)
        layout.addLayout(phase3_row)

        # ─── Services Status Strip & Newly Discovered Devices ─
        services_card = QFrame()
        services_card.setObjectName("card")
        services_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        srv_layout = QHBoxLayout(services_card)
        srv_layout.setContentsMargins(18, 12, 18, 12)
        srv_layout.setSpacing(14)

        self._services_lbl = QLabel("Network Services:")
        self._services_lbl.setStyleSheet("font-weight: 700; font-size: 12px;")
        srv_layout.addWidget(self._services_lbl)

        self._service_badges: dict[str, StatusBadge] = {}
        for svc_name in ("TCP Server", "UDP Listener", "LAN Chat", "File Receiver"):
            item_lbl = QLabel(f"{svc_name}:")
            item_lbl.setProperty("role", "muted")
            item_lbl.setStyleSheet("font-size: 12px;")
            badge = StatusBadge("STOPPED", "STOPPED")
            self._service_badges[svc_name] = badge
            srv_layout.addWidget(item_lbl)
            srv_layout.addWidget(badge)
        srv_layout.addStretch()
        layout.addWidget(services_card)

        # ─── Middle Section: Network Telemetry & Real-Time Bandwidth ─
        mid_layout = QHBoxLayout()
        mid_layout.setSpacing(20)

        # Left Column (55%): Network Adapter Card
        net_card = QFrame()
        net_card.setObjectName("card")
        net_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        net_card_layout = QVBoxLayout(net_card)
        net_card_layout.setContentsMargins(20, 18, 20, 18)
        net_card_layout.setSpacing(14)

        self._net_header = SectionHeader(
            "Local Network Adapter",
            "Current physical/virtual adapter configuration and addressing"
        )
        net_card_layout.addWidget(self._net_header)

        # Telemetry info rows
        info_grid = QGridLayout()
        info_grid.setSpacing(10)

        self._info_rows = {}
        fields = [
            ("Interface", ""), ("Dual-Stack", ""),
            ("IPv4 Address", ""), ("IPv6 Address", ""),
            ("Subnet Mask", ""), ("Gateway", ""),
            ("Network", ""), ("CIDR", ""),
        ]

        for i, (key, val) in enumerate(fields):
            row = InfoRow(key, val)
            self._info_rows[key] = row
            info_grid.addWidget(row, i // 2, i % 2)

        net_card_layout.addLayout(info_grid)
        mid_layout.addWidget(net_card, 55)

        # Right Column (45%): Bandwidth Throughput Cards + Live Sparkline
        bw_card = QFrame()
        bw_card.setObjectName("card")
        bw_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bw_layout = QVBoxLayout(bw_card)
        bw_layout.setContentsMargins(20, 18, 20, 18)
        bw_layout.setSpacing(12)

        self._bw_header = SectionHeader(
            "Network Throughput & I/O",
            "Real-time bandwidth velocity and total packet counters"
        )
        bw_layout.addWidget(self._bw_header)

        bw_grid = QGridLayout()
        bw_grid.setSpacing(10)

        self._download_card = StatCard("Download Rate", "0 B/s", "Incoming bandwidth", COLOR_ONLINE, icon_name=IconName.DOWNLOAD)
        self._upload_card = StatCard("Upload Rate", "0 B/s", "Outgoing bandwidth", COLOR_PURPLE, icon_name=IconName.UPLOAD)
        self._bytes_recv_card = StatCard("Total Received", "0 B", "Cumulative RX", COLOR_CYAN)
        self._bytes_sent_card = StatCard("Total Sent", "0 B", "Cumulative TX", COLOR_WARNING)

        bw_grid.addWidget(self._download_card, 0, 0)
        bw_grid.addWidget(self._upload_card, 0, 1)
        bw_grid.addWidget(self._bytes_recv_card, 1, 0)
        bw_grid.addWidget(self._bytes_sent_card, 1, 1)
        bw_layout.addLayout(bw_grid)

        # Live Theme-Aware Dual-Line Sparkline (QPainter, zero external deps)
        self._rx_line = self._rx_history
        self._tx_line = self._tx_history
        self._sparkline = DualTrafficSparkline(self._rx_history, self._tx_history, parent=bw_card)
        bw_layout.addWidget(self._sparkline)

        # Additional packet stats compatibility attributes
        self._tcp_card = StatCard("TCP Sockets", "0", "Open TCP listeners", COLOR_CYAN)
        self._udp_card = StatCard("UDP Sockets", "0", "Open UDP datagrams", COLOR_PURPLE)
        self._pkts_sent_card = StatCard("Packets Sent", "0", "Transmitted packets", COLOR_WARNING)
        self._pkts_recv_card = StatCard("Packets Recv", "0", "Received packets", COLOR_ONLINE)

        mid_layout.addWidget(bw_card, 45)
        layout.addLayout(mid_layout)

        # ─── Bottom Section: Recent Events & Quick Actions ─────
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(20)

        # Recent Activity Table (65%)
        events_frame = QFrame()
        events_frame.setObjectName("card")
        events_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        e_layout = QVBoxLayout(events_frame)
        e_layout.setContentsMargins(20, 18, 20, 18)
        e_layout.setSpacing(12)

        self._events_header = SectionHeader(
            "System Activity & Diagnostics",
            "Latest network events, scan discoveries, and socket alerts"
        )
        e_layout.addWidget(self._events_header)

        self._events_table = ModernTable(["Timestamp", "Level", "Message"])
        self._events_table.setSortingEnabled(False)
        self._events_table.setFixedHeight(190)
        self._events_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._events_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._events_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        e_layout.addWidget(self._events_table)
        bottom_layout.addWidget(events_frame, 65)

        # Quick Actions Card (35%)
        actions_frame = QFrame()
        actions_frame.setObjectName("card")
        actions_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        a_layout = QVBoxLayout(actions_frame)
        a_layout.setContentsMargins(20, 18, 20, 18)
        a_layout.setSpacing(10)

        self._actions_header = SectionHeader(
            "Quick Operations",
            "One-click shortcuts to key administrative tools"
        )
        a_layout.addWidget(self._actions_header)

        quick_actions = [
            ("dashboard.quick_scan", IconName.SCAN, "devices"),
            ("dashboard.quick_admin", IconName.ADMIN, "admin"),
            ("dashboard.quick_conn", IconName.CONNECTIONS, "connections"),
            ("dashboard.quick_mon", IconName.MONITOR, "monitor"),
            ("dashboard.quick_util", IconName.UTILITIES, "utilities"),
        ]
        self._quick_action_btns: list[tuple[str, ModernButton]] = []
        for tr_key, icon_name, target in quick_actions:
            btn = ModernButton(tr_key, variant="secondary", icon_name=icon_name, parent=actions_frame)
            btn.setStyleSheet("text-align: left; padding: 9px 14px;")
            btn.clicked.connect(lambda _checked=False, t=target: self.navigate_requested.emit(t))
            a_layout.addWidget(btn)
            self._quick_action_btns.append((tr_key, btn))

        a_layout.addStretch()

        bottom_layout.addWidget(actions_frame, 35)
        layout.addLayout(bottom_layout)

        # ─── Newly Discovered Devices Overview ─
        recent_dev_card = QFrame()
        recent_dev_card.setObjectName("card")
        recent_dev_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        rd_layout = QVBoxLayout(recent_dev_card)
        rd_layout.setContentsMargins(20, 16, 20, 16)
        rd_layout.setSpacing(10)

        self._recent_dev_header = SectionHeader(
            "Recently Discovered Devices",
            "Latest hosts observed across IPv4 and IPv6 discovery scans"
        )
        rd_layout.addWidget(self._recent_dev_header)

        self._recent_devices_table = ModernTable(["IP Address", "Hostname", "Device Type", "Discovery", "Status"])
        self._recent_devices_table.setSortingEnabled(False)
        self._recent_devices_table.setFixedHeight(175)
        self._recent_devices_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self._recent_devices_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        rd_layout.addWidget(self._recent_devices_table)
        layout.addWidget(recent_dev_card)

        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.retranslate()

    def _connect_signals(self) -> None:
        """Connect traffic monitor, theme manager, and language manager signals."""
        self._traffic_monitor.stats_updated.connect(self._update_traffic)
        self._theme_mgr.theme_changed.connect(self._apply_chart_theme)
        from app.i18n import get_language_manager
        get_language_manager().language_changed.connect(self.retranslate)

    def retranslate(self, _lang: str = "") -> None:
        """Update all Dashboard labels and cards for the active language."""
        from app.i18n import tr
        self._total_card.set_title(tr("dashboard.total_devices"))
        self._online_card.set_title(tr("dashboard.online_devices"))
        self._online_card.set_subtitle(tr("dashboard.online_devices_sub"))
        self._offline_card.set_title(tr("dashboard.offline_devices"))
        self._offline_card.set_subtitle(tr("dashboard.offline_devices_sub"))
        self._active_card.set_title(tr("dashboard.established_sockets"))
        self._stale_card.set_title(tr("dashboard.stale_devices"))
        self._stale_card.set_subtitle(tr("dashboard.stale_devices_sub"))
        self._new_devices_card.set_title(tr("dashboard.new_devices"))
        self._new_devices_card.set_subtitle(tr("dashboard.new_devices_sub"))
        self._unread_alerts_card.set_title(tr("dashboard.unread_alerts"))
        self._unread_alerts_card.set_subtitle(tr("dashboard.unread_alerts_sub"))
        self._net_header.set_text(tr("dashboard.net_adapter_title"), tr("dashboard.net_adapter_sub"))
        self._bw_header.set_text(tr("dashboard.throughput_title"), tr("dashboard.throughput_sub"))
        self._download_card.set_title(tr("dashboard.download_rate"))
        self._download_card.set_subtitle(tr("dashboard.download_rate_sub"))
        self._upload_card.set_title(tr("dashboard.upload_rate"))
        self._upload_card.set_subtitle(tr("dashboard.upload_rate_sub"))
        self._bytes_recv_card.set_title(tr("dashboard.total_recv"))
        self._bytes_recv_card.set_subtitle(tr("dashboard.total_recv_sub"))
        self._bytes_sent_card.set_title(tr("dashboard.total_sent"))
        self._bytes_sent_card.set_subtitle(tr("dashboard.total_sent_sub"))
        self._events_header.set_text(tr("dashboard.activity_title"), tr("dashboard.activity_sub"))
        self._actions_header.set_text(tr("dashboard.quick_ops_title"), tr("dashboard.quick_ops_sub"))
        if hasattr(self, "_transfers_card"):
            self._transfers_card.set_title(tr("dashboard.active_transfers"))
            self._transfers_card.set_subtitle(tr("dashboard.active_transfers_sub"))
        if hasattr(self, "_services_lbl"):
            self._services_lbl.setText(tr("dashboard.net_services"))
        if hasattr(self, "_tcp_card"):
            self._tcp_card.set_title(tr("dashboard.tcp_sockets"))
            self._tcp_card.set_subtitle(tr("dashboard.tcp_sockets_sub"))
            self._udp_card.set_title(tr("dashboard.udp_sockets"))
            self._udp_card.set_subtitle(tr("dashboard.udp_sockets_sub"))
            self._pkts_sent_card.set_title(tr("dashboard.packets_sent"))
            self._pkts_sent_card.set_subtitle(tr("dashboard.packets_sent_sub"))
            self._pkts_recv_card.set_title(tr("dashboard.packets_recv"))
            self._pkts_recv_card.set_subtitle(tr("dashboard.packets_recv_sub"))
        if hasattr(self, "_recent_dev_header"):
            self._recent_dev_header.set_text(
                tr("dashboard.recent_devices_title"),
                tr("dashboard.recent_devices_sub"),
            )
        if hasattr(self, "_recent_devices_table"):
            self._recent_devices_table.setHorizontalHeaderLabels([
                tr("dashboard.col_ip"),
                tr("dashboard.col_hostname"),
                tr("dashboard.col_device_type"),
                tr("dashboard.col_discovery"),
                tr("dashboard.col_status"),
            ])
        if hasattr(self, "_events_table"):
            self._events_table.setHorizontalHeaderLabels([
                tr("logs.col_ts"),
                tr("logs.col_sev"),
                tr("logs.col_msg"),
            ])
        for tr_key, btn in self._quick_action_btns:
            btn.setText(tr(tr_key))

    def _apply_chart_theme(self, _theme: str = "") -> None:
        """Sync sparkline colors with active theme."""
        if hasattr(self, "_sparkline"):
            self._sparkline.update()

    def _update_traffic(self, stats) -> None:
        """Update traffic cards and sparkline with real-time data."""
        self._download_card.set_value(format_speed(stats.download_speed))
        self._upload_card.set_value(format_speed(stats.upload_speed))
        self._bytes_sent_card.set_value(format_bytes(stats.bytes_sent))
        self._bytes_recv_card.set_value(format_bytes(stats.bytes_recv))
        self._pkts_sent_card.set_value(f"{stats.packets_sent:,}")
        self._pkts_recv_card.set_value(f"{stats.packets_recv:,}")

        self._rx_history.append(stats.download_speed / 1024.0)
        self._tx_history.append(stats.upload_speed / 1024.0)
        if hasattr(self, "_sparkline"):
            self._sparkline.update()

    def refresh(self) -> None:
        """Refresh all dashboard data."""
        # 1. Network Telemetry
        self._net_refresh_counter += 1
        if self._cached_iface is None or self._net_refresh_counter >= self._NET_REFRESH_INTERVAL:
            self._net_refresh_counter = 0
            try:
                self._cached_iface = get_active_interface()
                if self._cached_iface:
                    ip = self._cached_iface.get('ipv4', '')
                    mask = self._cached_iface.get('netmask', '')
                    if ip and mask:
                        self._cached_gateway = get_default_gateway()
            except Exception as e:
                logger.debug("Dashboard network info refresh error: %s", e)

        try:
            iface = self._cached_iface
            if iface:
                has_v4 = bool(iface.get('ipv4'))
                has_v6 = bool(iface.get('ipv6_enabled') or iface.get('ipv6_primary'))
                ds_status = (
                    "IPv4 + IPv6 Active" if (has_v4 and has_v6) else
                    "IPv4 Only" if has_v4 else
                    "IPv6 Only" if has_v6 else "Offline"
                )
                self._info_rows["Interface"].set_value(iface.get('name', 'N/A'))
                self._info_rows["Dual-Stack"].set_value(ds_status)
                self._info_rows["IPv4 Address"].set_value(iface.get('ipv4') or 'N/A')
                self._info_rows["IPv6 Address"].set_value(iface.get('ipv6_primary') or 'Unavailable')
                self._info_rows["Subnet Mask"].set_value(iface.get('netmask') or 'N/A')

                ip = iface.get('ipv4', '')
                mask = iface.get('netmask', '')
                if ip and mask:
                    info = get_subnet_info(ip, mask)
                    self._info_rows["Network"].set_value(info.get('network', 'N/A'))
                    self._info_rows["CIDR"].set_value(info.get('cidr', 'N/A'))
                    self._info_rows["Gateway"].set_value(self._cached_gateway or 'N/A')
        except Exception as e:
            logger.debug("Dashboard network info error: %s", e)

        # 2. Device Statistics & Phase 03 Indicators
        try:
            stats = self._device_service.get_statistics()
            self._total_card.set_value(str(stats['total']))
            self._total_card.set_subtitle(
                f"IPv4: {stats.get('ipv4', 0)}  │  IPv6: {stats.get('ipv6', 0)}"
            )
            self._online_card.set_value(str(stats['online']))
            self._offline_card.set_value(str(stats['offline']))

            repo = getattr(self._device_service, 'repo', None)
            db = getattr(repo, 'db', None) if repo is not None else None
            if repo is not None:
                from app.constants import DeviceStatus
                stale_cnt = repo.count(status=DeviceStatus.STALE.value)
                self._stale_card.set_value(str(stale_cnt))
            if db is not None:
                from database.repository import NetworkEventRepository
                ev_repo = NetworkEventRepository(db)
                self._unread_alerts_card.set_value(str(ev_repo.count_unread()))
                new_evs = ev_repo.get_all(event_type="NEW_DEVICE", limit=100)
                self._new_devices_card.set_value(str(len(new_evs)))
        except Exception as e:
            logger.debug("Dashboard device stats error: %s", e)

        # 3. Connection Statistics
        try:
            conn_stats = self._monitoring_service.get_connection_stats()
            self._active_card.set_value(str(conn_stats.get('established', 0)))
            self._active_card.set_subtitle(
                f"IPv4: {conn_stats.get('ipv4', 0)}  │  IPv6: {conn_stats.get('ipv6', 0)}"
            )
            self._tcp_card.set_value(str(conn_stats.get('tcp', 0)))
            self._udp_card.set_value(str(conn_stats.get('udp', 0)))
        except Exception as e:
            logger.debug("Dashboard connection stats error: %s", e)

        # 4. Recent Logs / Events Feed
        try:
            logs = self._monitoring_service.get_recent_logs(limit=6)
            self._events_table.setRowCount(len(logs))
            for row_idx, item in enumerate(logs):
                # item can be a dict or log model
                ts = item.get('timestamp', '') if isinstance(item, dict) else getattr(item, 'timestamp', '')
                lvl = item.get('level', 'INFO') if isinstance(item, dict) else getattr(item, 'level', 'INFO')
                msg = item.get('message', '') if isinstance(item, dict) else getattr(item, 'message', '')

                # Timestamp
                t_item = QTableWidgetItem(str(ts)[-8:] if len(str(ts)) >= 8 else str(ts))
                t_item.setFont(QFont("Consolas", 10))
                self._events_table.setItem(row_idx, 0, t_item)

                # Level Badge
                badge = StatusBadge(str(lvl), str(lvl))
                self._events_table.setCellWidget(row_idx, 1, badge)

                # Message
                m_item = QTableWidgetItem(str(msg))
                self._events_table.setItem(row_idx, 2, m_item)
        except Exception as e:
            logger.debug("Dashboard events feed error: %s", e)

        # 5. Live Service Status & Active File Transfers
        try:
            if callable(self._transfer_count_provider):
                self._transfers_card.set_value(str(self._transfer_count_provider()))
            if callable(self._service_status_provider):
                statuses = self._service_status_provider() or {}
                for svc_name, badge in self._service_badges.items():
                    running = bool(statuses.get(svc_name, False))
                    st = "RUNNING" if running else "STOPPED"
                    badge.set_status(st, st)
        except Exception as e:
            logger.debug("Dashboard service status error: %s", e)

        # 6. Recently Discovered Devices table
        try:
            if hasattr(self, "_recent_devices_table"):
                devices = sorted(
                    self._device_service.get_all_devices(),
                    key=lambda d: str(getattr(d, "first_discovered", "") or getattr(d, "last_seen", "") or ""),
                    reverse=True,
                )[:5]
                self._recent_devices_table.setRowCount(len(devices))
                for r_idx, dev in enumerate(devices):
                    self._recent_devices_table.setItem(r_idx, 0, QTableWidgetItem(dev.ip_address))
                    self._recent_devices_table.setItem(r_idx, 1, QTableWidgetItem(dev.display_name or dev.hostname or "N/A"))
                    self._recent_devices_table.setItem(r_idx, 2, QTableWidgetItem(getattr(dev, "device_type", "") or "Unknown"))
                    self._recent_devices_table.setItem(r_idx, 3, QTableWidgetItem(getattr(dev, "last_discovery_method", "") or "-"))
                    st = str(getattr(dev, "status", "") or ("ONLINE" if dev.is_online else "OFFLINE")).upper()
                    self._recent_devices_table.setCellWidget(r_idx, 4, StatusBadge(st, st))
        except Exception as e:
            logger.debug("Dashboard recent devices error: %s", e)

    def cleanup(self) -> None:
        """Stop auto-refresh timer and detach singleton signals cleanly."""
        if hasattr(self, "_refresh_timer") and self._refresh_timer.isActive():
            self._refresh_timer.stop()
        from app.i18n import get_language_manager
        for mgr, sig_name, slot in (
            (self._theme_mgr, "theme_changed", self._apply_chart_theme),
            (get_language_manager(), "language_changed", self.retranslate),
        ):
            try:
                getattr(mgr, sig_name).disconnect(slot)
            except (RuntimeError, TypeError):
                pass
