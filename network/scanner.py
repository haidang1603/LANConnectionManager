"""Dual-Stack LAN Scanner supporting IPv4 (ICMP/ARP/TCP) and IPv6 (NDP/ICMPv6/TCP)."""
import logging
import socket
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Optional, Dict, Any

from PySide6.QtCore import QThread, Signal

from network.ping import ping_detailed, tcp_probe, probe_tcp_ports
from network.network_utils import (
    resolve_hostname, resolve_dns_records, get_mac_address,
    get_ip_range, get_ip_range_from_bounds,
    get_active_interface, get_subnet_info,
    get_neighbor_cache, parse_ip_address, normalize_ip_address
)
from database.models import Device, DiscoveryObservation

logger = logging.getLogger(__name__)

_DEFAULT_PROBE_PORTS = [22, 53, 80, 443, 445, 3389]


class LANScanner(QThread):
    """Scans LAN for active IPv4 and IPv6 devices without blocking the GUI thread.

    Signals:
        device_found: Emitted when a device is discovered/verified.
        scan_progress: Emitted with (current, total) progress.
        scan_complete: Emitted with list of all discovered devices.
        scan_error: Emitted with error message string.
        scan_status: Emitted with status message string.
    """

    device_found = Signal(object)       # Device
    observation_found = Signal(object)  # DiscoveryObservation
    scan_progress = Signal(int, int)    # current, total
    scan_complete = Signal(list)        # List[Device]
    scan_error = Signal(str)            # error message
    scan_status = Signal(str)           # status message

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stop_flag = False
        self._ip_list: List[str] = []
        self._ndp_seed: Dict[str, Dict[str, Any]] = {}
        self._timeout: float = 1.0
        self._thread_count: int = 50
        self._ip_version_filter: str = "all"  # "all", "ipv4", "ipv6"
        self._include_ndp: bool = True
        self._tcp_fallback: bool = False
        self._probe_ports: List[int] = list(_DEFAULT_PROBE_PORTS)
        self._retries: int = 0
        self._observations: List[DiscoveryObservation] = []

    @property
    def last_observations(self) -> List[DiscoveryObservation]:
        return list(self._observations)

    def configure(
        self,
        ip_list: Optional[List[str]] = None,
        subnet: Optional[str] = None,
        start_ip: Optional[str] = None,
        end_ip: Optional[str] = None,
        target: Optional[str] = None,
        ip_version_mode: str = "all",
        include_ndp: bool = True,
        tcp_fallback: bool = False,
        probe_ports: Optional[List[int]] = None,
        retries: int = 0,
        timeout: float = 1.0,
        thread_count: int = 50,
    ) -> None:
        """Configure Dual-Stack scan parameters.

        Args:
            ip_list: Explicit list of IPs to scan.
            subnet: IPv4 (or small IPv6) subnet in CIDR notation.
            start_ip: Start of IP range.
            end_ip: End of IP range.
            target: Single IPv4, IPv6 (including %scope_id), or hostname.
            ip_version_mode: 'all', 'ipv4', or 'ipv6'.
            include_ndp: Whether to include OS ARP/NDP neighbor cache discovery.
            tcp_fallback: Whether to try TCP port probe when ICMP fails on explicit targets.
            timeout: Ping/probe timeout in seconds.
            thread_count: Number of concurrent worker threads.
        """
        self._timeout = timeout
        self._thread_count = max(1, min(thread_count, 100))
        self._ip_version_filter = (ip_version_mode or "all").lower()
        self._include_ndp = include_ndp
        self._tcp_fallback = tcp_fallback
        self._probe_ports = list(probe_ports) if probe_ports is not None else list(_DEFAULT_PROBE_PORTS)
        self._retries = max(0, int(retries))
        self._observations = []
        self._ndp_seed = {}
        self._ip_list = []

        candidates: List[str] = []

        if ip_list:
            candidates.extend(ip_list)
        elif target:
            clean = target.strip()
            if clean.startswith('[') and clean.endswith(']'):
                clean = clean[1:-1]
            parsed = parse_ip_address(clean)
            if parsed:
                candidates.append(parsed.normalized)
            else:
                # Resolve hostname via DNS A and AAAA
                records = resolve_dns_records(clean)
                candidates.extend(records.get('all', []))
            self._tcp_fallback = True
        elif subnet:
            candidates.extend(get_ip_range(subnet))
        elif start_ip and end_ip:
            candidates.extend(get_ip_range_from_bounds(start_ip, end_ip))
        else:
            # Auto-detect active IPv4 subnet (never brute-force IPv6 /64!)
            if self._ip_version_filter in ("all", "ipv4"):
                iface = get_active_interface()
                if iface and iface.get('ipv4') and iface.get('netmask'):
                    info = get_subnet_info(iface['ipv4'], iface['netmask'])
                    if info.get('cidr') and info['cidr'] != 'N/A':
                        candidates.extend(get_ip_range(info['cidr']))

            # Seed from OS Neighbor Cache (ARP for IPv4, NDP for IPv6)
            if self._include_ndp:
                ver_arg = None
                if self._ip_version_filter == "ipv4":
                    ver_arg = 4
                elif self._ip_version_filter == "ipv6":
                    ver_arg = 6
                for entry in get_neighbor_cache(ip_version=ver_arg):
                    ip_addr = entry['ip_address']
                    self._ndp_seed[ip_addr] = entry
                    if ip_addr not in candidates:
                        candidates.append(ip_addr)

                # In IPv6 NDP mode, also include local non-loopback IPv6 interface addresses if present
                if self._ip_version_filter == "ipv6":
                    iface = get_active_interface()
                    if iface:
                        for v6 in (iface.get("ipv6") or []):
                            if v6 and not str(v6).startswith("::1") and v6 not in candidates:
                                candidates.append(v6)

        # Apply IP version filter
        filtered: List[str] = []
        seen = set()
        for ip in candidates:
            norm = normalize_ip_address(ip)
            if norm in seen:
                continue
            parsed = parse_ip_address(norm)
            if not parsed:
                continue
            if self._ip_version_filter == "ipv4" and parsed.version != 4:
                continue
            if self._ip_version_filter == "ipv6" and parsed.version != 6:
                continue
            seen.add(norm)
            filtered.append(norm)

        self._ip_list = filtered

    def stop(self) -> None:
        """Request the scan to stop."""
        self._stop_flag = True
        logger.info("Scan stop requested")

    def run(self) -> None:
        """Execute the Dual-Stack LAN scan in a background thread."""
        self._stop_flag = False
        discovered: List[Device] = []

        if not self._ip_list:
            msg = (
                "No IPv6 neighbors found in OS NDP cache."
                if self._ip_version_filter == "ipv6" and self._include_ndp
                else "No valid IPv4/IPv6 targets to scan. Check network configuration or target input."
            )
            logger.warning("Scan aborted: %s", msg)
            self.scan_error.emit(msg)
            return

        total = len(self._ip_list)
        self.scan_status.emit(f"Scanning {total} Dual-Stack address(es)...")
        logger.info(
            "Starting Dual-Stack LAN scan: %d targets, mode=%s, timeout=%.1fs, threads=%d",
            total, self._ip_version_filter, self._timeout, self._thread_count
        )

        completed = 0
        executor = ThreadPoolExecutor(max_workers=self._thread_count)
        try:
            future_to_ip = {
                executor.submit(self._scan_host, ip): ip
                for ip in self._ip_list
            }

            for future in as_completed(future_to_ip):
                if self._stop_flag:
                    self.scan_status.emit("Scan cancelled")
                    logger.info("Scan cancelled by user")
                    break

                completed += 1
                self.scan_progress.emit(completed, total)

                try:
                    device, obs = future.result()
                    if device and device.is_online:
                        if obs:
                            self._observations.append(obs)
                            self.observation_found.emit(obs)
                        discovered.append(device)
                        self.device_found.emit(device)
                except Exception as e:
                    logger.debug("Scan error for a host: %s", e)

        except Exception as e:
            self.scan_error.emit(f"Scan failed: {str(e)}")
            logger.error("Scan failed: %s", e)
            return
        finally:
            executor.shutdown(wait=not self._stop_flag, cancel_futures=self._stop_flag)

        if not self._stop_flag:
            v4_cnt = sum(1 for d in discovered if d.ip_version == 4)
            v6_cnt = sum(1 for d in discovered if d.ip_version == 6)
            self.scan_status.emit(
                f"Scan complete. Found {len(discovered)} device(s) online (IPv4: {v4_cnt}, IPv6: {v6_cnt})."
            )
            logger.info("Scan complete: %d/%d devices online (v4=%d, v6=%d)",
                        len(discovered), total, v4_cnt, v6_cnt)

        self.scan_complete.emit(discovered)

    def _scan_host(self, ip: str) -> tuple[Optional[Device], Optional[DiscoveryObservation]]:
        """Scan a single IPv4 or IPv6 host using ICMP/ICMPv6, Neighbor Cache, and optional TCP probe."""
        if self._stop_flag:
            return None, None
        parsed = parse_ip_address(ip)
        ip_ver = parsed.version if parsed else (6 if ':' in ip else 4)
        scope_id = (parsed.scope_id or "") if parsed else ""
        seed = self._ndp_seed.get(ip)
        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        iface_name = seed.get('interface_name', '') if seed else ''

        device = Device(
            ip_address=ip,
            ip_version=ip_ver,
            scope_id=scope_id,
            interface_name=iface_name,
        )
        obs_status = "UNREACHABLE"
        methods: List[str] = []
        open_ports: List[int] = []
        latency_ms: Optional[float] = None

        if seed:
            methods.append(seed.get('discovery_method', 'Neighbor Cache'))

        # 1. Active ICMP / ICMPv6 Ping
        ping_res = ping_detailed(
            ip, timeout=self._timeout, count=1,
            ip_version="ipv6" if ip_ver == 6 else "ipv4",
            retries=self._retries
        )
        if ping_res.reachable:
            device.status = "ONLINE"
            obs_status = "REACHABLE"
            latency_ms = ping_res.avg_latency_ms
            device.response_time = latency_ms
            methods.append("ICMPv6" if ip_ver == 6 else "ICMP")

        # 2. TCP Port Probing (for reachable hosts or fallback when ICMP is blocked)
        if self._tcp_fallback or ping_res.reachable:
            ports_to_check = self._probe_ports if self._tcp_fallback else self._probe_ports[:4]
            probe_results = probe_tcp_ports(
                ip, ports=ports_to_check,
                timeout=min(self._timeout, 0.5),
                ip_version="ipv6" if ip_ver == 6 else "ipv4"
            )
            for port, st, p_lat in probe_results:
                if st == "OPEN":
                    open_ports.append(port)
                if st in ("OPEN", "CLOSED") and device.status != "ONLINE":
                    device.status = "ONLINE"
                    obs_status = "REACHABLE"
                    latency_ms = latency_ms or p_lat
                    device.response_time = latency_ms
            if open_ports or (self._tcp_fallback and device.status == "ONLINE" and "ICMP" not in "".join(methods)):
                methods.append("TCP Probe")

        # 3. Neighbor Cache entry (ARP / NDP) if not verified by active probe
        if device.status != "ONLINE" and seed:
            state = str(seed.get('state', '')).lower()
            if state in ("reachable", "stale", "delay", "probe", "permanent", "dynamic"):
                device.status = "OBSERVED"
                obs_status = "OBSERVED"

        device.discovery_method = " + ".join(dict.fromkeys(methods)) if methods else ""
        device.last_discovery_method = device.discovery_method

        if device.is_online:
            device.hostname = resolve_hostname(ip)
            device.mac_address = seed['mac_address'] if (seed and seed.get('mac_address')) else get_mac_address(ip)
            device.last_successful_response = now_ts
        else:
            device.status = "OFFLINE"

        obs = DiscoveryObservation(
            ip_address=ip,
            ip_version=ip_ver,
            scope_id=scope_id,
            mac_address=device.mac_address,
            hostname=device.hostname,
            interface_name=iface_name,
            discovery_method=device.discovery_method or "ICMP",
            observation_status=obs_status,
            latency_ms=latency_ms,
            open_ports=open_ports,
            timestamp=now_ts,
        )
        return device, obs
