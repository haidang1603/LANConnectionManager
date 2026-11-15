"""
services/device_identification_service.py - Offline MAC OUI lookup and evidence-based
device identification and classification for Phase 03.
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

from app.constants import DeviceType
from database.database import DatabaseManager as Database
from database.repository import OUIVendorRepository


# Curated offline OUI prefix table (uppercase colon-separated 3-byte prefixes).
# Administrators can add or override entries in the `oui_vendors` SQLite table.
BUILTIN_OUI_VENDORS: dict[str, str] = {
    # Virtualization / Hypervisors / Containers
    "00:05:69": "VMware",
    "00:0C:29": "VMware",
    "00:1C:14": "VMware",
    "00:50:56": "VMware",
    "08:00:27": "Oracle VirtualBox",
    "0A:00:27": "Oracle VirtualBox",
    "52:54:00": "QEMU / KVM",
    "00:15:5D": "Microsoft Hyper-V",
    "00:16:3E": "Xen",
    # Major PC / Server / NIC Manufacturers
    "00:1A:A0": "Dell",
    "14:FE:B5": "Dell",
    "18:66:DA": "Dell",
    "24:6E:96": "Dell",
    "54:9F:35": "Dell",
    "B0:83:FE": "Dell",
    "D4:BE:D9": "Dell",
    "F8:BC:12": "Dell",
    "00:1E:0B": "Hewlett Packard",
    "00:25:B3": "Hewlett Packard",
    "3C:D9:2B": "Hewlett Packard",
    "9C:8E:99": "Hewlett Packard",
    "D4:85:64": "Hewlett Packard",
    "00:21:CC": "Lenovo",
    "28:D2:44": "Lenovo",
    "54:EE:75": "Lenovo",
    "98:FA:9B": "Lenovo",
    "E8:6A:64": "Lenovo",
    "00:1B:63": "Apple",
    "00:23:12": "Apple",
    "00:25:00": "Apple",
    "28:CF:E9": "Apple",
    "3C:15:C2": "Apple",
    "60:03:08": "Apple",
    "A4:83:E7": "Apple",
    "F0:18:98": "Apple",
    "00:1B:21": "Intel",
    "00:1E:64": "Intel",
    "3C:97:0E": "Intel",
    "68:05:CA": "Intel",
    "8C:8D:28": "Intel",
    "A0:36:9F": "Intel",
    "D4:3D:7E": "Micro-Star (MSI)",
    "00:D8:61": "Micro-Star (MSI)",
    "04:D4:C4": "ASUSTek",
    "1C:87:2C": "ASUSTek",
    "2C:FD:A1": "ASUSTek",
    "AC:22:0B": "ASUSTek",
    "00:E0:4C": "Realtek",
    "52:54:4C": "Realtek",
    "74:D4:35": "Giga-Byte",
    "E0:D5:5E": "Giga-Byte",
    # Networking / Routers / Switches / APs
    "00:00:0C": "Cisco",
    "00:1B:D5": "Cisco",
    "00:23:04": "Cisco",
    "58:AC:78": "Cisco",
    "00:09:5B": "Netgear",
    "20:4E:7F": "Netgear",
    "A0:40:A0": "Netgear",
    "C4:04:15": "Netgear",
    "00:1D:0F": "TP-Link",
    "50:C7:BF": "TP-Link",
    "60:32:B1": "TP-Link",
    "98:DA:C4": "TP-Link",
    "C0:25:E9": "TP-Link",
    "E8:94:F6": "TP-Link",
    "00:0C:42": "MikroTik",
    "4C:5E:0C": "MikroTik",
    "64:D1:54": "MikroTik",
    "B8:69:F4": "MikroTik",
    "D4:CA:6D": "MikroTik",
    "00:27:22": "Ubiquiti",
    "18:E8:29": "Ubiquiti",
    "24:5A:4C": "Ubiquiti",
    "74:83:C2": "Ubiquiti",
    "F0:9F:C2": "Ubiquiti",
    "FC:EC:DA": "Ubiquiti",
    "00:18:E7": "Cameo / D-Link",
    "00:26:5A": "D-Link",
    "1C:7E:E5": "D-Link",
    "C8:BE:19": "D-Link",
    "00:14:BF": "Linksys",
    "C0:56:27": "Linksys / Belkin",
    "00:1E:58": "D-Link",
    "00:24:01": "D-Link",
    "00:10:18": "Broadcom",
    "00:90:4C": "Epigram / Broadcom",
    "70:8B:CD": "ASUSTek",
    # Printers
    "00:00:48": "Seiko Epson",
    "00:26:AB": "Seiko Epson",
    "AC:18:26": "Seiko Epson",
    "00:00:85": "Canon",
    "18:0C:AC": "Canon",
    "F4:81:39": "Canon",
    "00:80:77": "Brother",
    "30:05:5C": "Brother",
    "B4:22:00": "Brother",
    "00:17:C8": "Kyocera",
    "00:C0:EE": "Kyocera",
    "00:01:E6": "HP (Printer/Jetdirect)",
    "00:10:83": "HP (Printer/Jetdirect)",
    # Mobile & Consumer Devices
    "00:12:FB": "Samsung",
    "00:16:32": "Samsung",
    "24:4B:81": "Samsung",
    "50:01:BB": "Samsung",
    "84:25:DB": "Samsung",
    "CC:07:AB": "Samsung",
    "28:6C:07": "Xiaomi",
    "64:09:80": "Xiaomi",
    "78:11:DC": "Xiaomi",
    "00:E0:FC": "Huawei",
    "28:31:52": "Huawei",
    "48:46:FB": "Huawei",
    "04:18:D6": "Ubiquiti",
    # Single-board computers & IoT
    "B8:27:EB": "Raspberry Pi",
    "DC:A6:32": "Raspberry Pi",
    "E4:5F:01": "Raspberry Pi",
    "2C:CF:67": "Raspberry Pi",
    "18:FE:34": "Espressif (ESP)",
    "24:0A:C4": "Espressif (ESP)",
    "30:AE:A4": "Espressif (ESP)",
    "A4:CF:12": "Espressif (ESP)",
    "EC:FA:BC": "Espressif (ESP)",
    "18:B4:30": "Nest Labs",
    "44:65:0D": "Amazon",
    "74:C2:46": "Amazon",
    "F0:27:2D": "Amazon",
    "1C:F2:9A": "Google",
    "54:60:09": "Google",
    "F4:F5:D8": "Google",
    "00:17:88": "Philips Hue",
    "B8:E9:37": "Sonos",
    "00:0E:58": "Sonos",
}

_MAC_HEX_RE = re.compile(r"[^0-9A-Fa-f]")


def normalize_mac(mac_address: Optional[str]) -> str:
    """Normalize a MAC address to uppercase colon-separated XX:XX:XX:XX:XX:XX."""
    if not mac_address:
        return ""
    cleaned = _MAC_HEX_RE.sub("", mac_address.strip())
    if len(cleaned) != 12:
        return ""
    cleaned = cleaned.upper()
    return ":".join(cleaned[i:i + 2] for i in range(0, 12, 2))


def is_randomized_mac(mac_address: Optional[str]) -> bool:
    """Return True if the MAC address is unicast and locally administered (LAA bit set)."""
    normalized = normalize_mac(mac_address)
    if not normalized:
        return False
    first_octet = int(normalized[:2], 16)
    is_multicast = bool(first_octet & 0x01)
    is_locally_administered = bool(first_octet & 0x02)
    return (not is_multicast) and is_locally_administered


class DeviceIdentificationService:
    """Identifies device vendors via offline OUI lookup and classifies devices from evidence."""

    def __init__(self, db: Optional[Database] = None):
        self._oui_repo = OUIVendorRepository(db) if db is not None else None

    def lookup_vendor(self, mac_address: Optional[str]) -> str:
        """Look up the vendor name for a MAC address.

        Returns an empty string if MAC is missing/invalid, 'Randomized / Local MAC'
        if locally administered and not explicitly overridden in the DB, or the
        matched vendor name.
        """
        normalized = normalize_mac(mac_address)
        if not normalized:
            return ""

        prefix = normalized[:8]
        if self._oui_repo is not None:
            custom = self._oui_repo.get(prefix)
            if custom:
                return custom

        vendor = BUILTIN_OUI_VENDORS.get(prefix)
        if vendor:
            return vendor

        if is_randomized_mac(normalized):
            return "Randomized / Local MAC"
        return ""

    def upsert_oui_vendor(self, mac_prefix: str, vendor_name: str) -> str:
        """Persist a custom/updated OUI vendor mapping into SQLite."""
        cleaned = _MAC_HEX_RE.sub("", (mac_prefix or "").strip()).upper()
        if len(cleaned) < 6:
            raise ValueError("MAC prefix must contain at least 6 hexadecimal characters.")
        prefix = f"{cleaned[0:2]}:{cleaned[2:4]}:{cleaned[4:6]}"
        if self._oui_repo is None:
            raise RuntimeError("Database is required to save OUI vendor mappings.")
        self._oui_repo.upsert(prefix, vendor_name.strip())
        return prefix

    def classify_device(
        self,
        hostname: Optional[str] = None,
        vendor: Optional[str] = None,
        open_ports: Optional[Iterable[int]] = None,
        current_type: Optional[str] = None,
        is_gateway: bool = False,
    ) -> str:
        """Classify a device strictly from available evidence.

        Never guesses when evidence is absent; returns DeviceType.UNKNOWN.value.
        If `current_type` is already a specific (non-Unknown) type, preserves it
        unless `is_gateway` upgrades an unknown/generic device or stronger evidence exists.
        """
        valid_types = {t.value for t in DeviceType}
        if current_type and current_type in valid_types and current_type != DeviceType.UNKNOWN.value:
            return current_type

        ports = set(int(p) for p in (open_ports or []) if p is not None)
        host_l = (hostname or "").strip().lower()
        vendor_l = (vendor or "").strip().lower()

        if is_gateway:
            return DeviceType.ROUTER.value

        # 1. Printer indicators
        printer_ports = {515, 631, 9100}
        printer_vendors = ("canon", "brother", "epson", "kyocera", "xerox", "lexmark", "printer")
        if (ports & printer_ports) or any(v in vendor_l for v in printer_vendors):
            return DeviceType.PRINTER.value
        if any(k in host_l for k in ("printer", "epson", "canon", "brother", "laserjet", "officejet")):
            return DeviceType.PRINTER.value

        # 2. Switch / Router indicators
        if any(k in host_l for k in ("switch", "sw-", "-sw")):
            return DeviceType.SWITCH.value
        router_vendors = ("mikrotik", "cisco", "ubiquiti", "tp-link", "netgear", "d-link", "linksys")
        if any(k in host_l for k in ("router", "gateway", "gw-", "firewall", "pfsense", "opnsense", "openwrt")):
            return DeviceType.ROUTER.value
        if any(v in vendor_l for v in router_vendors) and (53 in ports or 80 in ports or 443 in ports):
            return DeviceType.ROUTER.value

        # 3. IoT indicators
        iot_vendors = ("espressif", "nest", "philips hue", "sonos", "raspberry pi")
        if any(v in vendor_l for v in iot_vendors):
            return DeviceType.IOT.value
        if any(k in host_l for k in ("esp-", "esp32", "esp8266", "tasmota", "shelly", "hue", "sonos", "camera", "cam-")):
            return DeviceType.IOT.value

        # 4. Mobile indicators
        if any(k in host_l for k in ("iphone", "ipad", "android", "galaxy", "pixel-", "oneplus", "redmi")):
            return DeviceType.MOBILE.value

        # 5. Server indicators (headless / infrastructure ports or hostname)
        server_ports = {22, 53, 80, 443, 3306, 5432, 6379, 8080, 8443}
        if any(k in host_l for k in ("srv", "server", "nas", "proxmox", "esxi", "ubuntu-srv", "debian")):
            return DeviceType.SERVER.value
        if len(ports & server_ports) >= 2 and 3389 not in ports:
            return DeviceType.SERVER.value

        # 6. Computer / Workstation indicators
        computer_vendors = ("dell", "hewlett packard", "lenovo", "apple", "intel", "asustek", "micro-star", "giga-byte", "vmware", "virtualbox", "qemu", "hyper-v")
        if 3389 in ports or 445 in ports:
            return DeviceType.COMPUTER.value
        if any(k in host_l for k in ("desktop", "laptop", "pc", "workstation", "macbook", "imac", "win-")):
            return DeviceType.COMPUTER.value
        if any(v in vendor_l for v in computer_vendors):
            return DeviceType.COMPUTER.value

        return DeviceType.UNKNOWN.value
