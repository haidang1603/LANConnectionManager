"""Input validation utilities for network parameters."""
import ipaddress
import re
from typing import Optional, Tuple

# Pre-compiled regex patterns
_HOSTNAME_RE = re.compile(
    r'^[a-zA-Z0-9]([a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?'
    r'(\.[a-zA-Z0-9]([a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?)*$'
)
_CONTROL_CHAR_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def _split_ipv6_scope(ip: str) -> Tuple[str, Optional[str]]:
    """Split an IPv6 address and optional zone/scope ID (e.g., 'fe80::1%12')."""
    if '%' in ip:
        addr_part, scope_part = ip.split('%', 1)
        return addr_part, scope_part or None
    return ip, None


def validate_ipv4(ip: str) -> bool:
    """Validate an IPv4 address."""
    if not ip or not isinstance(ip, str):
        return False
    try:
        ipaddress.IPv4Address(ip.strip())
        return True
    except (ipaddress.AddressValueError, ValueError):
        return False


def validate_ipv6(ip: str) -> bool:
    """Validate an IPv6 address (with optional %scope_id)."""
    if not ip or not isinstance(ip, str):
        return False
    raw = ip.strip()
    if raw.startswith('[') and raw.endswith(']'):
        raw = raw[1:-1]
    addr_part, scope_part = _split_ipv6_scope(raw)
    if '%' in raw and not scope_part:
        return False
    try:
        ipaddress.IPv6Address(addr_part)
        return True
    except (ipaddress.AddressValueError, ValueError):
        return False


def validate_ip(ip: str) -> bool:
    """Validate an IPv4 or IPv6 address.

    Args:
        ip: IP address string (IPv4 or IPv6, optional %scope_id).

    Returns:
        True if valid IPv4 or IPv6 address.
    """
    return validate_ipv4(ip) or validate_ipv6(ip)


def validate_port(port) -> bool:
    """Validate a port number.

    Args:
        port: Port number (int or string).

    Returns:
        True if valid port (1-65535).
    """
    try:
        port_int = int(port)
        return 1 <= port_int <= 65535
    except (ValueError, TypeError):
        return False


def validate_subnet(subnet: str) -> bool:
    """Validate an IPv4 or IPv6 subnet in CIDR notation.

    Args:
        subnet: Subnet string (e.g., '192.168.1.0/24' or 'fe80::/64').

    Returns:
        True if valid subnet.
    """
    if not subnet or '/' not in subnet:
        return False
    try:
        ipaddress.ip_network(subnet.strip(), strict=False)
        return True
    except (ipaddress.AddressValueError, ipaddress.NetmaskValueError, ValueError):
        return False


def validate_ip_range(start_ip: str, end_ip: str) -> bool:
    """Validate an IP range (same IP version, start <= end).

    Args:
        start_ip: Start of range.
        end_ip: End of range.

    Returns:
        True if valid range (start <= end).
    """
    try:
        s_addr, _ = _split_ipv6_scope(start_ip.strip())
        e_addr, _ = _split_ipv6_scope(end_ip.strip())
        start = ipaddress.ip_address(s_addr)
        end = ipaddress.ip_address(e_addr)
        if start.version != end.version:
            return False
        return start <= end
    except (ipaddress.AddressValueError, ValueError, AttributeError):
        return False


def is_private_ip(ip: str) -> bool:
    """Check if an IPv4 or IPv6 address is private/local (LAN).

    Args:
        ip: IP address string.

    Returns:
        True if private, unique-local, or link-local address.
    """
    try:
        addr_part, _ = _split_ipv6_scope(ip.strip())
        addr = ipaddress.ip_address(addr_part)
        return addr.is_private or addr.is_link_local
    except (ipaddress.AddressValueError, ValueError, AttributeError):
        return False


def validate_hostname(hostname: str) -> bool:
    """Validate a hostname.

    Args:
        hostname: Hostname string.

    Returns:
        True if valid hostname.
    """
    if not hostname or len(hostname) > 253:
        return False
    return bool(_HOSTNAME_RE.match(hostname))


def sanitize_input(text: str, max_length: int = 500) -> str:
    """Sanitize user input text.

    Args:
        text: Raw input text.
        max_length: Maximum allowed length.

    Returns:
        Sanitized text.
    """
    if not text:
        return ""
    # Strip whitespace and limit length
    text = text.strip()[:max_length]
    # Remove null bytes and control characters (keep newlines, tabs)
    text = _CONTROL_CHAR_RE.sub('', text)
    return text


def validate_ip_or_hostname(target: str) -> bool:
    """Validate whether target is a valid IPv4, IPv6, or hostname."""
    if not target or not isinstance(target, str):
        return False
    cleaned = target.strip()
    return validate_ip(cleaned) or validate_hostname(cleaned)


def parse_ip_port(address: str) -> Optional[Tuple[str, int]]:
    """Parse an 'IP:port' or '[IPv6]:port' string.

    Args:
        address: String in format 'IPv4:port' or '[IPv6]:port'.

    Returns:
        Tuple of (ip, port) or None if invalid.
    """
    if not address or not isinstance(address, str):
        return None
    raw = address.strip()
    try:
        if raw.startswith('['):
            if ']:' not in raw:
                return None
            ip, port_str = raw[1:].split(']:', 1)
            if validate_ipv6(ip) and validate_port(port_str):
                return (ip, int(port_str))
            return None

        parts = raw.rsplit(':', 1)
        if len(parts) != 2:
            return None
        ip, port_str = parts
        if validate_ipv4(ip) and validate_port(port_str):
            return (ip, int(port_str))
        return None
    except (ValueError, IndexError):
        return None
