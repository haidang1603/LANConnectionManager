"""Dual-Stack Network Utilities page: Ping, DNS A/AAAA, TCP Port Check, and Diagnostics."""
import logging
from typing import Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextEdit, QHeaderView, QComboBox,
    QSpinBox, QDoubleSpinBox, QAbstractItemView
)
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QBrush

from network.ping import ping_detailed, tcp_probe
from network.network_utils import (
    resolve_dns_records, get_network_interfaces,
    get_default_gateways, get_neighbor_cache
)
from ui.components import SectionHeader, StatusBadge

logger = logging.getLogger(__name__)


class _PingWorker(QThread):
    finished_result = Signal(object)

    def __init__(self, target: str, count: int, timeout: float, ip_version: str):
        super().__init__()
        self._target = target
        self._count = count
        self._timeout = timeout
        self._ip_version = ip_version

    def run(self):
        res = ping_detailed(
            self._target, timeout=self._timeout,
            count=self._count, ip_version=self._ip_version
        )
        self.finished_result.emit(res)


class _DNSWorker(QThread):
    finished_result = Signal(str, dict)

    def __init__(self, hostname: str):
        super().__init__()
        self._hostname = hostname

    def run(self):
        records = resolve_dns_records(self._hostname)
        self.finished_result.emit(self._hostname, records)


class _PortCheckWorker(QThread):
    finished_result = Signal(str, int, str, object, str, object, str)

    def __init__(self, host: str, port: int, ip_version: str):
        super().__init__()
        self._host = host
        self._port = port
        self._ip_version = ip_version

    def run(self):
        status, latency, resolved_ip, ver, err = tcp_probe(
            self._host, self._port, timeout=2.0, ip_version=self._ip_version
        )
        self.finished_result.emit(
            self._host, self._port, status, latency, resolved_ip, ver, err
        )


class _DiagnosticsWorker(QThread):
    finished_result = Signal(list)

    def run(self):
        checks = []

        # 1. IPv4 Loopback
        r4 = ping_detailed("127.0.0.1", timeout=1.0, count=1, ip_version="ipv4")
        checks.append((
            "IPv4 Loopback (127.0.0.1)",
            "PASS" if r4.reachable else "FAIL",
            f"{r4.avg_latency_ms} ms" if r4.reachable else r4.error_message
        ))

        # 2. IPv6 Loopback
        r6 = ping_detailed("::1", timeout=1.0, count=1, ip_version="ipv6")
        checks.append((
            "IPv6 Loopback (::1)",
            "PASS" if r6.reachable else "FAIL",
            f"{r6.avg_latency_ms} ms" if r6.reachable else r6.error_message
        ))

        # 3. Local Interfaces & Gateways
        ifaces = get_network_interfaces()
        has_v4 = any(bool(i.get('ipv4')) for i in ifaces)
        has_v6 = any(bool(i.get('ipv6_enabled')) for i in ifaces)
        checks.append((
            "Local IPv4 Interface",
            "PASS" if has_v4 else "WARN",
            "Active IPv4 adapter found" if has_v4 else "No non-loopback IPv4 adapter"
        ))
        checks.append((
            "Local IPv6 Interface",
            "PASS" if has_v6 else "WARN",
            "IPv6 enabled on active adapter" if has_v6 else "No IPv6 address configured"
        ))

        # 4. IPv4 Gateway
        gws = get_default_gateways()
        gw4 = gws.get('ipv4', 'N/A')
        if gw4 and gw4 != 'N/A':
            rgw = ping_detailed(gw4, timeout=1.0, count=1, ip_version="ipv4")
            checks.append((
                f"IPv4 Gateway ({gw4})",
                "PASS" if rgw.reachable else "WARN",
                f"{rgw.avg_latency_ms} ms" if rgw.reachable else "Gateway did not reply to ICMP"
            ))

        # 5. IPv6 Neighbor Discovery Cache (NDP)
        ndp = get_neighbor_cache(ip_version=6)
        checks.append((
            "IPv6 NDP Neighbor Cache",
            "PASS" if ndp else "INFO",
            f"{len(ndp)} IPv6 neighbor(s) cached" if ndp else "No IPv6 neighbors cached yet"
        ))

        # 6. DNS A / AAAA Resolution
        dns = resolve_dns_records("localhost")
        checks.append((
            "DNS Resolution (localhost)",
            "PASS" if dns.get('all') else "WARN",
            f"A={dns.get('A', [])}, AAAA={dns.get('AAAA', [])}"
        ))

        self.finished_result.emit(checks)


class UtilitiesPage(QWidget):
    """Dual-Stack Network Utilities page."""

    show_toast = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ping_worker: Optional[_PingWorker] = None
        self._dns_worker: Optional[_DNSWorker] = None
        self._port_worker: Optional[_PortCheckWorker] = None
        self._diag_worker: Optional[_DiagnosticsWorker] = None
        self._setup_ui()
        self.refresh()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 24)
        layout.setSpacing(14)

        self._page_header = SectionHeader(
            "Dual-Stack Network Utilities",
            "ICMP/ICMPv6 Ping, DNS A/AAAA Lookup, TCP Port Checker, and Interface Diagnostics"
        )
        layout.addWidget(self._page_header)

        tabs = QTabWidget()
        tabs.addTab(self._create_ping_tab(), "Ping (IPv4/IPv6)")
        tabs.addTab(self._create_dns_tab(), "DNS (A/AAAA)")
        tabs.addTab(self._create_port_tab(), "TCP Port Check")
        tabs.addTab(self._create_iface_tab(), "Interfaces & Diagnostics")
        layout.addWidget(tabs, 1)

        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

    def retranslate(self, _lang: str = "") -> None:
        if hasattr(self, "_lang_mgr") and hasattr(self, "_page_header"):
            self._page_header.set_text(self._lang_mgr.tr_key("utilities.title"))

    @staticmethod
    def _ip_ver_combo() -> QComboBox:
        c = QComboBox()
        c.addItems(["Auto (Dual-Stack)", "IPv4", "IPv6"])
        return c

    @staticmethod
    def _ip_ver_str(c: QComboBox) -> str:
        return ["auto", "ipv4", "ipv6"][c.currentIndex()]

    # ─── Tab 1: Ping ─────────────────────────────────────────────

    def _create_ping_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        row = QHBoxLayout()
        row.addWidget(QLabel("Target:"))
        self._ping_target = QLineEdit()
        self._ping_target.setPlaceholderText("IPv4, IPv6 (e.g. ::1 or fe80::1%14), or hostname")
        self._ping_target.returnPressed.connect(self._run_ping)
        row.addWidget(self._ping_target, 1)

        row.addWidget(QLabel("IP Ver:"))
        self._ping_ver = self._ip_ver_combo()
        row.addWidget(self._ping_ver)

        row.addWidget(QLabel("Count:"))
        self._ping_count = QSpinBox()
        self._ping_count.setRange(1, 10)
        self._ping_count.setValue(4)
        row.addWidget(self._ping_count)

        row.addWidget(QLabel("Timeout (s):"))
        self._ping_timeout = QDoubleSpinBox()
        self._ping_timeout.setRange(0.5, 5.0)
        self._ping_timeout.setSingleStep(0.5)
        self._ping_timeout.setValue(1.0)
        row.addWidget(self._ping_timeout)

        self._ping_btn = QPushButton("▶ Ping")
        self._ping_btn.clicked.connect(self._run_ping)
        row.addWidget(self._ping_btn)
        layout.addLayout(row)

        self._ping_summary = QLabel("Enter an IPv4, IPv6, or hostname target and click Ping.")
        self._ping_summary.setStyleSheet("color: #94a3b8; font-weight: 600;")
        layout.addWidget(self._ping_summary)

        self._ping_output = QTextEdit()
        self._ping_output.setReadOnly(True)
        self._ping_output.setFont(QFont("Consolas", 10))
        layout.addWidget(self._ping_output, 1)
        return w

    def _run_ping(self) -> None:
        target = self._ping_target.text().strip()
        if not target:
            self.show_toast.emit("Enter a target IP or hostname", "warning")
            return
        self._ping_btn.setEnabled(False)
        self._ping_summary.setText(f"Pinging {target}...")
        self._ping_worker = _PingWorker(
            target, self._ping_count.value(),
            self._ping_timeout.value(), self._ip_ver_str(self._ping_ver)
        )
        self._ping_worker.finished_result.connect(self._on_ping_done)
        self._ping_worker.start()

    def _on_ping_done(self, res) -> None:
        self._ping_btn.setEnabled(True)
        ver_str = f"IPv{res.ip_version}" if res.ip_version else "Unknown"
        if res.reachable:
            self._ping_summary.setText(
                f"Reachable [{ver_str}] {res.resolved_ip} │ "
                f"Avg: {res.avg_latency_ms} ms (Min: {res.min_latency_ms} / Max: {res.max_latency_ms}) │ "
                f"Loss: {res.packet_loss_pct}%"
            )
            self._ping_summary.setStyleSheet("color: #10b981; font-weight: 700;")
        else:
            err_label = "Tool/DNS Error" if res.error_type in ("dns_error", "tool_error") else "No Response"
            self._ping_summary.setText(
                f"{err_label} [{ver_str}] {res.resolved_ip or res.target} │ "
                f"Loss: {res.packet_loss_pct}% │ {res.error_message}"
            )
            self._ping_summary.setStyleSheet("color: #ef4444; font-weight: 700;")
        self._ping_output.setPlainText(res.raw_output or res.error_message)

    # ─── Tab 2: DNS Lookup ───────────────────────────────────────

    def _create_dns_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        row = QHBoxLayout()
        row.addWidget(QLabel("Hostname:"))
        self._dns_host = QLineEdit()
        self._dns_host.setPlaceholderText("e.g. localhost or example.com")
        self._dns_host.returnPressed.connect(self._run_dns)
        row.addWidget(self._dns_host, 1)

        self._dns_btn = QPushButton("Lookup A / AAAA")
        self._dns_btn.clicked.connect(self._run_dns)
        row.addWidget(self._dns_btn)
        layout.addLayout(row)

        self._dns_status = QLabel("Ready")
        self._dns_status.setStyleSheet("color: #94a3b8; font-weight: 600;")
        layout.addWidget(self._dns_status)

        self._dns_table = QTableWidget(0, 2)
        self._dns_table.setHorizontalHeaderLabels(["Record Type", "Resolved IP Address"])
        self._dns_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._dns_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self._dns_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self._dns_table, 1)
        return w

    def _run_dns(self) -> None:
        host = self._dns_host.text().strip()
        if not host:
            self.show_toast.emit("Enter a hostname", "warning")
            return
        self._dns_btn.setEnabled(False)
        self._dns_status.setText(f"Resolving A and AAAA records for {host}...")
        self._dns_worker = _DNSWorker(host)
        self._dns_worker.finished_result.connect(self._on_dns_done)
        self._dns_worker.start()

    def _on_dns_done(self, host: str, records: dict) -> None:
        self._dns_btn.setEnabled(True)
        a_recs = records.get('A', [])
        aaaa_recs = records.get('AAAA', [])
        rows = [("A (IPv4)", ip) for ip in a_recs] + [("AAAA (IPv6)", ip) for ip in aaaa_recs]
        self._dns_table.setRowCount(len(rows))
        for i, (rtype, ip) in enumerate(rows):
            t_item = QTableWidgetItem(rtype)
            t_item.setFont(QFont("Consolas", 10, QFont.Bold))
            ip_item = QTableWidgetItem(ip)
            ip_item.setFont(QFont("Consolas", 10))
            self._dns_table.setItem(i, 0, t_item)
            self._dns_table.setItem(i, 1, ip_item)

        if rows:
            self._dns_status.setText(f"Resolved {len(a_recs)} A and {len(aaaa_recs)} AAAA record(s) for {host}")
            self._dns_status.setStyleSheet("color: #10b981; font-weight: 700;")
        else:
            self._dns_status.setText(f"No A or AAAA records found for {host}")
            self._dns_status.setStyleSheet("color: #ef4444; font-weight: 700;")

    # ─── Tab 3: TCP Port Check ───────────────────────────────────

    def _create_port_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        row = QHBoxLayout()
        row.addWidget(QLabel("Host / IP:"))
        self._port_host = QLineEdit()
        self._port_host.setPlaceholderText("IPv4, IPv6, or hostname")
        row.addWidget(self._port_host, 1)

        row.addWidget(QLabel("Port:"))
        self._port_num = QSpinBox()
        self._port_num.setRange(1, 65535)
        self._port_num.setValue(80)
        row.addWidget(self._port_num)

        row.addWidget(QLabel("IP Ver:"))
        self._port_ver = self._ip_ver_combo()
        row.addWidget(self._port_ver)

        self._port_btn = QPushButton("▶ Check Port")
        self._port_btn.clicked.connect(self._run_port_check)
        row.addWidget(self._port_btn)
        layout.addLayout(row)

        self._port_table = QTableWidget(0, 6)
        self._port_table.setHorizontalHeaderLabels([
            "Target", "Resolved IP", "IP Ver", "Port", "Status", "Details"
        ])
        self._port_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hdr = self._port_table.horizontalHeader()
        for i in range(6):
            hdr.setSectionResizeMode(i, QHeaderView.Stretch if i in (1, 5) else QHeaderView.ResizeToContents)
        layout.addWidget(self._port_table, 1)
        return w

    def _run_port_check(self) -> None:
        host = self._port_host.text().strip()
        if not host:
            self.show_toast.emit("Enter a host or IP address", "warning")
            return
        self._port_btn.setEnabled(False)
        self._port_worker = _PortCheckWorker(
            host, self._port_num.value(), self._ip_ver_str(self._port_ver)
        )
        self._port_worker.finished_result.connect(self._on_port_done)
        self._port_worker.start()

    def _on_port_done(self, host: str, port: int, status: str, latency, resolved_ip: str, ver, err: str) -> None:
        self._port_btn.setEnabled(True)
        row = self._port_table.rowCount()
        self._port_table.insertRow(row)
        self._port_table.setItem(row, 0, QTableWidgetItem(host))
        self._port_table.setItem(row, 1, QTableWidgetItem(resolved_ip or "—"))
        self._port_table.setItem(row, 2, QTableWidgetItem(f"IPv{ver}" if ver else "—"))
        self._port_table.setItem(row, 3, QTableWidgetItem(str(port)))

        st_item = QTableWidgetItem(status)
        st_item.setFont(QFont("Consolas", 10, QFont.Bold))
        color = "#10b981" if status == "OPEN" else "#f59e0b" if status == "CLOSED" else "#ef4444"
        st_item.setForeground(QBrush(QColor(color)))
        self._port_table.setItem(row, 4, st_item)

        detail = f"{latency} ms" if latency is not None else (err or "No response")
        self._port_table.setItem(row, 5, QTableWidgetItem(detail))

    # ─── Tab 4: Interfaces & Diagnostics ─────────────────────────

    def _create_iface_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        self._gw_label = QLabel("Gateways: ...")
        self._gw_label.setStyleSheet("color: #38bdf8; font-family: 'Consolas', monospace; font-weight: 600;")
        top_row.addWidget(self._gw_label, 1)

        refresh_btn = QPushButton("↻ Refresh Interfaces")
        refresh_btn.clicked.connect(self.refresh)
        top_row.addWidget(refresh_btn)

        self._diag_btn = QPushButton("Run Dual-Stack Diagnostics")
        self._diag_btn.clicked.connect(self._run_diagnostics)
        top_row.addWidget(self._diag_btn)
        layout.addLayout(top_row)

        self._iface_table = QTableWidget(0, 7)
        self._iface_table.setHorizontalHeaderLabels([
            "Interface", "Status", "IPv4", "IPv6 Primary", "IPv6 Link-Local", "IPv6 Enabled", "MAC"
        ])
        self._iface_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hdr = self._iface_table.horizontalHeader()
        for i in range(7):
            hdr.setSectionResizeMode(i, QHeaderView.Stretch if i in (0, 3, 4) else QHeaderView.ResizeToContents)
        layout.addWidget(self._iface_table, 1)

        self._diag_table = QTableWidget(0, 3)
        self._diag_table.setHorizontalHeaderLabels(["Diagnostic Check", "Result", "Details"])
        self._diag_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._diag_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self._diag_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self._diag_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        layout.addWidget(self._diag_table, 1)
        return w

    def _run_diagnostics(self) -> None:
        self._diag_btn.setEnabled(False)
        self._diag_worker = _DiagnosticsWorker()
        self._diag_worker.finished_result.connect(self._on_diag_done)
        self._diag_worker.start()

    def _on_diag_done(self, checks: list) -> None:
        self._diag_btn.setEnabled(True)
        self._diag_table.setRowCount(len(checks))
        for i, (name, res, detail) in enumerate(checks):
            self._diag_table.setItem(i, 0, QTableWidgetItem(name))
            r_item = QTableWidgetItem(res)
            r_item.setFont(QFont("Consolas", 10, QFont.Bold))
            color = "#10b981" if res == "PASS" else "#f59e0b" if res in ("WARN", "INFO") else "#ef4444"
            r_item.setForeground(QBrush(QColor(color)))
            self._diag_table.setItem(i, 1, r_item)
            self._diag_table.setItem(i, 2, QTableWidgetItem(detail))

    def refresh(self) -> None:
        """Refresh local interface and gateway information."""
        try:
            gws = get_default_gateways()
            self._gw_label.setText(
                f"IPv4 Gateway: {gws.get('ipv4', 'N/A')}   │   IPv6 Gateway: {gws.get('ipv6', 'N/A')}"
            )
            ifaces = get_network_interfaces()
            self._iface_table.setRowCount(len(ifaces))
            for i, iface in enumerate(ifaces):
                self._iface_table.setItem(i, 0, QTableWidgetItem(iface.get('name', '')))
                self._iface_table.setItem(i, 1, QTableWidgetItem("UP" if iface.get('is_up') else "DOWN"))
                self._iface_table.setItem(i, 2, QTableWidgetItem(iface.get('ipv4') or "—"))
                self._iface_table.setItem(i, 3, QTableWidgetItem(iface.get('ipv6_primary') or "—"))
                self._iface_table.setItem(i, 4, QTableWidgetItem(iface.get('ipv6_link_local') or "—"))
                self._iface_table.setItem(i, 5, QTableWidgetItem("Yes" if iface.get('ipv6_enabled') else "No"))
                self._iface_table.setItem(i, 6, QTableWidgetItem(iface.get('mac') or "—"))
        except Exception as e:
            logger.debug("Error refreshing interfaces on utilities page: %s", e)
