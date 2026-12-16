"""
ui/topology_page.py - Interactive Network Topology Visualization using PySide6
QGraphicsView / QGraphicsScene for Phase 03.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.constants import DeviceStatus, DeviceType, TopologyRelation
from database.database import DatabaseManager as Database
from database.repository import DeviceRepository
from services.network_topology_service import (
    NetworkTopologyService,
    TopologyEdge,
    TopologyGraph,
    TopologyNode,
)
from ui.dialogs.device_details_dialog import DeviceDetailsDialog


_STATUS_COLORS = {
    DeviceStatus.ONLINE.value: "#22C55E",
    DeviceStatus.REACHABLE.value: "#22C55E",
    DeviceStatus.OBSERVED.value: "#38BDF8",
    DeviceStatus.STALE.value: "#F59E0B",
    DeviceStatus.OFFLINE.value: "#EF4444",
    DeviceStatus.UNREACHABLE.value: "#EF4444",
    "BLOCKED": "#991B1B",
    DeviceStatus.UNKNOWN.value: "#64748B",
}

_EDGE_COLORS = {
    TopologyRelation.DEFAULT_GATEWAY.value: "#F59E0B",
    TopologyRelation.SAME_SUBNET.value: "#38BDF8",
    TopologyRelation.OBSERVED_NEIGHBOR.value: "#22C55E",
    TopologyRelation.KNOWN_CONNECTION.value: "#A855F7",
    TopologyRelation.UNKNOWN.value: "#4755F5",
}


class _TopologyNodeItem(QGraphicsEllipseItem):
    """Clickable node item in the topology scene."""

    def __init__(self, node: TopologyNode, x: float, y: float, radius: float, on_select):
        super().__init__(-radius, -radius, radius * 2, radius * 2)
        self.node = node
        self._on_select = on_select
        self.setPos(x, y)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        fill = QColor(_STATUS_COLORS.get(node.status, "#64748B"))
        if node.is_local:
            fill = QColor("#6366F1")
        elif node.is_gateway:
            fill = QColor("#F59E0B")
        self.setBrush(QBrush(fill))

        border_color = QColor("#FFFFFF") if node.is_local or node.is_gateway else QColor("#0F172A")
        self.setPen(QPen(border_color, 2.5 if (node.is_local or node.is_gateway) else 1.5))

        # Label below node
        lbl = QGraphicsSimpleTextItem(node.label, self)
        lbl.setBrush(QBrush(QColor("#E2E8F0")))
        font = QFont()
        font.setPointSize(8)
        lbl.setFont(font)
        rect = lbl.boundingRect()
        lbl.setPos(-rect.width() / 2, radius + 4)

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if self._on_select:
            self._on_select(self.node)


class _InteractiveTopologyView(QGraphicsView):
    """QGraphicsView with drag panning and mouse-wheel zoom."""

    def __init__(self, scene: QGraphicsScene, parent: Optional[QWidget] = None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor("#0F172A")))

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)


class TopologyPage(QWidget):
    """Interactive network topology visualization page."""

    def __init__(self, db: Database, can_edit: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._db = db
        self._can_edit = can_edit
        self._topology_service = NetworkTopologyService(db)
        self._device_repo = DeviceRepository(db)
        self._graph = TopologyGraph()
        self._selected_node: Optional[TopologyNode] = None
        self._setup_ui()
        self.refresh()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        # Header & controls
        top_row = QHBoxLayout()
        title = QLabel("Network Topology")
        title.setObjectName("PageTitle")
        top_row.addWidget(title)
        top_row.addStretch()

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search IP, hostname, vendor...")
        self._search_input.setMaximumWidth(220)
        self._search_input.textChanged.connect(self.refresh)
        top_row.addWidget(self._search_input)

        self._ip_filter = QComboBox()
        self._ip_filter.addItems(["All IP", "IPv4", "IPv6"])
        self._ip_filter.currentIndexChanged.connect(self.refresh)
        top_row.addWidget(self._ip_filter)

        self._type_filter = QComboBox()
        self._type_filter.addItem("All")
        for dt in DeviceType:
            self._type_filter.addItem(dt.value)
        self._type_filter.currentIndexChanged.connect(self.refresh)
        top_row.addWidget(self._type_filter)

        zoom_in_btn = QPushButton("Zoom +")
        zoom_in_btn.clicked.connect(lambda: self._view.scale(1.2, 1.2))
        top_row.addWidget(zoom_in_btn)

        zoom_out_btn = QPushButton("Zoom -")
        zoom_out_btn.clicked.connect(lambda: self._view.scale(1 / 1.2, 1 / 1.2))
        top_row.addWidget(zoom_out_btn)

        fit_btn = QPushButton("Fit View")
        fit_btn.clicked.connect(self._fit_view)
        top_row.addWidget(fit_btn)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("PrimaryBtn")
        refresh_btn.clicked.connect(self.refresh)
        top_row.addWidget(refresh_btn)

        layout.addLayout(top_row)

        # Body: GraphicsView + Inspector
        body = QHBoxLayout()
        self._scene = QGraphicsScene(self)
        self._view = _InteractiveTopologyView(self._scene)
        body.addWidget(self._view, 3)

        inspector = QFrame()
        inspector.setObjectName("Card")
        inspector.setMinimumWidth(260)
        inspector.setMaximumWidth(340)
        insp_layout = QVBoxLayout(inspector)
        insp_layout.setContentsMargins(14, 14, 14, 14)
        insp_layout.setSpacing(10)

        insp_title = QLabel("Node Inspector")
        insp_title.setStyleSheet("font-size: 14px; font-weight: bold;")
        insp_layout.addWidget(insp_title)

        self._summary_label = QLabel("Nodes: 0 | Edges: 0")
        self._summary_label.setProperty("role", "muted")
        insp_layout.addWidget(self._summary_label)

        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()
        self._lang_mgr.language_changed.connect(self.retranslate)
        self.retranslate()

        self._inspector_text = QTextEdit()
        self._inspector_text.setReadOnly(True)
        self._inspector_text.setPlaceholderText("Click any node in the topology to inspect details.")
        insp_layout.addWidget(self._inspector_text, 1)

        self._open_details_btn = QPushButton("Open Device Details")
        self._open_details_btn.setObjectName("PrimaryBtn")
        self._open_details_btn.setEnabled(False)
        self._open_details_btn.clicked.connect(self._open_selected_device_details)
        insp_layout.addWidget(self._open_details_btn)

        body.addWidget(inspector, 1)
        layout.addLayout(body, 1)

    def retranslate(self, _lang: str = "") -> None:
        if hasattr(self, "_lang_mgr") and hasattr(self, "_scene"):
            pass

    def refresh(self) -> None:
        ip_txt = self._ip_filter.currentText()
        ip_ver = 4 if ip_txt == "IPv4" else (6 if ip_txt == "IPv6" else None)
        dev_type = self._type_filter.currentText()
        search = self._search_input.text().strip()

        self._graph = self._topology_service.build_graph(
            ip_version_filter=ip_ver,
            device_type_filter=dev_type,
            search_query=search,
        )
        self._render_graph()

    def _render_graph(self) -> None:
        self._scene.clear()
        self._selected_node = None
        self._open_details_btn.setEnabled(False)
        self._summary_label.setText(
            f"Nodes: {len(self._graph.nodes)} | Edges: {len(self._graph.edges)}"
        )

        if not self._graph.nodes:
            return

        positions: Dict[str, QPointF] = {}
        local_nodes = [n for n in self._graph.nodes if n.is_local]
        gateway_nodes = [n for n in self._graph.nodes if n.is_gateway and not n.is_local]
        other_nodes = [n for n in self._graph.nodes if not n.is_local and not n.is_gateway]

        # Position local interfaces near center
        if len(local_nodes) == 1:
            positions[local_nodes[0].node_id] = QPointF(0, 0)
        else:
            for idx, n in enumerate(local_nodes):
                angle = (2 * math.pi * idx) / max(1, len(local_nodes))
                positions[n.node_id] = QPointF(90 * math.cos(angle), 90 * math.sin(angle))

        # Position gateways on inner ring
        for idx, n in enumerate(gateway_nodes):
            angle = (2 * math.pi * idx) / max(1, len(gateway_nodes)) - math.pi / 2
            positions[n.node_id] = QPointF(210 * math.cos(angle), 210 * math.sin(angle))

        # Position discovered devices on outer ring(s)
        per_ring = 14
        for idx, n in enumerate(other_nodes):
            ring = idx // per_ring
            ring_idx = idx % per_ring
            ring_count = min(per_ring, len(other_nodes) - ring * per_ring)
            radius = 340 + ring * 130
            angle = (2 * math.pi * ring_idx) / max(1, ring_count)
            positions[n.node_id] = QPointF(radius * math.cos(angle), radius * math.sin(angle))

        # Draw edges first
        for edge in self._graph.edges:
            p1 = positions.get(edge.source_id)
            p2 = positions.get(edge.target_id)
            if p1 is None or p2 is None:
                continue
            line = QGraphicsLineItem(p1.x(), p1.y(), p2.x(), p2.y())
            color = QColor(_EDGE_COLORS.get(edge.relation, "#64748B"))
            pen = QPen(color, 1.6)
            if edge.relation == TopologyRelation.UNKNOWN.value:
                pen.setStyle(Qt.PenStyle.DashLine)
            line.setPen(pen)
            line.setToolTip(f"{edge.relation}: {edge.label}")
            self._scene.addItem(line)

        # Draw nodes on top
        for node in self._graph.nodes:
            pos = positions.get(node.node_id, QPointF(0, 0))
            radius = 22 if (node.is_local or node.is_gateway) else 16
            item = _TopologyNodeItem(node, pos.x(), pos.y(), radius, self._on_node_selected)
            self._scene.addItem(item)

        self._fit_view()

    def _fit_view(self) -> None:
        rect = self._scene.itemsBoundingRect()
        if not rect.isNull():
            rect.adjust(-60, -60, 60, 60)
            self._view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def _on_node_selected(self, node: TopologyNode) -> None:
        self._selected_node = node
        self._open_details_btn.setEnabled(node.device_id is not None)
        rel_lines = [
            f"- {e.relation} ({e.label})"
            for e in self._graph.edges
            if e.source_id == node.node_id or e.target_id == node.node_id
        ]
        self._inspector_text.setPlainText(
            f"Kind: {node.node_kind}\n"
            f"IP Address: {node.ip_address or 'N/A'}\n"
            f"IP Version: IPv{node.ip_version}\n"
            f"MAC Address: {node.mac_address or 'N/A'}\n"
            f"Hostname: {node.hostname or 'N/A'}\n"
            f"Vendor: {node.vendor or 'Unknown'}\n"
            f"Device Type: {node.device_type}\n"
            f"Status: {node.status}\n\n"
            f"Relationships:\n" + ("\n".join(rel_lines) if rel_lines else "None")
        )

    def _open_selected_device_details(self) -> None:
        if not self._selected_node or self._selected_node.device_id is None:
            return
        device = self._device_repo.get_by_id(self._selected_node.device_id)
        if device is None:
            return
        dlg = DeviceDetailsDialog(device, self._db, can_edit=self._can_edit, parent=self)
        dlg.exec()
        self.refresh()
