"""
services/network_topology_service.py - Grounded Network Topology Graph builder
for Phase 03. Infers only verifiable relationships (Local Interface, Default Gateway,
Same Subnet, Observed Neighbor, Known Connection, Unknown Relationship) without
fabricating switch or physical port topologies.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from app.constants import DeviceStatus, DeviceType, TopologyRelation
from database.database import DatabaseManager as Database
from database.models import Device
from database.repository import ConnectionRepository, DeviceRepository
from network.network_utils import (
    get_default_gateways,
    get_ip_version,
    get_neighbor_cache,
    get_network_interfaces,
    normalize_ip_address,
)


@dataclass
class TopologyNode:
    node_id: str
    label: str
    node_kind: str  # "local_interface" | "device" | "gateway"
    ip_address: str = ""
    ip_version: int = 4
    mac_address: str = ""
    hostname: str = ""
    vendor: str = ""
    device_type: str = DeviceType.UNKNOWN.value
    status: str = DeviceStatus.UNKNOWN.value
    device_id: Optional[int] = None
    interface_name: str = ""
    is_gateway: bool = False
    is_local: bool = False


@dataclass
class TopologyEdge:
    source_id: str
    target_id: str
    relation: str
    label: str = ""


@dataclass
class TopologyGraph:
    nodes: List[TopologyNode] = field(default_factory=list)
    edges: List[TopologyEdge] = field(default_factory=list)


class NetworkTopologyService:
    """Constructs a grounded network topology graph from local interfaces,
    gateways, neighbor cache, discovered devices, and known connections.
    """

    def __init__(self, db: Database):
        self._db = db
        self._device_repo = DeviceRepository(db)
        self._conn_repo = ConnectionRepository(db)

    def build_graph(
        self,
        ip_version_filter: Optional[int] = None,
        device_type_filter: Optional[str] = None,
        search_query: str = "",
        interfaces: Optional[List[dict]] = None,
        gateways: Optional[List[dict]] = None,
        neighbors: Optional[List[dict]] = None,
        active_connections: Optional[List[dict]] = None,
    ) -> TopologyGraph:
        """Build a TopologyGraph using real system + database state (or injected test snapshots)."""
        iface_list = interfaces if interfaces is not None else get_network_interfaces()
        gw_list = gateways if gateways is not None else get_default_gateways()
        neighbor_list = neighbors if neighbors is not None else get_neighbor_cache()
        devices = self._device_repo.get_all()

        # Collect known connection remote IPs
        conn_ips: set[str] = set()
        if active_connections is not None:
            for c in active_connections:
                rip = normalize_ip_address(c.get("remote_ip", ""))
                if rip:
                    conn_ips.add(rip)
        else:
            try:
                for c in self._conn_repo.get_recent(limit=200):
                    rip = normalize_ip_address(getattr(c, "remote_ip", ""))
                    if rip:
                        conn_ips.add(rip)
            except Exception:
                pass

        nodes_by_id: Dict[str, TopologyNode] = {}
        edges: List[TopologyEdge] = []
        edge_keys: set[Tuple[str, str, str]] = set()

        def add_edge(src: str, dst: str, rel: str, label: str = "") -> None:
            key = (src, dst, rel)
            if key not in edge_keys:
                edge_keys.add(key)
                edges.append(TopologyEdge(source_id=src, target_id=dst, relation=rel, label=label))

        # 1. Local Interface nodes & subnet networks
        iface_networks: List[Tuple[str, ipaddress._BaseNetwork]] = []
        for iface in iface_list:
            name = iface.get("name") or ""
            if not name:
                continue
            if not iface.get("is_up", True):
                continue

            v4_addrs = iface.get("ipv4_addresses") or ([iface["ipv4"]] if iface.get("ipv4") else [])
            v6_addrs = iface.get("ipv6_addresses") or ([iface["ipv6"]] if iface.get("ipv6") else [])
            if ip_version_filter == 4 and not v4_addrs:
                continue
            if ip_version_filter == 6 and not v6_addrs:
                continue

            primary_ip = (v4_addrs[0] if v4_addrs else (v6_addrs[0] if v6_addrs else ""))
            iface_id = f"iface:{name}"
            if iface_id not in nodes_by_id:
                nodes_by_id[iface_id] = TopologyNode(
                    node_id=iface_id,
                    label=f"{name}\n{primary_ip}" if primary_ip else name,
                    node_kind="local_interface",
                    ip_address=primary_ip,
                    ip_version=get_ip_version(primary_ip) or 4,
                    mac_address=iface.get("mac", ""),
                    device_type=DeviceType.COMPUTER.value,
                    status=DeviceStatus.ONLINE.value,
                    interface_name=name,
                    is_local=True,
                )

            # Build subnets for matching
            for addr_info in iface.get("addresses", []):
                ip_str = normalize_ip_address(addr_info.get("ip", ""))
                netmask = addr_info.get("netmask", "")
                if not ip_str:
                    continue
                try:
                    ip_obj = ipaddress.ip_address(ip_str)
                    if ip_obj.version == 4 and netmask:
                        net = ipaddress.ip_network(f"{ip_str}/{netmask}", strict=False)
                        iface_networks.append((iface_id, net))
                    elif ip_obj.version == 6:
                        prefix_len = addr_info.get("prefixlen", 64)
                        net = ipaddress.ip_network(f"{ip_str}/{prefix_len}", strict=False)
                        iface_networks.append((iface_id, net))
                except ValueError:
                    continue

        # Fallback hub node if no local interfaces are up/detected
        if not nodes_by_id:
            nodes_by_id["iface:local"] = TopologyNode(
                node_id="iface:local",
                label="Local Host",
                node_kind="local_interface",
                device_type=DeviceType.COMPUTER.value,
                status=DeviceStatus.ONLINE.value,
                is_local=True,
            )

        default_iface_id = next(iter(nodes_by_id.keys()))

        # Index gateways and neighbors by normalized IP
        gateway_map: Dict[str, str] = {}
        if isinstance(gw_list, dict):
            for _fam, raw_gw in gw_list.items():
                gw_ip = normalize_ip_address(raw_gw) if raw_gw else ""
                if gw_ip:
                    gateway_map[gw_ip] = ""
        else:
            for gw in gw_list:
                if isinstance(gw, dict):
                    gw_ip = normalize_ip_address(gw.get("gateway", ""))
                    if gw_ip:
                        gateway_map[gw_ip] = gw.get("interface", "")

        neighbor_map: Dict[str, str] = {}
        for nb in neighbor_list:
            nb_ip = normalize_ip_address(nb.get("ip", ""))
            if nb_ip:
                neighbor_map[nb_ip] = nb.get("interface", "")

        q = (search_query or "").strip().lower()

        # 2. Device nodes
        device_ip_to_node_id: Dict[str, str] = {}
        for dev in devices:
            dev_ip = normalize_ip_address(dev.ip_address) or dev.ip_address
            ver = dev.ip_version or get_ip_version(dev_ip) or 4
            if ip_version_filter in (4, 6) and ver != ip_version_filter:
                continue
            if device_type_filter and device_type_filter != "All" and dev.device_type != device_type_filter:
                continue
            if q:
                haystack = f"{dev_ip} {dev.hostname} {dev.display_name} {dev.vendor} {dev.mac_address} {dev.device_type}".lower()
                if q not in haystack:
                    continue

            nid = f"device:{dev.id}" if dev.id is not None else f"device:{dev_ip}"
            device_ip_to_node_id[dev_ip] = nid
            is_gw = dev_ip in gateway_map
            label_title = dev.display_name or dev.hostname or dev_ip
            nodes_by_id[nid] = TopologyNode(
                node_id=nid,
                label=f"{label_title}\n{dev_ip}" if label_title != dev_ip else dev_ip,
                node_kind="gateway" if is_gw else "device",
                ip_address=dev_ip,
                ip_version=ver,
                mac_address=dev.mac_address or "",
                hostname=dev.hostname or "",
                vendor=dev.vendor or "",
                device_type=DeviceType.ROUTER.value if is_gw and dev.device_type == DeviceType.UNKNOWN.value else (dev.device_type or DeviceType.UNKNOWN.value),
                status=dev.status or DeviceStatus.UNKNOWN.value,
                device_id=dev.id,
                is_gateway=is_gw,
            )

            # Determine grounded relationships
            linked = False
            if dev_ip in gateway_map:
                gw_iface_id = f"iface:{gateway_map[dev_ip]}" if f"iface:{gateway_map[dev_ip]}" in nodes_by_id else default_iface_id
                add_edge(gw_iface_id, nid, TopologyRelation.DEFAULT_GATEWAY.value, TopologyRelation.DEFAULT_GATEWAY.value)
                linked = True

            try:
                ip_obj = ipaddress.ip_address(dev_ip)
                for iface_id, net in iface_networks:
                    if ip_obj.version == net.version and ip_obj in net:
                        add_edge(iface_id, nid, TopologyRelation.SAME_SUBNET.value, str(net))
                        linked = True
                        break
            except ValueError:
                pass

            if dev_ip in neighbor_map:
                nb_iface = neighbor_map[dev_ip]
                nb_iface_id = f"iface:{nb_iface}" if f"iface:{nb_iface}" in nodes_by_id else default_iface_id
                add_edge(nb_iface_id, nid, TopologyRelation.OBSERVED_NEIGHBOR.value, TopologyRelation.OBSERVED_NEIGHBOR.value)
                linked = True

            if dev_ip in conn_ips:
                add_edge(default_iface_id, nid, TopologyRelation.KNOWN_CONNECTION.value, TopologyRelation.KNOWN_CONNECTION.value)
                linked = True

            if not linked:
                add_edge(default_iface_id, nid, TopologyRelation.UNKNOWN.value, TopologyRelation.UNKNOWN.value)

        # Ensure observed gateways appear even if not yet scanned into `devices`
        for gw_ip, gw_iface in gateway_map.items():
            ver = get_ip_version(gw_ip) or 4
            if ip_version_filter in (4, 6) and ver != ip_version_filter:
                continue
            if gw_ip in device_ip_to_node_id:
                continue
            if q and q not in gw_ip.lower():
                continue
            nid = f"gateway:{gw_ip}"
            nodes_by_id[nid] = TopologyNode(
                node_id=nid,
                label=f"Gateway\n{gw_ip}",
                node_kind="gateway",
                ip_address=gw_ip,
                ip_version=ver,
                device_type=DeviceType.ROUTER.value,
                status=DeviceStatus.OBSERVED.value,
                is_gateway=True,
            )
            gw_iface_id = f"iface:{gw_iface}" if f"iface:{gw_iface}" in nodes_by_id else default_iface_id
            add_edge(gw_iface_id, nid, TopologyRelation.DEFAULT_GATEWAY.value, TopologyRelation.DEFAULT_GATEWAY.value)

        return TopologyGraph(nodes=list(nodes_by_id.values()), edges=edges)
