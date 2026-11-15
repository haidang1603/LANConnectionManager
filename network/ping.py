"""Ping and TCP probe utilities supporting Dual-Stack (IPv4 & IPv6)."""
import subprocess
import platform
import re
import socket
import time
import logging
from dataclasses import dataclass
from typing import Optional, Tuple, List

from network.network_utils import (
    get_ip_version, resolve_socket_addresses, parse_ip_address
)

logger = logging.getLogger(__name__)


@dataclass
class PingResult:
    """Detailed ping result distinguishing reachability from tool/DNS errors."""
    target: str
    resolved_ip: str = ""
    ip_version: Optional[int] = None
    reachable: bool = False
    avg_latency_ms: Optional[float] = None
    min_latency_ms: Optional[float] = None
    max_latency_ms: Optional[float] = None
    packets_sent: int = 0
    packets_received: int = 0
    packet_loss_pct: float = 100.0
    error_type: str = ""  # "", "timeout", "unreachable", "dns_error", "tool_error"
    error_message: str = ""
    raw_output: str = ""


def _build_ping_cmd(target: str, count: int, timeout: float,
                    ip_ver: Optional[int], system: str) -> List[str]:
    """Build OS-appropriate ping command for IPv4 or IPv6."""
    if system == "windows":
        cmd = ["ping"]
        if ip_ver == 4:
            cmd.append("-4")
        elif ip_ver == 6:
            cmd.append("-6")
        cmd.extend(["-n", str(count), "-w", str(max(100, int(timeout * 1000))), target])
        return cmd

    cmd = ["ping"]
    if ip_ver == 4:
        cmd.append("-4")
    elif ip_ver == 6:
        cmd.append("-6")
    cmd.extend(["-c", str(count), "-W", str(max(1, int(timeout))), target])
    return cmd


def ping_detailed(
    target: str,
    timeout: float = 1.0,
    count: int = 1,
    ip_version: str = "auto",
    retries: int = 0,
) -> PingResult:
    """Ping an IPv4, IPv6, or hostname target and return structured telemetry."""
    clean_target = (target or "").strip()
    if clean_target.startswith('[') and clean_target.endswith(']'):
        clean_target = clean_target[1:-1]

    if not clean_target:
        return PingResult(
            target=target, error_type="tool_error",
            error_message="Empty target address", packets_sent=count
        )

    parsed = parse_ip_address(clean_target)
    resolved_ip = parsed.normalized if parsed else ""
    detected_ver = parsed.version if parsed else None

    if not parsed:
        # Resolve hostname according to ip_version preference
        try:
            infos = resolve_socket_addresses(clean_target, 0, ip_version=ip_version)
            if infos:
                fam, _, _, _, sockaddr = infos[0]
                detected_ver = 6 if fam == socket.AF_INET6 else 4
                resolved_ip = sockaddr[0]
                if fam == socket.AF_INET6 and len(sockaddr) >= 4 and sockaddr[3]:
                    resolved_ip = f"{resolved_ip}%{sockaddr[3]}"
        except socket.gaierror as e:
            return PingResult(
                target=clean_target, packets_sent=count,
                error_type="dns_error", error_message=f"DNS resolution failed: {e}"
            )
    else:
        req = (ip_version or "auto").strip().lower()
        if req in ("4", "ipv4", "v4") and detected_ver != 4:
            return PingResult(
                target=clean_target, resolved_ip=resolved_ip, ip_version=detected_ver,
                packets_sent=count, error_type="tool_error",
                error_message="Target is IPv6, but IPv4 was requested"
            )
        if req in ("6", "ipv6", "v6") and detected_ver != 6:
            return PingResult(
                target=clean_target, resolved_ip=resolved_ip, ip_version=detected_ver,
                packets_sent=count, error_type="tool_error",
                error_message="Target is IPv4, but IPv6 was requested"
            )

    ping_target = resolved_ip or clean_target
    system = platform.system().lower()
    cmd = _build_ping_cmd(ping_target, count, timeout, detected_ver, system)

    attempts = max(1, 1 + int(retries))
    last_res: Optional[PingResult] = None
    for _ in range(attempts):
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=(timeout * count) + 3.0,
                creationflags=subprocess.CREATE_NO_WINDOW if system == "windows" else 0
            )
            output = (result.stdout or "") + "\n" + (result.stderr or "")
            times = _parse_all_ping_times(output, system)
            loss = _parse_packet_loss(output, count, len(times))

            if result.returncode == 0 and (times or loss < 100.0):
                avg_ms = sum(times) / len(times) if times else 0.5
                return PingResult(
                    target=clean_target,
                    resolved_ip=resolved_ip or clean_target,
                    ip_version=detected_ver or get_ip_version(clean_target),
                    reachable=True,
                    avg_latency_ms=round(avg_ms, 2),
                    min_latency_ms=round(min(times), 2) if times else avg_ms,
                    max_latency_ms=round(max(times), 2) if times else avg_ms,
                    packets_sent=count,
                    packets_received=len(times) if times else count,
                    packet_loss_pct=loss,
                    error_type="",
                    error_message="",
                    raw_output=output.strip(),
                )

            err_type = "timeout" if "timed out" in output.lower() or loss >= 100.0 else "unreachable"
            last_res = PingResult(
                target=clean_target,
                resolved_ip=resolved_ip or clean_target,
                ip_version=detected_ver,
                reachable=False,
                packets_sent=count,
                packets_received=len(times),
                packet_loss_pct=loss,
                error_type=err_type,
                error_message="Host did not respond to ICMP echo",
                raw_output=output.strip(),
            )
        except subprocess.TimeoutExpired:
            logger.debug("Ping timeout for %s", clean_target)
            last_res = PingResult(
                target=clean_target, resolved_ip=resolved_ip, ip_version=detected_ver,
                packets_sent=count, error_type="timeout",
                error_message="Ping command timed out",
            )
        except FileNotFoundError:
            logger.error("Ping command not found")
            return PingResult(
                target=clean_target, resolved_ip=resolved_ip, ip_version=detected_ver,
                packets_sent=count, error_type="tool_error",
                error_message="System ping utility not found",
            )
        except Exception as e:
            logger.debug("Ping error for %s: %s", clean_target, e)
            return PingResult(
                target=clean_target, resolved_ip=resolved_ip, ip_version=detected_ver,
                packets_sent=count, error_type="tool_error",
                error_message=str(e),
            )

    return last_res or PingResult(
        target=clean_target, resolved_ip=resolved_ip, ip_version=detected_ver,
        packets_sent=count, error_type="unreachable",
        error_message="Host did not respond to ICMP echo",
    )


def ping_host(ip: str, timeout: float = 1.0, count: int = 1) -> Optional[float]:
    """Ping a host (IPv4, IPv6, or hostname) and return response time in milliseconds.

    Args:
        ip: Target IP address or hostname.
        timeout: Timeout in seconds.
        count: Number of ping packets.

    Returns:
        Average response time in ms, or None if host is unreachable.
    """
    res = ping_detailed(ip, timeout=timeout, count=count)
    return res.avg_latency_ms if res.reachable else None


def _parse_all_ping_times(output: str, system: str) -> List[float]:
    """Extract all per-packet RTT measurements (in ms) from ping output."""
    times: List[float] = []
    if system == "windows":
        for m in re.finditer(r'time([=<])(\d+\.?\d*)ms', output, re.IGNORECASE):
            op, val = m.groups()
            if op == '<' and float(val) <= 1.0:
                times.append(0.5)
            else:
                times.append(float(val))
    else:
        for m in re.finditer(r'time=(\d+\.?\d*)\s*ms', output):
            times.append(float(m.group(1)))
    return times


def _parse_ping_time(output: str, system: str) -> Optional[float]:
    """Parse first ping response time from output (kept for compatibility)."""
    times = _parse_all_ping_times(output, system)
    return times[0] if times else None


def _parse_packet_loss(output: str, sent: int, received: int) -> float:
    """Parse packet loss percentage from ping output or compute from counts."""
    m = re.search(r'(\d+(?:\.\d+)?)%\s*(?:loss|packet loss)', output, re.IGNORECASE)
    if m:
        return float(m.group(1))
    if sent > 0:
        return round(max(0.0, (sent - received) / sent * 100.0), 1)
    return 100.0


def is_host_reachable(ip: str, timeout: float = 1.0) -> bool:
    """Check if a host is reachable via ping."""
    return ping_host(ip, timeout) is not None


def tcp_probe(
    host: str,
    port: int,
    timeout: float = 1.5,
    ip_version: str = "auto",
) -> Tuple[str, Optional[float], str, Optional[int], str]:
    """Probe a TCP port on an IPv4, IPv6, or hostname target.

    Returns:
        (status, latency_ms, resolved_ip, ip_version, error_message)
        where status is 'OPEN', 'CLOSED', or 'FILTERED'.
    """
    try:
        candidates = resolve_socket_addresses(
            host, port, socktype=socket.SOCK_STREAM, ip_version=ip_version
        )
    except socket.gaierror as e:
        return ("FILTERED", None, "", None, f"DNS resolution failed: {e}")

    last_status = "FILTERED"
    last_err = ""
    last_ip = ""
    last_ver: Optional[int] = None

    for fam, stype, proto, _, sockaddr in candidates:
        ip_str = sockaddr[0]
        ver = 6 if fam == socket.AF_INET6 else 4
        if fam == socket.AF_INET6 and len(sockaddr) >= 4 and sockaddr[3]:
            if '%' not in ip_str:
                ip_str = f"{ip_str}%{sockaddr[3]}"
        last_ip = ip_str
        last_ver = ver

        sock: Optional[socket.socket] = None
        start = time.perf_counter()
        try:
            sock = socket.socket(fam, stype, proto)
            sock.settimeout(timeout)
            sock.connect(sockaddr)
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            return ("OPEN", elapsed_ms, ip_str, ver, "")
        except ConnectionRefusedError as e:
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
            last_status = "CLOSED"
            last_err = str(e)
            return ("CLOSED", elapsed_ms, ip_str, ver, last_err)
        except (socket.timeout, TimeoutError):
            last_status = "FILTERED"
            last_err = "Connection timed out (filtered or host unreachable)"
        except OSError as e:
            last_status = "FILTERED"
            last_err = str(e)
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    return (last_status, None, last_ip, last_ver, last_err)


def probe_tcp_ports(
    host: str,
    ports: Optional[List[int]] = None,
    timeout: float = 0.6,
    ip_version: str = "auto",
) -> List[Tuple[int, str, Optional[float]]]:
    """Probe a list of TCP ports on a target host and return (port, status, latency_ms)."""
    target_ports = ports if ports is not None else [22, 53, 80, 443, 445, 3389]
    results: List[Tuple[int, str, Optional[float]]] = []
    for port in target_ports:
        status, latency_ms, _, _, _ = tcp_probe(
            host, int(port), timeout=timeout, ip_version=ip_version
        )
        results.append((int(port), status, latency_ms))
    return results
