"""Network utility functions for Dual-Stack (IPv4 & IPv6) address handling, DNS, interfaces, and sockets."""
import socket
import platform
import ipaddress
import logging
import subprocess
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple, Dict, Any

import psutil

logger = logging.getLogger(__name__)


@dataclass
class ParsedIPAddress:
    """Structured representation of a parsed IPv4 or IPv6 address."""
    address: str
    normalized: str
    version: int
    scope_id: Optional[str] = None
    address_type: str = "public"
    is_private: bool = False
    is_loopback: bool = False
    is_link_local: bool = False
    is_global: bool = False


def _split_scope(ip: str) -> Tuple[str, Optional[str]]:
    """Split an IP string into (base_ip, scope_id) without losing zone info."""
    raw = ip.strip()
    if raw.startswith('[') and raw.endswith(']'):
        raw = raw[1:-1]
    if '%' in raw:
        addr_part, scope_part = raw.split('%', 1)
        return addr_part.strip(), (scope_part.strip() or None)
    return raw, None


def parse_ip_address(ip: str) -> Optional[ParsedIPAddress]:
    """Parse and classify an IPv4 or IPv6 address string.

    Preserves IPv6 link-local scope_id when present.
    Returns None if the input is not a valid IP address.
    """
    if not ip or not isinstance(ip, str):
        return None
    raw = ip.strip()
    addr_part, scope_part = _split_scope(raw)
    if '%' in raw and not scope_part:
        return None
    try:
        ip_obj = ipaddress.ip_address(addr_part)
    except (ipaddress.AddressValueError, ValueError):
        return None

    normalized = str(ip_obj)
    if ip_obj.version == 6 and scope_part:
        normalized = f"{normalized}%{scope_part}"

    if ip_obj.is_loopback:
        addr_type = "loopback"
    elif ip_obj.is_link_local:
        addr_type = "link_local"
    elif ip_obj.is_multicast:
        addr_type = "multicast"
    elif ip_obj.is_unspecified:
        addr_type = "unspecified"
    elif ip_obj.is_private:
        addr_type = "private"
    else:
        addr_type = "public"

    return ParsedIPAddress(
        address=raw,
        normalized=normalized,
        version=ip_obj.version,
        scope_id=scope_part if ip_obj.version == 6 else None,
        address_type=addr_type,
        is_private=bool(ip_obj.is_private),
        is_loopback=bool(ip_obj.is_loopback),
        is_link_local=bool(ip_obj.is_link_local),
        is_global=bool(ip_obj.is_global),
    )


def get_ip_version(ip: str) -> Optional[int]:
    """Return 4 for IPv4, 6 for IPv6, or None if invalid."""
    parsed = parse_ip_address(ip)
    return parsed.version if parsed else None


def normalize_ip_address(ip: str) -> str:
    """Normalize an IPv4 or IPv6 address (compresses IPv6, preserves %scope_id).

    Returns original stripped string if not a valid IP.
    """
    parsed = parse_ip_address(ip)
    return parsed.normalized if parsed else (ip.strip() if isinstance(ip, str) else "")


def is_ipv4(ip: str) -> bool:
    """Return True if ip is a valid IPv4 address."""
    return get_ip_version(ip) == 4


def is_ipv6(ip: str) -> bool:
    """Return True if ip is a valid IPv6 address."""
    return get_ip_version(ip) == 6


def is_link_local(ip: str) -> bool:
    """Return True if ip is a link-local IPv4 (169.254.0.0/16) or IPv6 (fe80::/10) address."""
    parsed = parse_ip_address(ip)
    return parsed.is_link_local if parsed else False


def format_ip_port(ip: str, port: int) -> str:
    """Format an IP and port for display (brackets IPv6 addresses)."""
    if is_ipv6(ip):
        clean = ip.strip()
        if not (clean.startswith('[') and clean.endswith(']')):
            return f"[{clean}]:{port}"
    return f"{ip}:{port}"


def resolve_scope_id(scope: Optional[str]) -> int:
    """Convert an IPv6 zone/scope string (numeric index or interface name) to an int."""
    if not scope:
        return 0
    try:
        return int(scope)
    except ValueError:
        pass
    if hasattr(socket, 'if_nametoindex'):
        try:
            return socket.if_nametoindex(scope)
        except OSError:
            return 0
    return 0


def build_sockaddr(ip: str, port: int) -> Tuple:
    """Build a socket address tuple for IPv4 or IPv6 (including scope_id)."""
    parsed = parse_ip_address(ip)
    if parsed and parsed.version == 6:
        base_ip, scope_part = _split_scope(parsed.normalized)
        scope_int = resolve_scope_id(scope_part)
        return (base_ip, port, 0, scope_int)
    return (ip, port)


def resolve_dns_records(hostname: str, port: int = 0) -> Dict[str, List[str]]:
    """Resolve DNS A (IPv4) and AAAA (IPv6) records for a hostname.

    Returns:
        Dict with keys 'A', 'AAAA', and 'all'.
    """
    records: Dict[str, List[str]] = {'A': [], 'AAAA': [], 'all': []}
    if not hostname or not isinstance(hostname, str):
        return records
    target = hostname.strip()
    if target.startswith('[') and target.endswith(']'):
        target = target[1:-1]
    try:
        infos = socket.getaddrinfo(target, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
        seen = set()
        for family, _, _, _, sockaddr in infos:
            ip_str = sockaddr[0]
            if family == socket.AF_INET6 and len(sockaddr) >= 4 and sockaddr[3]:
                # Keep numeric scope id if non-zero and not already present
                if '%' not in ip_str and is_link_local(ip_str):
                    ip_str = f"{ip_str}%{sockaddr[3]}"
            if ip_str in seen:
                continue
            seen.add(ip_str)
            if family == socket.AF_INET:
                records['A'].append(ip_str)
            elif family == socket.AF_INET6:
                records['AAAA'].append(ip_str)
            records['all'].append(ip_str)
    except (socket.gaierror, OSError) as e:
        logger.debug("DNS resolution failed for %s: %s", hostname, e)
    return records


def _family_for_version(ip_version: str) -> int:
    """Map 'auto'/'ipv4'/'ipv6' selector to socket.AF_*."""
    ver = (ip_version or "auto").strip().lower()
    if ver in ("4", "ipv4", "v4"):
        return socket.AF_INET
    if ver in ("6", "ipv6", "v6"):
        return socket.AF_INET6
    return socket.AF_UNSPEC


def resolve_socket_addresses(
    host: str,
    port: int,
    socktype: int = socket.SOCK_STREAM,
    ip_version: str = "auto",
) -> List[Tuple[int, int, int, str, Tuple]]:
    """Resolve target host/IP and port into socket address candidates via getaddrinfo.

    Supports IPv4 literals, IPv6 literals (with optional %scope_id and brackets),
    and hostnames returning A and/or AAAA records.
    """
    target = (host or "").strip()
    if target.startswith('[') and target.endswith(']'):
        target = target[1:-1]

    family = _family_for_version(ip_version)
    parsed = parse_ip_address(target)
    if parsed:
        if family == socket.AF_INET and parsed.version != 4:
            raise socket.gaierror(f"Address {target} is IPv6, but IPv4 was requested")
        if family == socket.AF_INET6 and parsed.version != 6:
            raise socket.gaierror(f"Address {target} is IPv4, but IPv6 was requested")
        fam = socket.AF_INET6 if parsed.version == 6 else socket.AF_INET
        sockaddr = build_sockaddr(parsed.normalized, port)
        proto = socket.IPPROTO_TCP if socktype == socket.SOCK_STREAM else socket.IPPROTO_UDP
        return [(fam, socktype, proto, "", sockaddr)]

    infos = socket.getaddrinfo(target, port, family, socktype)
    return infos


def connect_dual_stack(
    host: str,
    port: int,
    socktype: int = socket.SOCK_STREAM,
    timeout: float = 5.0,
    ip_version: str = "auto",
) -> socket.socket:
    """Create and connect a TCP (or connected UDP) socket using Dual-Stack resolution.

    Tries each resolved address (IPv4 / IPv6) in order until one succeeds.
    Raises the last OSError / socket.gaierror if all attempts fail.
    """
    candidates = resolve_socket_addresses(host, port, socktype=socktype, ip_version=ip_version)
    last_err: Optional[Exception] = None
    for fam, stype, proto, _, sockaddr in candidates:
        sock: Optional[socket.socket] = None
        try:
            sock = socket.socket(fam, stype, proto)
            sock.settimeout(timeout)
            sock.connect(sockaddr)
            return sock
        except OSError as e:
            last_err = e
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    if last_err is not None:
        raise last_err
    raise OSError(f"Could not resolve {host}:{port}")


def create_server_socket(
    host: str = "",
    port: int = 0,
    socktype: int = socket.SOCK_STREAM,
    ip_version: str = "auto",
    backlog: int = 20,
    reuse_addr: bool = True,
) -> socket.socket:
    """Create and bind a server socket for IPv4, IPv6, or Dual-Stack ('auto').

    When ip_version='auto' and host is empty/'0.0.0.0'/'::', attempts an IPv6
    dual-stack socket (IPV6_V6ONLY=0) if supported by the OS, and gracefully
    falls back to IPv4 if IPv6 is unavailable.
    """
    ver = (ip_version or "auto").strip().lower()
    raw_host = (host or "").strip()
    if raw_host.startswith('[') and raw_host.endswith(']'):
        raw_host = raw_host[1:-1]

    # Explicit IP literal determines family unless contradicted
    parsed = parse_ip_address(raw_host) if raw_host else None
    if parsed:
        if parsed.version == 6:
            ver = "ipv6"
        elif parsed.version == 4 and raw_host != "0.0.0.0":
            ver = "ipv4"
        elif raw_host == "0.0.0.0" and ver == "auto":
            ver = "ipv4"

    def _bind_sock(family: int, bind_addr: Tuple, dual_stack: bool = False) -> socket.socket:
        sock = socket.socket(family, socktype)
        try:
            if reuse_addr:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6 and hasattr(socket, "IPV6_V6ONLY"):
                try:
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0 if dual_stack else 1)
                except OSError:
                    pass
            sock.bind(bind_addr)
            if socktype == socket.SOCK_STREAM:
                sock.listen(backlog)
            return sock
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

    if ver in ("4", "ipv4", "v4"):
        bind_ip = raw_host or "0.0.0.0"
        return _bind_sock(socket.AF_INET, (bind_ip, port), dual_stack=False)

    if ver in ("6", "ipv6", "v6"):
        bind_ip = raw_host or "::"
        return _bind_sock(socket.AF_INET6, build_sockaddr(bind_ip, port), dual_stack=False)

    # Dual-stack auto mode
    if socket.has_ipv6:
        try:
            bind_ip = raw_host if (raw_host and raw_host != "0.0.0.0") else "::"
            return _bind_sock(socket.AF_INET6, build_sockaddr(bind_ip, port), dual_stack=True)
        except OSError as e:
            logger.debug("Dual-stack IPv6 bind failed (%s), falling back to IPv4", e)

    bind_ip = raw_host if (raw_host and raw_host != "::") else "0.0.0.0"
    return _bind_sock(socket.AF_INET, (bind_ip, port), dual_stack=False)


def get_local_ip() -> str:
    """Get the primary local IPv4 address.

    Returns:
        Local IPv4 address string.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except socket.gaierror:
            return "127.0.0.1"


def get_local_ipv6(include_link_local: bool = False) -> str:
    """Get the primary local IPv6 address if available, else empty string."""
    if not socket.has_ipv6:
        return ""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.connect(("2001:4860:4860::8888", 80))
            addr = s.getsockname()[0]
            if addr and addr != "::1":
                return addr
    except OSError:
        pass

    # Fallback: inspect interfaces via psutil
    try:
        for _, addr_list in psutil.net_if_addrs().items():
            for addr in addr_list:
                if addr.family == socket.AF_INET6:
                    ip_clean = addr.address.split('%')[0]
                    if ip_clean == "::1":
                        continue
                    if not include_link_local and is_link_local(ip_clean):
                        continue
                    return addr.address
    except Exception:
        pass
    return ""


def get_local_ips() -> Dict[str, str]:
    """Return primary local IPv4, global/ULA IPv6, and link-local IPv6 addresses."""
    ipv4 = get_local_ip()
    ipv6 = get_local_ipv6(include_link_local=False)
    ipv6_ll = ""
    try:
        for iface in get_network_interfaces():
            if iface.get('ipv4') == ipv4 or iface.get('is_up'):
                if iface.get('ipv6_link_local') and not ipv6_ll:
                    ipv6_ll = iface['ipv6_link_local']
                if iface.get('ipv6_primary') and not ipv6:
                    ipv6 = iface['ipv6_primary']
    except Exception:
        pass
    return {
        'ipv4': ipv4,
        'ipv6': ipv6,
        'ipv6_link_local': ipv6_ll,
    }


def get_network_interfaces() -> List[Dict[str, Any]]:
    """Get all active/configured network interface information (IPv4 + IPv6).

    Returns:
        List of dicts with interface details including ipv4, ipv6, ipv6_primary,
        ipv6_link_local, ipv6_enabled, netmask, mac, is_up, speed.
    """
    interfaces: List[Dict[str, Any]] = []
    try:
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()

        for name, addr_list in addrs.items():
            iface_info: Dict[str, Any] = {
                'name': name,
                'ipv4': '',
                'netmask': '',
                'ipv6': [],
                'ipv6_primary': '',
                'ipv6_link_local': '',
                'ipv6_enabled': False,
                'mac': '',
                'is_up': False,
                'speed': 0,
            }

            if name in stats:
                iface_info['is_up'] = stats[name].isup
                iface_info['speed'] = stats[name].speed

            for addr in addr_list:
                if addr.family == socket.AF_INET:
                    if addr.address != '127.0.0.1':
                        iface_info['ipv4'] = addr.address
                        iface_info['netmask'] = addr.netmask or ''
                elif addr.family == socket.AF_INET6:
                    raw_v6 = addr.address
                    base_v6 = raw_v6.split('%')[0]
                    if base_v6 != '::1':
                        iface_info['ipv6'].append(raw_v6)
                        iface_info['ipv6_enabled'] = True
                        if is_link_local(base_v6):
                            if not iface_info['ipv6_link_local']:
                                iface_info['ipv6_link_local'] = raw_v6
                        else:
                            if not iface_info['ipv6_primary']:
                                iface_info['ipv6_primary'] = raw_v6
                elif addr.family == psutil.AF_LINK:
                    iface_info['mac'] = addr.address

            if not iface_info['ipv6_primary'] and iface_info['ipv6_link_local']:
                iface_info['ipv6_primary'] = iface_info['ipv6_link_local']

            if iface_info['ipv4'] or iface_info['ipv6']:
                interfaces.append(iface_info)

    except Exception as e:
        logger.error("Error getting network interfaces: %s", e)

    return interfaces


def get_active_interface() -> Optional[Dict[str, Any]]:
    """Get the currently active network interface."""
    local_ip = get_local_ip()
    interfaces = get_network_interfaces()

    for iface in interfaces:
        if iface['ipv4'] == local_ip:
            return iface

    for iface in interfaces:
        if iface['is_up']:
            return iface

    return interfaces[0] if interfaces else None


def get_subnet_info(ip: str, netmask: str = "") -> Dict[str, str]:
    """Calculate subnet information from IPv4/netmask or CIDR string.

    Args:
        ip: IPv4/IPv6 address or CIDR string.
        netmask: Subnet mask (for IPv4) or prefix length.

    Returns:
        Dict with network, broadcast, cidr, prefix_len, gateway, total_hosts.
    """
    try:
        if '/' in ip and not netmask:
            interface = ipaddress.ip_interface(ip)
        elif netmask:
            interface = ipaddress.ip_interface(f"{ip}/{netmask}")
        else:
            interface = ipaddress.ip_interface(ip)
        network = interface.network

        first_host = next(network.hosts(), None)
        gateway = str(first_host) if first_host else str(network.network_address)
        broadcast = str(network.broadcast_address) if network.version == 4 else "N/A (Multicast)"
        total_hosts = (
            str(max(0, network.num_addresses - 2))
            if network.version == 4
            else str(network.num_addresses)
        )

        return {
            'network': str(network.network_address),
            'broadcast': broadcast,
            'cidr': str(network),
            'prefix_len': str(network.prefixlen),
            'gateway': gateway,
            'total_hosts': total_hosts,
        }
    except (ipaddress.AddressValueError, ValueError) as e:
        logger.error("Error calculating subnet: %s", e)
        return {
            'network': 'N/A', 'broadcast': 'N/A', 'cidr': 'N/A',
            'prefix_len': 'N/A', 'gateway': 'N/A', 'total_hosts': '0',
        }


def get_ip_range(subnet: str, max_hosts: int = 4096) -> List[str]:
    """Get host IPs in an IPv4 subnet (refuses brute-force scanning of huge IPv6 subnets).

    Args:
        subnet: Subnet in CIDR notation (e.g., '192.168.1.0/24').
        max_hosts: Safety cap on generated host count.

    Returns:
        List of IP address strings.
    """
    try:
        network = ipaddress.ip_network(subnet, strict=False)
        if network.version == 6 and network.num_addresses > max_hosts:
            logger.warning("Refusing to enumerate large IPv6 subnet %s (%d addresses)", subnet, network.num_addresses)
            return []
        hosts = []
        for idx, host in enumerate(network.hosts()):
            if idx >= max_hosts:
                break
            hosts.append(str(host))
        return hosts
    except (ipaddress.AddressValueError, ValueError) as e:
        logger.error("Error getting IP range: %s", e)
        return []


def get_ip_range_from_bounds(start_ip: str, end_ip: str, max_hosts: int = 4096) -> List[str]:
    """Get all IPs between start and end (inclusive, same IP version, capped at max_hosts)."""
    try:
        s_addr, _ = _split_scope(start_ip)
        e_addr, _ = _split_scope(end_ip)
        start = ipaddress.ip_address(s_addr)
        end = ipaddress.ip_address(e_addr)
        if start.version != end.version or start > end:
            return []
        count = int(end) - int(start) + 1
        if count > max_hosts:
            logger.warning("Refusing to enumerate IP range of size %d (> %d)", count, max_hosts)
            return []
        cls = ipaddress.IPv6Address if start.version == 6 else ipaddress.IPv4Address
        return [str(cls(ip)) for ip in range(int(start), int(end) + 1)]
    except (ipaddress.AddressValueError, ValueError) as e:
        logger.error("Error generating IP range: %s", e)
        return []


def get_default_gateways() -> Dict[str, str]:
    """Get default IPv4 and IPv6 gateways."""
    gateways = {'ipv4': 'N/A', 'ipv6': 'N/A'}
    system = platform.system()
    try:
        if system == "Windows":
            result = subprocess.run(
                ["ipconfig"], capture_output=True, text=True, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            in_gw = False
            for line in result.stdout.split('\n'):
                if 'Default Gateway' in line or 'Gateway' in line:
                    in_gw = True
                elif in_gw and not line.startswith(' ' * 10):
                    in_gw = False
                if in_gw:
                    m4 = re.search(r'(\d+\.\d+\.\d+\.\d+)', line)
                    if m4 and gateways['ipv4'] == 'N/A':
                        gateways['ipv4'] = m4.group(1)
                    m6 = re.search(r'([0-9a-fA-F:]+:[0-9a-fA-F:]+(?:%\d+)?)', line)
                    if m6 and gateways['ipv6'] == 'N/A' and is_ipv6(m6.group(1)):
                        gateways['ipv6'] = m6.group(1)
        else:
            r4 = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True, timeout=5)
            m4 = re.search(r'via\s+(\d+\.\d+\.\d+\.\d+)', r4.stdout)
            if m4:
                gateways['ipv4'] = m4.group(1)
            r6 = subprocess.run(["ip", "-6", "route", "show", "default"], capture_output=True, text=True, timeout=5)
            m6 = re.search(r'via\s+([0-9a-fA-F:]+)', r6.stdout)
            if m6:
                gateways['ipv6'] = m6.group(1)
    except Exception as e:
        logger.error("Error getting default gateways: %s", e)

    if gateways['ipv4'] == 'N/A':
        local_ip = get_local_ip()
        parts = local_ip.rsplit('.', 1)
        if len(parts) == 2 and local_ip != "127.0.0.1":
            gateways['ipv4'] = f"{parts[0]}.1"
    return gateways


def get_default_gateway() -> str:
    """Get the default IPv4 gateway IP.

    Returns:
        Gateway IP string or 'N/A'.
    """
    return get_default_gateways().get('ipv4', 'N/A')


def resolve_hostname(ip: str) -> str:
    """Resolve hostname for an IPv4 or IPv6 address (reverse DNS).

    Args:
        ip: IP address to resolve.

    Returns:
        Hostname or empty string.
    """
    if not ip:
        return ""
    base_ip, _ = _split_scope(ip)
    try:
        hostname = socket.getfqdn(base_ip)
        if hostname == base_ip:
            hostname = socket.gethostbyaddr(base_ip)[0]
        return hostname if hostname != base_ip else ""
    except (socket.herror, socket.gaierror, OSError):
        return ""


def get_neighbor_cache(ip_version: Optional[int] = None) -> List[Dict[str, Any]]:
    """Read OS ARP (IPv4) and NDP Neighbor Cache (IPv6) entries.

    Args:
        ip_version: Optional filter (4 or 6). None returns both.

    Returns:
        List of dicts: {ip_address, ip_version, mac_address, interface_name, state, scope_id, discovery_method}.
    """
    entries: List[Dict[str, Any]] = []
    system = platform.system()
    flags = subprocess.CREATE_NO_WINDOW if system == "Windows" else 0

    if ip_version in (None, 4):
        try:
            cmd = ["arp", "-a"] if system == "Windows" else ["ip", "-4", "neigh", "show"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5, creationflags=flags)
            if system == "Windows":
                current_iface = ""
                for line in res.stdout.splitlines():
                    iface_m = re.match(r'Interface:\s+(\S+)', line.strip())
                    if iface_m:
                        current_iface = iface_m.group(1)
                        continue
                    m = re.match(
                        r'^\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+(\S+)',
                        line
                    )
                    if m:
                        ip_addr, mac, state = m.groups()
                        if ip_addr.startswith("224.") or ip_addr.startswith("239.") or ip_addr == "255.255.255.255":
                            continue
                        entries.append({
                            'ip_address': ip_addr,
                            'ip_version': 4,
                            'mac_address': mac.upper().replace('-', ':'),
                            'interface_name': current_iface,
                            'state': state,
                            'scope_id': '',
                            'discovery_method': 'ARP Cache',
                        })
            else:
                for line in res.stdout.splitlines():
                    m = re.match(r'^(\d+\.\d+\.\d+\.\d+)\s+dev\s+(\S+)\s+lladdr\s+([0-9a-fA-F:]{17})\s+(\S+)', line)
                    if m:
                        ip_addr, iface_name, mac, state = m.groups()
                        entries.append({
                            'ip_address': ip_addr,
                            'ip_version': 4,
                            'mac_address': mac.upper(),
                            'interface_name': iface_name,
                            'state': state,
                            'scope_id': '',
                            'discovery_method': 'ARP Cache',
                        })
        except Exception as e:
            logger.debug("Error reading IPv4 ARP cache: %s", e)

    if ip_version in (None, 6):
        try:
            if system == "Windows":
                res = subprocess.run(
                    ["netsh", "interface", "ipv6", "show", "neighbors"],
                    capture_output=True, text=True, timeout=5, creationflags=flags
                )
                current_iface = ""
                current_iface_idx = ""
                for line in res.stdout.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("Interface "):
                        # e.g., "Interface 14: Wi-Fi"
                        m_if = re.match(r'^Interface\s+(\d+)\s*:\s*(.+)$', stripped)
                        if m_if:
                            current_iface_idx = m_if.group(1).strip()
                            current_iface = m_if.group(2).strip()
                        else:
                            parts = stripped.split(":", 1)
                            if len(parts) == 2:
                                current_iface = parts[1].strip()
                            current_iface_idx = ""
                        continue
                    m = re.match(
                        r'^([0-9a-fA-F:]+(?:%\d+)?)\s+([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})\s+(\S+)',
                        stripped
                    )
                    if m:
                        ip_addr, mac, state = m.groups()
                        base_ip, scope_part = _split_scope(ip_addr)
                        if not is_ipv6(base_ip):
                            continue
                        ip_obj = ipaddress.IPv6Address(base_ip)
                        if ip_obj.is_multicast or ip_obj.is_unspecified:
                            continue
                        if ip_obj.is_link_local and not scope_part and current_iface_idx:
                            scope_part = current_iface_idx
                            ip_addr = f"{base_ip}%{scope_part}"
                        norm_ip = normalize_ip_address(ip_addr)
                        entries.append({
                            'ip_address': norm_ip,
                            'ip_version': 6,
                            'mac_address': mac.upper().replace('-', ':'),
                            'interface_name': current_iface,
                            'state': state,
                            'scope_id': scope_part or '',
                            'discovery_method': 'NDP Neighbor Cache',
                        })
            else:
                res = subprocess.run(
                    ["ip", "-6", "neigh", "show"],
                    capture_output=True, text=True, timeout=5
                )
                for line in res.stdout.splitlines():
                    m = re.match(r'^([0-9a-fA-F:]+)\s+dev\s+(\S+)\s+lladdr\s+([0-9a-fA-F:]{17})\s+(\S+)', line)
                    if m:
                        ip_addr, iface_name, mac, state = m.groups()
                        if is_ipv6(ip_addr):
                            entries.append({
                                'ip_address': normalize_ip_address(ip_addr),
                                'ip_version': 6,
                                'mac_address': mac.upper(),
                                'interface_name': iface_name,
                                'state': state,
                                'scope_id': iface_name if is_link_local(ip_addr) else '',
                                'discovery_method': 'NDP Neighbor Cache',
                            })
        except Exception as e:
            logger.debug("Error reading IPv6 NDP neighbor cache: %s", e)

    return entries


def get_mac_address(ip: str) -> str:
    """Get MAC address for an IPv4 (ARP) or IPv6 (NDP) address from OS neighbor cache.

    Args:
        ip: Target IP address.

    Returns:
        MAC address string or empty string.
    """
    ver = get_ip_version(ip)
    if not ver:
        return ""
    target_norm = normalize_ip_address(ip)
    target_base, _ = _split_scope(target_norm)

    # First check neighbor cache directly (works for both IPv4 and IPv6)
    for entry in get_neighbor_cache(ip_version=ver):
        entry_base, _ = _split_scope(entry['ip_address'])
        if entry['ip_address'] == target_norm or entry_base == target_base:
            return entry['mac_address']

    # Fallback to targeted arp -a <ip> for IPv4
    if ver == 4:
        try:
            system = platform.system()
            flags = subprocess.CREATE_NO_WINDOW if system == "Windows" else 0
            cmd = ["arp", "-a", target_base] if system == "Windows" else ["arp", "-n", target_base]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=5, creationflags=flags)
            for line in result.stdout.split('\n'):
                if target_base in line:
                    match = re.search(r'([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}', line)
                    if match:
                        return match.group(0).upper().replace('-', ':')
        except Exception as e:
            logger.debug("Could not get MAC for %s: %s", ip, e)

    return ""


def get_hostname() -> str:
    """Get the local machine's hostname."""
    try:
        return socket.gethostname()
    except Exception:
        return "localhost"
