"""Network monitor page with real-time traffic charts and telemetry."""
import logging
from collections import deque

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QPushButton, QComboBox, QGridLayout, QScrollArea,
    QHeaderView, QTableWidgetItem,
)
from PySide6.QtCore import Qt, QTimer, QRectF, Signal
from PySide6.QtGui import QPainter, QPen, QColor, QLinearGradient, QPainterPath, QFont, QBrush

from network.traffic_monitor import TrafficMonitor
from utils.helpers import format_bytes, format_speed
from ui.components import (
    ModernTable, StatCard, SectionHeader,
    COLOR_ONLINE, COLOR_CYAN, COLOR_WARNING, COLOR_PURPLE, COLOR_ACCENT
)
from ui.themes import get_theme_manager

logger = logging.getLogger(__name__)


class TrafficChart(QWidget):
    """Custom widget that draws a real-time line chart using QPainter."""

    def __init__(self, title: str = "Chart", color: str = "", parent=None):
        super().__init__(parent)
        self.setMinimumHeight(220)
        self._title = title
        self._theme_mgr = get_theme_manager()
        self._color = QColor(color or self._theme_mgr.tokens.info)
        self._data: deque = deque(maxlen=60)
        self._max_value = 1.0
        self._theme_mgr.theme_changed.connect(lambda _t: self.update())

    def add_point(self, value: float) -> None:
        """Add a data point and refresh."""
        self._data.append(value)
        if self._data:
            self._max_value = max(max(self._data), 1.0)
        self.update()

    def clear(self) -> None:
        """Clear all data."""
        self._data.clear()
        self.update()

    def set_title(self, title: str) -> None:
        self._title = title
        self.update()

    def paintEvent(self, event) -> None:
        """Draw the chart with professional grid and smooth line."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        padding = 16
        chart_x = padding + 68  # space for y-axis labels
        chart_y = padding + 30
        chart_w = w - chart_x - padding
        chart_h = h - padding * 2 - 32

        t = self._theme_mgr.tokens

        # Card Background
        painter.setPen(QPen(QColor(t.border), 1))
        painter.setBrush(QColor(t.surface))
        painter.drawRoundedRect(0, 0, w, h, 10, 10)

        # Plot background area
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(t.background))
        painter.drawRect(int(chart_x), int(chart_y), int(chart_w), int(chart_h))

        # Chart Title
        painter.setPen(QColor(t.text_secondary))
        painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
        painter.drawText(int(chart_x), int(chart_y) - 10, self._title.upper())

        # Peak metric badge
        if self._data:
            peak = format_speed(self._max_value)
            painter.setPen(self._color)
            painter.setFont(QFont("Consolas", 10, QFont.Bold))
            painter.drawText(
                QRectF(chart_x, chart_y - 28, chart_w, 20),
                Qt.AlignRight | Qt.AlignVCenter, f"PEAK: {peak}"
            )

        if len(self._data) < 2:
            painter.setPen(QColor(t.text_muted))
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(
                QRectF(chart_x, chart_y, chart_w, chart_h),
                Qt.AlignCenter, "Sampling network packets..."
            )
            painter.end()
            return

        # Grid lines (horizontal)
        grid_pen = QPen(QColor(t.chart_grid), 1, Qt.DashLine)
        painter.setPen(grid_pen)
        for i in range(5):
            y = chart_y + (chart_h * i / 4)
            painter.drawLine(int(chart_x), int(y), int(chart_x + chart_w), int(y))

        # Vertical grid lines
        grid_pen_v = QPen(QColor(t.border_subtle), 1, Qt.DotLine)
        painter.setPen(grid_pen_v)
        for i in range(1, 6):
            x = chart_x + (chart_w * i / 6)
            painter.drawLine(int(x), int(chart_y), int(x), int(chart_y + chart_h))

        # Calculate data points
        data_list = list(self._data)
        points = []
        step_x = chart_w / max(len(data_list) - 1, 1)

        for i, val in enumerate(data_list):
            x = chart_x + i * step_x
            y = chart_y + chart_h - (val / self._max_value * chart_h)
            points.append((x, y))

        # Area gradient fill
        if points:
            path = QPainterPath()
            path.moveTo(points[0][0], chart_y + chart_h)
            for x, y in points:
                path.lineTo(x, y)
            path.lineTo(points[-1][0], chart_y + chart_h)
            path.closeSubpath()

            gradient = QLinearGradient(0, chart_y, 0, chart_y + chart_h)
            fill_color = QColor(self._color)
            fill_color.setAlpha(50)
            gradient.setColorAt(0, fill_color)
            fill_color.setAlpha(2)
            gradient.setColorAt(1, fill_color)
            painter.setBrush(gradient)
            painter.setPen(Qt.NoPen)
            painter.drawPath(path)

        # Draw main curve
        line_pen = QPen(self._color, 2)
        painter.setPen(line_pen)
        for i in range(len(points) - 1):
            painter.drawLine(
                int(points[i][0]), int(points[i][1]),
                int(points[i + 1][0]), int(points[i + 1][1])
            )

        # Pulse indicator at current position
        if points:
            lx, ly = points[-1]
            outer = QColor(self._color)
            outer.setAlpha(60)
            painter.setBrush(QBrush(outer))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(int(lx) - 7, int(ly) - 7, 14, 14)

            painter.setBrush(QBrush(self._color))
            painter.drawEllipse(int(lx) - 3, int(ly) - 3, 6, 6)

        # Y-axis labels
        painter.setPen(QColor(t.text_muted))
        painter.setFont(QFont("Consolas", 8))
        for i in range(5):
            y = chart_y + (chart_h * i / 4)
            val = self._max_value * (1 - i / 4)
            painter.drawText(
                int(chart_x) - 66, int(y) - 8, 60, 16,
                Qt.AlignRight | Qt.AlignVCenter,
                format_speed(val)
            )

        painter.end()


class MonitorPage(QWidget):
    """Network traffic monitoring page with real-time charts."""

    show_toast = Signal(str, str)

    def __init__(self, traffic_monitor: TrafficMonitor, db=None, parent=None):
        super().__init__(parent)
        self._monitor = traffic_monitor
        self._db = db
        self._sample_tick = 0
        self._setup_ui()
        self._connect_signals()
        self._load_history_table()

    def _setup_ui(self) -> None:
        """Build monitor page layout."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(20)

        # Header
        self._header = SectionHeader(
            "Bandwidth & Throughput Telemetry",
            "Continuous real-time capture of interface ingress/egress velocities and packet counters"
        )
        layout.addWidget(self._header)

        # Controls Bar
        controls_frame = QFrame()
        controls_frame.setObjectName("toolbarCard")
        controls_frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        c_layout = QHBoxLayout(controls_frame)
        c_layout.setContentsMargins(16, 12, 16, 12)
        c_layout.setSpacing(12)

        self._target_lbl = QLabel("Monitoring Target:")
        self._target_lbl.setProperty("role", "muted")
        self._target_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        c_layout.addWidget(self._target_lbl)

        self._iface_combo = QComboBox()
        self._iface_combo.addItem("All Interfaces", "all")
        for iface in TrafficMonitor.get_available_interfaces():
            self._iface_combo.addItem(iface, iface)
        self._iface_combo.currentIndexChanged.connect(self._on_interface_changed)
        c_layout.addWidget(self._iface_combo)

        c_layout.addStretch()

        self._pause_btn = QPushButton("Pause Stream")
        self._pause_btn.setCursor(Qt.PointingHandCursor)
        self._pause_btn.clicked.connect(self._toggle_pause)
        c_layout.addWidget(self._pause_btn)

        self._clear_btn = QPushButton("Reset History")
        self._clear_btn.setCursor(Qt.PointingHandCursor)
        self._clear_btn.clicked.connect(self._clear_data)
        c_layout.addWidget(self._clear_btn)

        layout.addWidget(controls_frame)

        # Visual Charts
        charts_layout = QGridLayout()
        charts_layout.setSpacing(16)

        self._download_chart = TrafficChart("Ingress Throughput (Download)", COLOR_CYAN)
        charts_layout.addWidget(self._download_chart, 0, 0)

        self._upload_chart = TrafficChart("Egress Throughput (Upload)", COLOR_ONLINE)
        charts_layout.addWidget(self._upload_chart, 0, 1)

        layout.addLayout(charts_layout)

        # Statistics Cards Grid
        self._stats_header = SectionHeader(
            "Interface Metrics & Cumulative Counters",
            "Totals measured since monitor daemon started"
        )
        layout.addWidget(self._stats_header)

        stats_grid = QGridLayout()
        stats_grid.setSpacing(16)

        self._card_down_speed = StatCard("Download Speed", "0 B/s", "Current RX velocity", COLOR_CYAN)
        self._card_up_speed = StatCard("Upload Speed", "0 B/s", "Current TX velocity", COLOR_ONLINE)
        self._card_total_recv = StatCard("Total Received", "0 B", "All captured RX bytes", COLOR_CYAN)
        self._card_total_sent = StatCard("Total Sent", "0 B", "All captured TX bytes", COLOR_ONLINE)
        self._card_pkts_recv = StatCard("Packets Received", "0", "Total RX packets", COLOR_WARNING)
        self._card_pkts_sent = StatCard("Packets Sent", "0", "Total TX packets", COLOR_PURPLE)

        stats_grid.addWidget(self._card_down_speed, 0, 0)
        stats_grid.addWidget(self._card_up_speed, 0, 1)
        stats_grid.addWidget(self._card_total_recv, 0, 2)
        stats_grid.addWidget(self._card_total_sent, 1, 0)
        stats_grid.addWidget(self._card_pkts_recv, 1, 1)
        stats_grid.addWidget(self._card_pkts_sent, 1, 2)

        # For backwards compatibility with any existing reference to _stats_labels
        self._stats_labels = {
            "Download Speed": self._card_down_speed._value_lbl,
            "Upload Speed": self._card_up_speed._value_lbl,
            "Total Received": self._card_total_recv._value_lbl,
            "Total Sent": self._card_total_sent._value_lbl,
            "Packets Received": self._card_pkts_recv._value_lbl,
            "Packets Sent": self._card_pkts_sent._value_lbl,
        }

        layout.addLayout(stats_grid)

        self._history_header = SectionHeader(
            "Persisted Traffic History",
            "Periodic throughput snapshots recorded to SQLite"
        )
        layout.addWidget(self._history_header)

        self._history_table = ModernTable(["Recorded At", "Interface", "Download", "Upload", "Total RX", "Total TX"])
        self._history_table.setSortingEnabled(False)
        self._history_table.setFixedHeight(170)
        self._history_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self._history_table)

        layout.addStretch()

        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def _connect_signals(self) -> None:
        """Connect traffic monitor and language signals."""
        self._monitor.stats_updated.connect(self._update_stats)
        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

    def retranslate(self, _lang: str = "") -> None:
        """Retranslate MonitorPage headings, cards, charts, and controls."""
        if not hasattr(self, "_lang_mgr"):
            return
        tr_k = self._lang_mgr.tr_key
        self._header.set_text(tr_k("monitor.title"), tr_k("monitor.subtitle"))
        self._target_lbl.setText(tr_k("monitor.target_label"))
        if self._iface_combo.count() > 0:
            self._iface_combo.setItemText(0, tr_k("monitor.all_interfaces"))
        self._pause_btn.setText(
            tr_k("monitor.resume" if self._monitor.is_paused else "monitor.pause")
        )
        self._clear_btn.setText(tr_k("monitor.reset_history"))
        self._download_chart.set_title(tr_k("monitor.chart_download"))
        self._upload_chart.set_title(tr_k("monitor.chart_upload"))
        self._stats_header.set_text(tr_k("monitor.metrics_title"), tr_k("monitor.metrics_sub"))
        self._card_down_speed.set_title(tr_k("monitor.download_speed"))
        self._card_down_speed.set_subtitle(tr_k("monitor.download_speed_sub"))
        self._card_up_speed.set_title(tr_k("monitor.upload_speed"))
        self._card_up_speed.set_subtitle(tr_k("monitor.upload_speed_sub"))
        self._card_total_recv.set_title(tr_k("monitor.total_recv"))
        self._card_total_recv.set_subtitle(tr_k("monitor.total_recv_sub"))
        self._card_total_sent.set_title(tr_k("monitor.total_sent"))
        self._card_total_sent.set_subtitle(tr_k("monitor.total_sent_sub"))
        self._card_pkts_recv.set_title(tr_k("monitor.pkts_recv"))
        self._card_pkts_recv.set_subtitle(tr_k("monitor.pkts_recv_sub"))
        self._card_pkts_sent.set_title(tr_k("monitor.pkts_sent"))
        self._card_pkts_sent.set_subtitle(tr_k("monitor.pkts_sent_sub"))
        self._history_header.set_text(tr_k("monitor.history_title"), tr_k("monitor.history_sub"))
        self._history_table.setHorizontalHeaderLabels([
            tr_k("monitor.col_recorded"),
            tr_k("monitor.col_iface"),
            tr_k("monitor.col_down"),
            tr_k("monitor.col_up"),
            tr_k("monitor.col_rx"),
            tr_k("monitor.col_tx"),
        ])

    def _load_history_table(self) -> None:
        if not self._db or not hasattr(self, "_history_table"):
            return
        try:
            from database.repository import TrafficHistoryRepository
            iface_data = self._iface_combo.currentData()
            iface_arg = None if iface_data in (None, "all") else str(iface_data)
            rows = TrafficHistoryRepository(self._db).get_recent(limit=25, interface_name=iface_arg)
            self._history_table.setRowCount(len(rows))
            for idx, r in enumerate(rows):
                self._history_table.setItem(idx, 0, QTableWidgetItem(str(r.get("recorded_at", ""))))
                self._history_table.setItem(idx, 1, QTableWidgetItem(str(r.get("interface_name", "All"))))
                self._history_table.setItem(idx, 2, QTableWidgetItem(format_speed(r.get("download_bps", 0.0))))
                self._history_table.setItem(idx, 3, QTableWidgetItem(format_speed(r.get("upload_bps", 0.0))))
                self._history_table.setItem(idx, 4, QTableWidgetItem(format_bytes(r.get("bytes_recv", 0))))
                self._history_table.setItem(idx, 5, QTableWidgetItem(format_bytes(r.get("bytes_sent", 0))))
        except Exception as exc:
            logger.debug("Failed to load traffic history table: %s", exc)

    def _update_stats(self, stats) -> None:
        """Update charts and labels with new traffic data, persisting periodic snapshots."""
        self._download_chart.add_point(stats.download_speed)
        self._upload_chart.add_point(stats.upload_speed)

        self._card_down_speed.set_value(format_speed(stats.download_speed))
        self._card_up_speed.set_value(format_speed(stats.upload_speed))
        self._card_total_recv.set_value(format_bytes(stats.bytes_recv))
        self._card_total_sent.set_value(format_bytes(stats.bytes_sent))
        self._card_pkts_recv.set_value(f"{stats.packets_recv:,}")
        self._card_pkts_sent.set_value(f"{stats.packets_sent:,}")

        self._sample_tick += 1
        if self._db is not None and self._sample_tick % 10 == 0:
            try:
                from database.repository import TrafficHistoryRepository
                iface_data = self._iface_combo.currentData()
                iface_name = "All" if iface_data in (None, "all") else str(iface_data)
                TrafficHistoryRepository(self._db).add(
                    interface_name=iface_name,
                    download_bps=stats.download_speed,
                    upload_bps=stats.upload_speed,
                    bytes_recv=stats.bytes_recv,
                    bytes_sent=stats.bytes_sent,
                )
                self._load_history_table()
            except Exception as exc:
                logger.debug("Failed to persist traffic history snapshot: %s", exc)

    def _on_interface_changed(self, index: int) -> None:
        """Handle interface selection change."""
        if index == 0:
            self._monitor.set_interface(None)
        else:
            self._monitor.set_interface(self._iface_combo.currentText())
        self._load_history_table()

    def _toggle_pause(self) -> None:
        """Toggle pause/resume."""
        if self._monitor.is_paused:
            self._monitor.resume()
            self._pause_btn.setText(self._lang_mgr.tr_key("monitor.pause"))
        else:
            self._monitor.pause()
            self._pause_btn.setText(self._lang_mgr.tr_key("monitor.resume"))

    def _clear_data(self) -> None:
        """Clear chart data and persisted traffic history."""
        self._download_chart.clear()
        self._upload_chart.clear()
        self._monitor.clear_history()
        if self._db is not None:
            try:
                from database.repository import TrafficHistoryRepository
                TrafficHistoryRepository(self._db).clear()
            except Exception as exc:
                logger.debug("Failed to clear traffic history: %s", exc)
        if hasattr(self, "_history_table"):
            self._history_table.setRowCount(0)

    def refresh(self) -> None:
        """Refresh interface list."""
        current = self._iface_combo.currentData()
        self._iface_combo.clear()
        self._iface_combo.addItem(self._lang_mgr.tr_key("monitor.all_interfaces"), "all")
        for iface in TrafficMonitor.get_available_interfaces():
            self._iface_combo.addItem(iface, iface)
        idx = self._iface_combo.findData(current)
        if idx >= 0:
            self._iface_combo.setCurrentIndex(idx)

    def cleanup(self) -> None:
        """Clean up when closing."""
        pass
