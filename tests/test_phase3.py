"""
tests/test_phase3.py - Comprehensive test suite for Phase 03:
Advanced Device Discovery, Identification, History, Change Detection,
Alert Center, Topology Visualization, and Safe Migration.
"""

from __future__ import annotations

import os
import socket
import sqlite3
import sys
import tempfile
import unittest

from PySide6.QtWidgets import QApplication

from app.config import AppConfig
from app.constants import (
    DeviceStatus,
    DeviceType,
    EventSeverity,
    ObservationStatus,
    TopologyRelation,
)
from database.database import DatabaseManager
from database.models import Device, DiscoveryObservation
from database.repository import DeviceObservationRepository, DeviceRepository
from network.ping import ping_detailed, probe_tcp_ports
from services.device_discovery_service import DeviceDiscoveryService
from services.device_history_service import DeviceHistoryService
from services.device_identification_service import (
    DeviceIdentificationService,
    is_randomized_mac,
    normalize_mac,
)
from services.device_service import DeviceService
from services.network_change_service import NetworkChangeDetectionService
from services.network_event_service import NetworkEventService
from services.network_topology_service import NetworkTopologyService
from ui.alerts_page import AlertsPage
from ui.devices_page import DevicesPage
from ui.dialogs.device_details_dialog import DeviceDetailsDialog
from ui.topology_page import TopologyPage


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    return app


class _TempDBMixin:
    def _make_temp_db(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._db_path = os.path.join(self._tmpdir.name, "test_phase3.db")
        self.db = DatabaseManager(self._db_path)
        return self.db

    def _cleanup_temp_db(self):
        try:
            self.db.close()
        except Exception:
            pass
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass


class TestDeviceIdentification(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._make_temp_db()
        self.id_svc = DeviceIdentificationService(self.db)

    def tearDown(self):
        self._cleanup_temp_db()

    def test_mac_normalization_and_randomized_detection(self):
        self.assertEqual(normalize_mac("aa-bb-cc-11-22-33"), "AA:BB:CC:11:22:33")
        self.assertEqual(normalize_mac("invalid"), "")
        # Bit 1 of first octet (0x02) = locally administered / randomized
        self.assertTrue(is_randomized_mac("02:11:22:33:44:55"))
        self.assertTrue(is_randomized_mac("DA:A1:19:00:00:01"))
        # Globally unique unicast (Dell 00:1A:A0)
        self.assertFalse(is_randomized_mac("00:1A:A0:11:22:33"))

    def test_oui_lookup_builtin_and_db_override(self):
        self.assertEqual(self.id_svc.lookup_vendor("00:1A:A0:12:34:56"), "Dell")
        self.assertEqual(self.id_svc.lookup_vendor("02:11:22:33:44:55"), "Randomized / Local MAC")
        # Admin override in SQLite oui_vendors
        self.id_svc.upsert_oui_vendor("AA:BB:CC", "Custom Lab NIC")
        self.assertEqual(self.id_svc.lookup_vendor("aa:bb:cc:99:88:77"), "Custom Lab NIC")

    def test_evidence_based_classification(self):
        self.assertEqual(
            self.id_svc.classify_device(hostname="", vendor="", open_ports=[]),
            DeviceType.UNKNOWN.value,
        )
        self.assertEqual(
            self.id_svc.classify_device(vendor="Brother", open_ports=[9100]),
            DeviceType.PRINTER.value,
        )
        self.assertEqual(
            self.id_svc.classify_device(hostname="gw-core", is_gateway=True),
            DeviceType.ROUTER.value,
        )
        self.assertEqual(
            self.id_svc.classify_device(hostname="ubuntu-srv", open_ports=[22, 80, 443]),
            DeviceType.SERVER.value,
        )
        self.assertEqual(
            self.id_svc.classify_device(vendor="Dell", open_ports=[3389]),
            DeviceType.COMPUTER.value,
        )
        self.assertEqual(
            self.id_svc.classify_device(vendor="Espressif (ESP)"),
            DeviceType.IOT.value,
        )
        self.assertEqual(
            self.id_svc.classify_device(hostname="iPhone-15"),
            DeviceType.MOBILE.value,
        )


class TestDiscoveryHistoryAndEvents(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._make_temp_db()
        self.cfg = AppConfig(device_stale_threshold=2, event_dedup_window=300)
        self.discovery = DeviceDiscoveryService(self.db, config=self.cfg)
        self.device_repo = DeviceRepository(self.db)
        self.obs_repo = DeviceObservationRepository(self.db)

    def tearDown(self):
        self._cleanup_temp_db()

    def test_merge_observations_combines_methods_and_ports(self):
        obs1 = DiscoveryObservation(
            ip_address="192.168.1.50",
            ip_version=4,
            discovery_method="ICMP",
            observation_status=ObservationStatus.REACHABLE.value,
            latency_ms=4.2,
            open_ports=[],
        )
        obs2 = DiscoveryObservation(
            ip_address="192.168.1.50",
            ip_version=4,
            mac_address="00:1a:a0:aa:bb:cc",
            hostname="workstation-01",
            discovery_method="ARP + TCP",
            observation_status=ObservationStatus.OBSERVED.value,
            open_ports=[22, 445],
        )
        merged = self.discovery.merge_observations([obs1, obs2])
        self.assertEqual(len(merged), 1)
        m = merged[0]
        self.assertEqual(m.observation_status, ObservationStatus.REACHABLE.value)
        self.assertEqual(m.mac_address, "00:1A:A0:AA:BB:CC")
        self.assertEqual(m.hostname, "workstation-01")
        self.assertEqual(m.open_ports, [22, 445])
        self.assertIn("ICMP", m.discovery_method)
        self.assertIn("ARP", m.discovery_method)
        self.assertIn("TCP", m.discovery_method)

    def test_history_deduplication_and_stale_threshold(self):
        obs = DiscoveryObservation(
            ip_address="192.168.1.77",
            ip_version=4,
            mac_address="00:1A:A0:11:22:33",
            hostname="pc-lab",
            discovery_method="ICMP + ARP",
            observation_status=ObservationStatus.REACHABLE.value,
            latency_ms=2.5,
            open_ports=[445],
        )
        dev, is_new = self.discovery.process_observation(obs)
        self.assertTrue(is_new)
        self.assertEqual(dev.vendor, "Dell")
        self.assertEqual(dev.device_type, DeviceType.COMPUTER.value)

        # Second identical observation should not duplicate FIRST_DISCOVERED or NEW_DEVICE
        dev2, is_new2 = self.discovery.process_observation(obs)
        self.assertFalse(is_new2)
        history = self.discovery.history_service.get_device_history(dev.id)
        self.assertEqual(len([h for h in history if h.event_type == "FIRST_DISCOVERED"]), 1)

        # 1st missed scan -> STALE (not immediately OFFLINE because threshold=2)
        res1 = self.discovery.finalize_scan(seen_device_ids=set(), stale_threshold=2)
        self.assertEqual(res1["stale"], 1)
        self.assertEqual(res1["offline"], 0)
        d_stale = self.device_repo.get_by_id(dev.id)
        self.assertEqual(d_stale.status, DeviceStatus.STALE.value)

        # 2nd missed scan -> OFFLINE
        res2 = self.discovery.finalize_scan(seen_device_ids=set(), stale_threshold=2)
        self.assertEqual(res2["offline"], 1)
        d_off = self.device_repo.get_by_id(dev.id)
        self.assertEqual(d_off.status, DeviceStatus.OFFLINE.value)

        # Recovery
        self.discovery.process_observation(obs)
        events = self.discovery.event_service.get_events(device_id=dev.id)
        ev_types = {e.event_type for e in events}
        self.assertIn("NEW_DEVICE", ev_types)
        self.assertIn("DEVICE_STALE", ev_types)
        self.assertIn("DEVICE_UNREACHABLE", ev_types)
        self.assertIn("DEVICE_RECOVERED", ev_types)

    def test_event_dedup_and_mark_read(self):
        ev_svc = self.discovery.event_service
        e1 = ev_svc.create_event(
            event_type="DEVICE_STALE",
            message="Host stale",
            severity=EventSeverity.WARNING.value,
            ip_address="10.0.0.5",
            dedup_key="stale:10.0.0.5",
            dedup_window_seconds=300,
        )
        e2 = ev_svc.create_event(
            event_type="DEVICE_STALE",
            message="Host stale",
            severity=EventSeverity.WARNING.value,
            ip_address="10.0.0.5",
            dedup_key="stale:10.0.0.5",
            dedup_window_seconds=300,
        )
        self.assertIsNotNone(e1)
        self.assertIsNone(e2)
        self.assertEqual(ev_svc.count_unread(), 1)
        ev_svc.mark_read(e1.id)
        self.assertEqual(ev_svc.count_unread(), 0)


class TestTopologyAndMigration(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._make_temp_db()

    def tearDown(self):
        self._cleanup_temp_db()

    def test_grounded_topology_relationships(self):
        repo = DeviceRepository(self.db)
        repo.upsert(Device(ip_address="192.168.10.1", ip_version=4, hostname="gw", status=DeviceStatus.ONLINE.value))
        repo.upsert(Device(ip_address="192.168.10.25", ip_version=4, hostname="nas", device_type=DeviceType.SERVER.value, status=DeviceStatus.ONLINE.value))
        repo.upsert(Device(ip_address="fe80::25", ip_version=6, hostname="nas-v6", status=DeviceStatus.OBSERVED.value))
        repo.upsert(Device(ip_address="10.99.99.99", ip_version=4, hostname="remote-unknown", status=DeviceStatus.STALE.value))

        topo = NetworkTopologyService(self.db)
        graph = topo.build_graph(
            interfaces=[{
                "name": "Ethernet",
                "is_up": True,
                "ipv4": "192.168.10.10",
                "ipv4_addresses": ["192.168.10.10"],
                "ipv6_addresses": ["fe80::10"],
                "addresses": [
                    {"ip": "192.168.10.10", "netmask": "255.255.255.0"},
                    {"ip": "fe80::10", "prefixlen": 64},
                ],
            }],
            gateways=[{"gateway": "192.168.10.1", "interface": "Ethernet"}],
            neighbors=[{"ip": "fe80::25", "interface": "Ethernet", "mac": "00:11:22:33:44:55"}],
            active_connections=[],
        )

        rels = {(e.target_id, e.relation) for e in graph.edges}
        node_by_ip = {n.ip_address: n.node_id for n in graph.nodes if n.ip_address}
        self.assertIn((node_by_ip["192.168.10.1"], TopologyRelation.DEFAULT_GATEWAY.value), rels)
        self.assertIn((node_by_ip["192.168.10.25"], TopologyRelation.SAME_SUBNET.value), rels)
        self.assertIn((node_by_ip["fe80::25"], TopologyRelation.OBSERVED_NEIGHBOR.value), rels)
        self.assertIn((node_by_ip["10.99.99.99"], TopologyRelation.UNKNOWN.value), rels)

        # IPv6 filter check
        v6_graph = topo.build_graph(
            ip_version_filter=6,
            interfaces=[{
                "name": "Ethernet",
                "is_up": True,
                "ipv6_addresses": ["fe80::10"],
                "addresses": [{"ip": "fe80::10", "prefixlen": 64}],
            }],
            gateways=[],
            neighbors=[{"ip": "fe80::25", "interface": "Ethernet"}],
            active_connections=[],
        )
        v6_ips = {n.ip_address for n in v6_graph.nodes if n.node_kind == "device"}
        self.assertEqual(v6_ips, {"fe80::25"})

    def test_safe_phase3_migration_preserves_existing_data_and_creates_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy_db_path = os.path.join(tmp, "legacy.db")
            conn = sqlite3.connect(legacy_db_path)
            conn.execute("""
                CREATE TABLE devices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ip_address TEXT NOT NULL UNIQUE,
                    mac_address TEXT DEFAULT '',
                    hostname TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'UNKNOWN',
                    response_time REAL,
                    first_discovered TEXT,
                    last_seen TEXT,
                    notes TEXT DEFAULT ''
                )
            """)
            conn.execute("INSERT INTO devices (ip_address, hostname, status) VALUES ('192.168.1.10', 'legacy-host', 'ONLINE')")
            conn.commit()
            conn.close()

            migrated_db = DatabaseManager(legacy_db_path)
            try:
                self.assertTrue(os.path.exists(f"{legacy_db_path}.pre_phase3.bak"))
                dev = DeviceRepository(migrated_db).get_by_ip("192.168.1.10")
                self.assertIsNotNone(dev)
                self.assertEqual(dev.hostname, "legacy-host")
                self.assertEqual(dev.device_type, DeviceType.UNKNOWN.value)
            finally:
                migrated_db.close()


class TestLiveLoopbackAndUI(unittest.TestCase, _TempDBMixin):
    def setUp(self):
        self._app = _get_qapp()
        self._make_temp_db()

    def tearDown(self):
        self._cleanup_temp_db()

    def test_live_tcp_port_probe_loopback(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        open_port = srv.getsockname()[1]

        # Find an unused port
        tmp_s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tmp_s.bind(("127.0.0.1", 0))
        closed_port = tmp_s.getsockname()[1]
        tmp_s.close()

        try:
            raw_results = probe_tcp_ports("127.0.0.1", ports=[open_port, closed_port], timeout=0.4)
            results = {port: status for port, status, _lat in raw_results}
            self.assertEqual(results[open_port], "OPEN")
            self.assertIn(results[closed_port], ("CLOSED", "FILTERED"))
        finally:
            srv.close()

    def test_live_loopback_icmp_ping_detailed(self):
        res = ping_detailed("127.0.0.1", timeout=1.0, retries=1)
        self.assertTrue(res.reachable)

    def test_phase3_ui_widgets_smoke(self):
        discovery = DeviceDiscoveryService(self.db)
        dev, _ = discovery.process_observation(
            DiscoveryObservation(
                ip_address="192.168.1.88",
                ip_version=4,
                mac_address="00:1A:A0:AA:BB:CC",
                hostname="desktop-01",
                discovery_method="ICMP + TCP",
                observation_status=ObservationStatus.REACHABLE.value,
                latency_ms=3.1,
                open_ports=[445],
            )
        )

        alerts_page = AlertsPage(self.db)
        self.assertGreaterEqual(alerts_page._table.rowCount(), 1)

        topo_page = TopologyPage(self.db)
        self.assertGreaterEqual(len(topo_page._graph.nodes), 1)

        dev_page = DevicesPage(DeviceService(self.db), self.db)
        dev_page.refresh()
        self.assertEqual(dev_page._table.rowCount(), 1)
        self.assertEqual(dev_page._table.columnCount(), 10)

        dlg = DeviceDetailsDialog(dev, self.db)
        self.assertEqual(dlg._tabs.count(), 5)
        dlg.close()


if __name__ == "__main__":
    unittest.main()
