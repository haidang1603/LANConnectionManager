"""Devices page with LAN scanner and enterprise device table."""
import logging
from typing import Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QProgressBar, QHeaderView, QComboBox, QAbstractItemView,
    QScrollArea, QApplication, QStackedWidget
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QBrush

from app.constants import DeviceType
from database.database import DatabaseManager
from database.repository import DeviceRepository, SettingsRepository
from services.device_discovery_service import DeviceDiscoveryService
from services.device_service import DeviceService
from network.scanner import LANScanner
from network.network_utils import get_active_interface, get_default_gateways, get_subnet_info, normalize_ip_address
from utils.validators import (
    validate_ip, validate_subnet, validate_ip_range, validate_ip_or_hostname
)
from utils.helpers import format_ping
from ui.components import (
    StatusBadge, SearchBar, DataTable, EmptyStateWidget, SectionHeader,
    COLOR_ONLINE, COLOR_OFFLINE, COLOR_WARNING, COLOR_CYAN
)
from ui.dialogs.device_details_dialog import DeviceDetailsDialog
from ui.themes import get_theme_manager

logger = logging.getLogger(__name__)


class DevicesPage(QWidget):
    """Enterprise device scanner and management page."""

    show_toast = Signal(str, str)
    device_blocked = Signal(str)

    def __init__(self, device_service: DeviceService, db: Optional[DatabaseManager] = None, parent=None):
        super().__init__(parent)
        self._device_service = device_service
        self._db = db or getattr(getattr(device_service, 'repo', None), 'db', None)
        self._settings_repo = SettingsRepository(self._db) if self._db else None
        self._device_repo = DeviceRepository(self._db) if self._db else None
        self._discovery_service = DeviceDiscoveryService(self._db) if self._db else None
        self._scanner = LANScanner()
        self._is_scanning = False
        self._seen_device_ids: set[int] = set()
        self._gateway_ips: set[str] = set()
        self._current_actor_name: str = ""
        self._current_actor_id: Optional[int] = None
        self._can_manage_devices: bool = False
        self._can_allocate_resources: bool = False

        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self) -> None:
        """Build the devices page layout."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(18)

        # ─── Top Header Section ────────────────
        self._page_header = SectionHeader(
            "Dual-Stack Device Discovery (ARP & NDP)",
            "Scan IPv4/IPv6 devices, inspect NDP Neighbor Cache, and verify ICMP/ICMPv6 latency"
        )
        layout.addWidget(self._page_header)

        # ─── Scan Controls Card ────────────────
        controls = QFrame()
        controls.setObjectName("card")
        controls.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(20, 18, 20, 18)
        controls_layout.setSpacing(14)

        # Control Row
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(12)

        self._mode_lbl = QLabel("Scan Target:")
        self._mode_lbl.setProperty("role", "muted")
        self._mode_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        ctrl_row.addWidget(self._mode_lbl)

        self._scan_mode = QComboBox()
        self._scan_mode.addItems([
            "Auto-detect Subnet (Dual-Stack)",
            "Custom Subnet (CIDR)",
            "IP Address Range",
            "IPv6 Neighbor Discovery (NDP)",
            "Single IP / Hostname",
        ])
        self._scan_mode.setMinimumWidth(210)
        self._scan_mode.currentIndexChanged.connect(self._on_mode_changed)
        ctrl_row.addWidget(self._scan_mode)

        self._scan_ip_ver = QComboBox()
        self._scan_ip_ver.addItems(["All (IPv4 + IPv6)", "IPv4 Only", "IPv6 Only"])
        self._scan_ip_ver.setMinimumWidth(130)
        ctrl_row.addWidget(self._scan_ip_ver)

        # Subnet input
        self._subnet_input = QLineEdit()
        self._subnet_input.setPlaceholderText("e.g. 192.168.1.0/24")
        self._subnet_input.setVisible(False)
        self._subnet_input.setMinimumWidth(180)
        ctrl_row.addWidget(self._subnet_input)

        # Range input
        self._start_ip = QLineEdit()
        self._start_ip.setPlaceholderText("Start IP (e.g. 192.168.1.1)")
        self._start_ip.setVisible(False)
        self._start_ip.setMinimumWidth(140)
        ctrl_row.addWidget(self._start_ip)

        self._end_ip = QLineEdit()
        self._end_ip.setPlaceholderText("End IP (e.g. 192.168.1.254)")
        self._end_ip.setVisible(False)
        self._end_ip.setMinimumWidth(140)
        ctrl_row.addWidget(self._end_ip)

        # Single IP / Hostname input
        self._target_input = QLineEdit()
        self._target_input.setPlaceholderText("IPv4, IPv6 (e.g. fe80::1%14), or hostname")
        self._target_input.setVisible(False)
        self._target_input.setMinimumWidth(220)
        ctrl_row.addWidget(self._target_input)

        ctrl_row.addStretch()

        # Action Buttons
        self._scan_btn = QPushButton("Start Scan")
        self._scan_btn.setProperty("variant", "primary")
        self._scan_btn.setCursor(Qt.PointingHandCursor)
        self._scan_btn.clicked.connect(self._start_scan)
        ctrl_row.addWidget(self._scan_btn)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setProperty("variant", "danger")
        self._stop_btn.setCursor(Qt.PointingHandCursor)
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._stop_scan)
        ctrl_row.addWidget(self._stop_btn)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setCursor(Qt.PointingHandCursor)
        self._refresh_btn.clicked.connect(self._load_devices)
        ctrl_row.addWidget(self._refresh_btn)

        controls_layout.addLayout(ctrl_row)

        # Progress bar & Status
        self._progress_box = QWidget()
        p_layout = QVBoxLayout(self._progress_box)
        p_layout.setContentsMargins(0, 4, 0, 0)
        p_layout.setSpacing(6)

        p_info_row = QHBoxLayout()
        self._status_label = QLabel("Ready to scan")
        self._status_label.setProperty("role", "muted")
        self._status_label.setStyleSheet("font-size: 12px; font-weight: 500;")
        p_info_row.addWidget(self._status_label)

        self._progress_pct_lbl = QLabel("")
        self._progress_pct_lbl.setProperty("role", "mono")
        self._progress_pct_lbl.setStyleSheet("font-size: 12px; font-weight: 700;")
        p_info_row.addWidget(self._progress_pct_lbl, alignment=Qt.AlignRight)
        p_layout.addLayout(p_info_row)

        self._progress = QProgressBar()
        self._progress.setFixedHeight(8)
        self._progress.setTextVisible(False)
        p_layout.addWidget(self._progress)
        self._progress_box.setVisible(False)
        controls_layout.addWidget(self._progress_box)

        layout.addWidget(controls)

        # ─── Search / Filter Bar ───────────────
        filter_row = QHBoxLayout()
        filter_row.setSpacing(12)

        self._search_input = SearchBar("Search device by IP, hostname, or MAC address...")
        self._search_input.text_changed.connect(self._filter_table)
        filter_row.addWidget(self._search_input, 1)

        self._filter_lbl = QLabel("Filter:")
        self._filter_lbl.setProperty("role", "muted")
        self._filter_lbl.setStyleSheet("font-size: 12px; font-weight: 600;")
        filter_row.addWidget(self._filter_lbl)

        self._status_filter = QComboBox()
        for label_key, data_val in (
            ("devices.status_all", "all"),
            ("devices.status_online", "online"),
            ("devices.status_stale", "stale"),
            ("devices.status_offline", "offline"),
        ):
            self._status_filter.addItem(label_key, data_val)
        self._status_filter.currentIndexChanged.connect(self._filter_table)
        filter_row.addWidget(self._status_filter)

        self._version_filter = QComboBox()
        self._version_filter.addItem("All Versions", "all")
        self._version_filter.addItem("IPv4", "IPv4")
        self._version_filter.addItem("IPv6", "IPv6")
        self._version_filter.currentIndexChanged.connect(self._filter_table)
        filter_row.addWidget(self._version_filter)

        self._type_filter = QComboBox()
        self._type_filter.addItem("All Types", "all")
        for dt in DeviceType:
            self._type_filter.addItem(dt.value, dt.value)
        self._type_filter.currentIndexChanged.connect(self._filter_table)
        filter_row.addWidget(self._type_filter)

        self._details_btn = QPushButton("Inspect Device")
        self._details_btn.setCursor(Qt.PointingHandCursor)
        self._details_btn.clicked.connect(self._open_selected_device_details)
        filter_row.addWidget(self._details_btn)

        self._alloc_btn = QPushButton("Allocate Resources")
        self._alloc_btn.setProperty("variant", "primary")
        self._alloc_btn.setCursor(Qt.PointingHandCursor)
        self._alloc_btn.setVisible(False)
        self._alloc_btn.setEnabled(False)
        self._alloc_btn.clicked.connect(lambda: self._open_selected_device_details(initial_tab=5))
        filter_row.addWidget(self._alloc_btn)

        self._block_btn = QPushButton("Block / Unblock")
        self._block_btn.setProperty("variant", "danger")
        self._block_btn.setCursor(Qt.PointingHandCursor)
        self._block_btn.setVisible(False)
        self._block_btn.setEnabled(False)
        self._block_btn.clicked.connect(self._toggle_block_selected_device)
        filter_row.addWidget(self._block_btn)

        layout.addLayout(filter_row)

        # ─── Stacked View (Table vs Empty State)
        self._view_stack = QStackedWidget()

        # Device Table
        self._table = DataTable([
            "Status", "IP Address", "IP Ver", "Hostname", "Device Type",
            "MAC Address", "Vendor", "Discovery", "Latency", "Last Discovered"
        ])
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(4, QHeaderView.Interactive)
        header.setSectionResizeMode(5, QHeaderView.Interactive)
        header.setSectionResizeMode(6, QHeaderView.Interactive)
        header.setSectionResizeMode(7, QHeaderView.Interactive)
        header.setSectionResizeMode(8, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(9, QHeaderView.Interactive)
        self._table.setColumnWidth(1, 175)
        self._table.setColumnWidth(4, 120)
        self._table.setColumnWidth(5, 145)
        self._table.setColumnWidth(6, 130)
        self._table.setColumnWidth(7, 125)
        self._table.setColumnWidth(9, 150)
        self._table.doubleClicked.connect(lambda _idx: self._open_selected_device_details())

        self._view_stack.addWidget(self._table)

        # Empty State
        from ui.themes import IconName
        self._empty_state = EmptyStateWidget(
            title="No LAN Devices Found",
            message="No scanned hardware records exist in the local database. Choose a scan mode and click 'Start Scan' to begin subnet discovery.",
            icon=IconName.DEVICES,
            action_text="Start Auto Scan",
            on_action=self._start_scan
        )
        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()
        self._view_stack.addWidget(self._empty_state)

        layout.addWidget(self._view_stack, 1)

        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def _connect_signals(self) -> None:
        """Connect scanner signals."""
        self._scanner.observation_found.connect(self._on_observation_found)
        self._scanner.scan_progress.connect(self._on_scan_progress)
        self._scanner.scan_complete.connect(self._on_scan_complete)
        self._scanner.scan_error.connect(self._on_scan_error)
        self._scanner.scan_status.connect(self._on_scan_status)

    def _on_mode_changed(self, index: int) -> None:
        """Handle scan mode selection change."""
        self._subnet_input.setVisible(index == 1)
        self._start_ip.setVisible(index == 2)
        self._end_ip.setVisible(index == 2)
        self._target_input.setVisible(index == 4)

    def _get_scan_ip_version_mode(self) -> str:
        """Map scan IP version combo box to 'all', 'ipv4', or 'ipv6'."""
        idx = self._scan_ip_ver.currentIndex()
        if idx == 1:
            return "ipv4"
        if idx == 2:
            return "ipv6"
        return "all"

    def _get_scan_config(self) -> tuple[float, int]:
        """Get scan timeout and thread count from settings or defaults."""
        timeout = 1.0
        thread_count = 50
        if self._settings_repo:
            try:
                timeout = float(self._settings_repo.get("scan_timeout", "1"))
                thread_count = int(self._settings_repo.get("scan_threads", "50"))
            except (ValueError, TypeError) as e:
                logger.warning("Error reading scan settings, using defaults: %s", e)
        return timeout, thread_count

    def _start_scan(self) -> None:
        """Start network scanning."""
        if self._is_scanning:
            return

        mode = self._scan_mode.currentIndex()
        timeout, thread_count = self._get_scan_config()
        ip_ver_mode = self._get_scan_ip_version_mode()

        if mode == 0:
            self._scanner.configure(
                ip_version_mode=ip_ver_mode, timeout=timeout, thread_count=thread_count
            )
        elif mode == 1:
            subnet = self._subnet_input.text().strip()
            if not validate_subnet(subnet):
                self.show_toast.emit("Invalid subnet format. Use CIDR (e.g., 192.168.1.0/24)", "error")
                return
            self._scanner.configure(
                subnet=subnet, ip_version_mode=ip_ver_mode,
                timeout=timeout, thread_count=thread_count
            )
        elif mode == 2:
            start = self._start_ip.text().strip()
            end = self._end_ip.text().strip()
            if not validate_ip_range(start, end):
                self.show_toast.emit("Invalid IP range (same IP version and start <= end required)", "error")
                return
            self._scanner.configure(
                start_ip=start, end_ip=end, ip_version_mode=ip_ver_mode,
                timeout=timeout, thread_count=thread_count
            )
        elif mode == 3:
            # IPv6 Neighbor Discovery (NDP)
            self._scanner.configure(
                ip_version_mode="ipv6", include_ndp=True,
                timeout=timeout, thread_count=thread_count
            )
        elif mode == 4:
            target = self._target_input.text().strip()
            if not validate_ip_or_hostname(target):
                self.show_toast.emit("Enter a valid IPv4, IPv6, or hostname", "error")
                return
            # Do not discard an explicit IP address just because the dropdown filter differs
            from network.network_utils import parse_ip_address
            parsed_target = parse_ip_address(target)
            effective_ver = "all" if parsed_target else ip_ver_mode
            self._scanner.configure(
                target=target, ip_version_mode=effective_ver,
                timeout=timeout, thread_count=thread_count
            )

        self._is_scanning = True
        self._seen_device_ids.clear()
        try:
            gws = get_default_gateways()
            if isinstance(gws, dict):
                self._gateway_ips = {normalize_ip_address(v) for v in gws.values() if v}
            else:
                self._gateway_ips = {
                    normalize_ip_address(gw.get("gateway", ""))
                    for gw in gws
                    if isinstance(gw, dict) and gw.get("gateway")
                }
        except Exception as e:
            logger.debug("Failed to read default gateways: %s", e)
            self._gateway_ips = set()
        self._scan_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)
        self._progress.setValue(0)
        self._progress_box.setVisible(True)
        self._table.setRowCount(0)
        self._view_stack.setCurrentWidget(self._table)

        self._scanner.start()
        logger.info("Scan started")

    def _stop_scan(self) -> None:
        """Stop the running scan."""
        if self._is_scanning:
            self._scanner.stop()
            self._status_label.setText(self._lang_mgr.tr_key("devices.stopping"))

    def _on_observation_found(self, observation) -> None:
        """Handle a DiscoveryObservation via DeviceDiscoveryService (connected/reachable devices only)."""
        obs_status = str(getattr(observation, "observation_status", "") or "").upper()
        if obs_status in ("UNREACHABLE", "OFFLINE"):
            return
        if self._discovery_service is not None:
            is_gw = normalize_ip_address(observation.ip_address) in self._gateway_ips
            device, _ = self._discovery_service.process_observation(observation, is_gateway=is_gw)
            if device.id is not None:
                self._seen_device_ids.add(device.id)
            self._add_device_to_table(device)

    def _on_device_found(self, device) -> None:
        """Handle a discovered device."""
        self._device_service.save_device(device)
        self._add_device_to_table(device)

    def _on_scan_progress(self, current: int, total: int) -> None:
        """Update progress bar."""
        self._progress.setVisible(True)
        self._progress.setMaximum(total)
        self._progress.setValue(current)
        pct = (current / total * 100) if total > 0 else 0
        self._progress_pct_lbl.setText(f"{pct:.1f}% ({current}/{total})")

    def _on_scan_complete(self, devices: list) -> None:
        """Handle scan completion."""
        self._is_scanning = False
        self._scan_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._progress.setVisible(False)
        self._progress_pct_lbl.setText("")
        self._progress_box.setVisible(True)
        if self._discovery_service is not None:
            self._discovery_service.finalize_scan(self._seen_device_ids)
        self._load_devices()
        self._status_label.setText(
            self._lang_mgr.tr_key("devices.scan_complete", count=len(devices))
        )

    def _on_scan_error(self, error: str) -> None:
        """Handle scan error."""
        self._is_scanning = False
        self._scan_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._progress.setVisible(False)
        self._progress_pct_lbl.setText("")
        self._progress_box.setVisible(True)
        if self._discovery_service is not None:
            self._discovery_service.change_service.record_discovery_failure(error)
        self._load_devices()
        self._status_label.setText(self._lang_mgr.tr_key("devices.scan_error", error=error))
        self.show_toast.emit(error, "error")

    def _on_scan_status(self, status: str) -> None:
        """Update status label."""
        self._status_label.setText(status)

    def _add_device_to_table(self, device) -> None:
        """Add a device row to the table with color coding and StatusBadge."""
        row = self._table.rowCount()
        self._table.insertRow(row)

        is_online = device.is_online

        # 0. Status Badge
        status_label = str(getattr(device, 'status', '') or ("ONLINE" if device.is_online else "OFFLINE")).upper()
        if self._db is not None:
            from services.block_service import BlockManagementService
            if not hasattr(self, "_block_service") or self._block_service is None:
                self._block_service = BlockManagementService(self._db)
            if self._block_service.is_device_blocked(device.ip_address):
                status_label = "BLOCKED"
        badge = StatusBadge(status_label)
        self._table.setCellWidget(row, 0, badge)

        t = get_theme_manager().tokens

        # 1. IP Address (monospace + info)
        ip_item = QTableWidgetItem(device.ip_address)
        ip_item.setData(Qt.UserRole, getattr(device, 'id', None))
        ip_item.setFont(QFont("Consolas", 11))
        ip_item.setForeground(QBrush(QColor(t.info)))
        self._table.setItem(row, 1, ip_item)

        # 2. IP Version
        ip_ver = getattr(device, 'ip_version', 6 if ':' in device.ip_address else 4)
        ver_item = QTableWidgetItem(f"IPv{ip_ver}")
        ver_item.setTextAlignment(Qt.AlignCenter)
        ver_item.setFont(QFont("Consolas", 10, QFont.Bold))
        ver_item.setForeground(QBrush(QColor(t.primary if ip_ver == 6 else t.info)))
        self._table.setItem(row, 2, ver_item)

        # 3. Hostname
        hostname_item = QTableWidgetItem(device.display_name or device.hostname or "N/A")
        hostname_item.setForeground(QBrush(QColor(t.text_primary)))
        self._table.setItem(row, 3, hostname_item)

        # 4. Device Type
        type_item = QTableWidgetItem(getattr(device, 'device_type', '') or DeviceType.UNKNOWN.value)
        type_item.setForeground(QBrush(QColor(t.text_secondary)))
        self._table.setItem(row, 4, type_item)

        # 5. MAC Address (monospace + muted)
        mac_item = QTableWidgetItem(device.mac_address or "N/A")
        mac_item.setFont(QFont("Consolas", 11))
        mac_item.setForeground(QBrush(QColor(t.text_secondary)))
        self._table.setItem(row, 5, mac_item)

        # 6. Vendor
        vendor_item = QTableWidgetItem(getattr(device, 'vendor', '') or "Unknown")
        vendor_item.setForeground(QBrush(QColor(t.text_secondary)))
        self._table.setItem(row, 6, vendor_item)

        # 7. Discovery Method
        method = getattr(device, 'last_discovery_method', '') or getattr(device, 'discovery_method', '') or "ICMP"
        method_item = QTableWidgetItem(method)
        method_item.setForeground(QBrush(QColor(t.text_secondary)))
        self._table.setItem(row, 7, method_item)

        # 8. Latency / Ping
        ping_text = format_ping(device.response_time)
        ping_item = QTableWidgetItem(ping_text)
        ping_item.setTextAlignment(Qt.AlignCenter)
        ping_item.setFont(QFont("Consolas", 10))
        try:
            rt = float(device.response_time) if device.response_time else None
            if rt is not None:
                if rt < 50:
                    ping_item.setForeground(QBrush(QColor(t.success)))
                elif rt < 150:
                    ping_item.setForeground(QBrush(QColor(t.warning)))
                else:
                    ping_item.setForeground(QBrush(QColor(t.danger)))
            else:
                ping_item.setForeground(QBrush(QColor(t.text_muted)))
        except (TypeError, ValueError):
            ping_item.setForeground(QBrush(QColor(t.text_muted)))
        self._table.setItem(row, 8, ping_item)

        # 9. Last Seen
        last_seen_item = QTableWidgetItem(device.last_seen or "—")
        last_seen_item.setForeground(QBrush(QColor(t.text_muted)))
        self._table.setItem(row, 9, last_seen_item)

    def _load_devices(self) -> None:
        """Load devices from database into table."""
        self._table.setRowCount(0)
        devices = self._device_service.get_all_devices()
        if not devices:
            self._view_stack.setCurrentWidget(self._empty_state)
            self._status_label.setText(self._lang_mgr.tr_key("devices.count_zero"))
            return

        self._view_stack.setCurrentWidget(self._table)
        for device in devices:
            self._add_device_to_table(device)
        self._status_label.setText(self._lang_mgr.tr_key("devices.count_fmt", count=len(devices)))

    def set_current_user(self, member) -> None:
        """Apply RBAC visibility and actor identity for device management & allocation controls."""
        if member is None:
            self._current_actor_name = ""
            self._current_actor_id = None
            self._can_manage_devices = False
            self._can_allocate_resources = False
        else:
            self._current_actor_name = str(getattr(member, "username", "") or "")
            self._current_actor_id = getattr(member, "id", None)
            is_admin = getattr(member, "role_id", 2) == 1
            if is_admin:
                self._can_manage_devices = True
                self._can_allocate_resources = True
            elif self._db is not None and self._current_actor_id is not None:
                from services.permission_service import PermissionService
                ps = PermissionService(self._db)
                self._can_manage_devices = ps.check_permission(
                    self._current_actor_id, "device.manage", audit_denied=False
                )[0]
                self._can_allocate_resources = (
                    ps.check_permission(
                        self._current_actor_id, "admin.resource.manage", audit_denied=False
                    )[0]
                    or ps.check_permission(
                        self._current_actor_id, "resource.configure", audit_denied=False
                    )[0]
                )
            else:
                self._can_manage_devices = False
                self._can_allocate_resources = False

        if hasattr(self, "_alloc_btn"):
            self._alloc_btn.setVisible(self._can_allocate_resources)
            self._alloc_btn.setEnabled(self._can_allocate_resources)
        if hasattr(self, "_block_btn"):
            self._block_btn.setVisible(self._can_manage_devices)
            self._block_btn.setEnabled(self._can_manage_devices)

    def _open_selected_device_details(self, initial_tab: int = 0) -> None:
        """Open DeviceDetailsDialog for the currently selected table row."""
        if not self._db or not self._device_repo:
            return
        if int(initial_tab) == 5 and not self._can_allocate_resources:
            self.show_toast.emit(
                self._lang_mgr.tr_key("devices.deny_allocate"),
                "error",
            )
            return
        row = self._table.currentRow()
        if row < 0:
            self.show_toast.emit(self._lang_mgr.tr_key("devices.select_row_warn"), "warning")
            return
        ip_item = self._table.item(row, 1)
        if not ip_item:
            return
        dev_id = ip_item.data(Qt.UserRole)
        device = self._device_repo.get_by_id(dev_id) if dev_id is not None else self._device_repo.get_by_ip(ip_item.text())
        if device is None:
            return
        dlg = DeviceDetailsDialog(
            device,
            self._db,
            can_edit=self._can_manage_devices,
            can_allocate=self._can_allocate_resources,
            initial_tab=int(initial_tab),
            actor_name=self._current_actor_name,
            actor_member_id=self._current_actor_id,
            parent=self,
        )
        dlg.exec()
        self._load_devices()

    def _toggle_block_selected_device(self) -> None:
        """Block or unblock the selected device IP at application service level."""
        if not self._db:
            return
        if not self._can_manage_devices:
            self.show_toast.emit(
                self._lang_mgr.tr_key("devices.deny_manage"),
                "error",
            )
            return
        row = self._table.currentRow()
        if row < 0:
            self.show_toast.emit(self._lang_mgr.tr_key("devices.select_row_warn"), "warning")
            return
        ip_item = self._table.item(row, 1)
        if not ip_item:
            return
        ip_addr = ip_item.text().strip()
        dev_id = ip_item.data(Qt.UserRole)
        mac_item = self._table.item(row, 5)
        mac_addr = mac_item.text().strip() if mac_item and mac_item.text() != "N/A" else ""

        from services.block_service import BlockManagementService
        from ui.components import ConfirmationDialog
        if not hasattr(self, "_block_service") or self._block_service is None:
            self._block_service = BlockManagementService(self._db)

        currently_blocked = self._block_service.is_device_blocked(ip_addr)
        tr_k = self._lang_mgr.tr_key
        if currently_blocked:
            dlg_title = tr_k("devices.unblock_title")
            dlg_msg = tr_k("devices.unblock_msg", ip=ip_addr)
            action_word = tr_k("devices.unblock_action")
        else:
            dlg_title = tr_k("devices.block_title")
            dlg_msg = tr_k("devices.block_msg", ip=ip_addr)
            action_word = tr_k("devices.block_action")
        dlg = ConfirmationDialog(
            dlg_title,
            dlg_msg,
            confirm_label=action_word,
            danger=not currently_blocked,
            parent=self,
        )
        if dlg.exec():
            if currently_blocked:
                ok, msg = self._block_service.unblock_device(self._current_actor_name, ip_addr)
            else:
                ok, msg = self._block_service.block_device(
                    self._current_actor_name, ip_addr, mac_address=mac_addr, device_id=dev_id
                )
            self.show_toast.emit(msg, "success" if ok else "error")
            if ok:
                if not currently_blocked:
                    self.device_blocked.emit(ip_addr)
                self._load_devices()

    def _filter_table(self, query: str = "") -> None:
        """Filter table rows based on search, status filter, IP version, and device type."""
        search = self._search_input.text().lower()
        status_code = self._status_filter.currentData() or "all"
        ver_code = self._version_filter.currentData() or "all"
        type_code = self._type_filter.currentData() or "all"

        for row in range(self._table.rowCount()):
            show = True

            # Status filter
            if status_code != "all":
                widget = self._table.cellWidget(row, 0)
                badge_text = widget._label.text() if widget and hasattr(widget, '_label') else ""
                if status_code == "online" and badge_text not in ("ONLINE", "REACHABLE", "OBSERVED"):
                    show = False
                elif status_code == "stale" and "STALE" not in badge_text:
                    show = False
                elif status_code == "offline" and badge_text not in ("OFFLINE", "UNREACHABLE"):
                    show = False

            # IP Version filter
            if show and ver_code != "all":
                ver_item = self._table.item(row, 2)
                ver_text = ver_item.text() if ver_item else ""
                if ver_text != ver_code:
                    show = False

            # Device Type filter
            if show and type_code != "all":
                type_item = self._table.item(row, 4)
                type_text = type_item.text() if type_item else ""
                if type_text != type_code:
                    show = False

            # Text search
            if show and search:
                match = False
                for col in range(self._table.columnCount()):
                    item = self._table.item(row, col)
                    if item and search in item.text().lower():
                        match = True
                        break
                show = match

            self._table.setRowHidden(row, not show)

    def retranslate(self, _lang: str = "") -> None:
        """Retranslate DevicesPage labels and controls for active language."""
        if not hasattr(self, "_lang_mgr"):
            return
        tr_k = self._lang_mgr.tr_key
        self._page_header.set_text(tr_k("devices.title"), tr_k("devices.subtitle"))
        self._mode_lbl.setText(tr_k("devices.scan_target"))
        for idx, key in enumerate((
            "devices.mode_auto",
            "devices.mode_cidr",
            "devices.mode_range",
            "devices.mode_ndp",
            "devices.mode_single",
        )):
            if idx < self._scan_mode.count():
                self._scan_mode.setItemText(idx, tr_k(key))
        for idx, key in enumerate((
            "devices.ver_all_dual",
            "devices.ver_ipv4_only",
            "devices.ver_ipv6_only",
        )):
            if idx < self._scan_ip_ver.count():
                self._scan_ip_ver.setItemText(idx, tr_k(key))
        self._subnet_input.setPlaceholderText(tr_k("devices.ph_subnet"))
        self._start_ip.setPlaceholderText(tr_k("devices.ph_start_ip"))
        self._end_ip.setPlaceholderText(tr_k("devices.ph_end_ip"))
        self._target_input.setPlaceholderText(tr_k("devices.ph_target"))
        self._search_input._input.setPlaceholderText(tr_k("devices.ph_search"))
        self._scan_btn.setText(tr_k("devices.start_scan"))
        self._stop_btn.setText(tr_k("devices.stop"))
        if hasattr(self, "_refresh_btn"):
            self._refresh_btn.setText(tr_k("devices.refresh"))
        if not self._is_scanning and self._table.rowCount() == 0:
            self._status_label.setText(tr_k("devices.ready"))
        if hasattr(self, "_filter_lbl"):
            self._filter_lbl.setText(tr_k("devices.filter_label"))
        for idx, key in enumerate((
            "devices.status_all",
            "devices.status_online",
            "devices.status_stale",
            "devices.status_offline",
        )):
            if idx < self._status_filter.count():
                self._status_filter.setItemText(idx, tr_k(key))
        if self._version_filter.count() > 0:
            self._version_filter.setItemText(0, tr_k("devices.ver_all"))
        if self._type_filter.count() > 0:
            self._type_filter.setItemText(0, tr_k("devices.type_all"))
        self._details_btn.setText(tr_k("devices.inspect"))
        if hasattr(self, "_alloc_btn"):
            self._alloc_btn.setText(tr_k("devices.allocate"))
        if hasattr(self, "_block_btn"):
            self._block_btn.setText(tr_k("devices.block"))
        self._table.setHorizontalHeaderLabels([
            tr_k("devices.col_status"),
            tr_k("devices.col_ip"),
            tr_k("devices.col_ver"),
            tr_k("devices.col_hostname"),
            tr_k("devices.col_type"),
            tr_k("devices.col_mac"),
            tr_k("devices.col_vendor"),
            tr_k("devices.col_discovery"),
            tr_k("devices.col_latency"),
            tr_k("devices.col_last_seen"),
        ])
        if hasattr(self, "_empty_state"):
            self._empty_state.set_content(
                tr_k("devices.empty_title"),
                tr_k("devices.empty_msg"),
                tr_k("devices.empty_action"),
            )

    def refresh(self) -> None:
        """Refresh the page data."""
        if not self._is_scanning:
            self._load_devices()

    def cleanup(self) -> None:
        """Stop scanner if running."""
        if self._is_scanning:
            self._scanner.stop()
            self._scanner.wait(3000)
