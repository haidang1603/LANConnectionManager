"""Vector SVG icon helper rendered via QSvgRenderer (zero emojis)."""

from __future__ import annotations

from enum import Enum
from typing import Dict, Tuple

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


class IconName(str, Enum):
    DASHBOARD = "dashboard"
    ADMIN = "admin"
    DEVICES = "devices"
    TOPOLOGY = "topology"
    ALERTS = "alerts"
    CONNECTIONS = "connections"
    UTILITIES = "utilities"
    MONITOR = "monitor"
    LOGS = "logs"
    SETTINGS = "settings"
    SEARCH = "search"
    REFRESH = "refresh"
    SCAN = "scan"
    SUN = "sun"
    MOON = "moon"
    USER = "user"
    SHIELD = "shield"
    CHEVRON_LEFT = "chevron_left"
    CHEVRON_RIGHT = "chevron_right"
    CHEVRON_DOWN = "chevron_down"
    CHECK_CIRCLE = "check_circle"
    ALERT_TRIANGLE = "alert_triangle"
    X_CIRCLE = "x_circle"
    INFO = "info"
    CLOSE = "close"
    UPLOAD = "upload"
    DOWNLOAD = "download"
    SEND = "send"
    CHAT = "chat"
    NETWORK = "network"
    SERVER = "server"
    ACTIVITY = "activity"
    LOCK = "lock"
    TRASH = "trash"
    PLUS = "plus"
    FILTER = "filter"
    BACKUP = "backup"
    PAPERCLIP = "paperclip"
    FOLDER = "folder"


_SVG_PATHS: Dict[str, str] = {
    IconName.DASHBOARD: (
        '<rect x="3" y="3" width="7" height="9" rx="1.5"/>'
        '<rect x="14" y="3" width="7" height="5" rx="1.5"/>'
        '<rect x="14" y="12" width="7" height="9" rx="1.5"/>'
        '<rect x="3" y="16" width="7" height="5" rx="1.5"/>'
    ),
    IconName.ADMIN: (
        '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'
        '<path d="m9 12 2 2 4-4"/>'
    ),
    IconName.DEVICES: (
        '<rect x="2" y="3" width="20" height="14" rx="2"/>'
        '<path d="M8 21h8"/><path d="M12 17v4"/>'
    ),
    IconName.TOPOLOGY: (
        '<circle cx="12" cy="5" r="2.5"/>'
        '<circle cx="5" cy="19" r="2.5"/>'
        '<circle cx="19" cy="19" r="2.5"/>'
        '<path d="M12 7.5v4.5M12 12l-5.5 5M12 12l5.5 5"/>'
    ),
    IconName.ALERTS: (
        '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>'
        '<path d="M13.73 21a2 2 0 0 1-3.46 0"/>'
    ),
    IconName.CONNECTIONS: (
        '<path d="M9 17H7A5 5 0 0 1 7 7h2"/>'
        '<path d="M15 7h2a5 5 0 1 1 0 10h-2"/>'
        '<line x1="8" y1="12" x2="16" y2="12"/>'
    ),
    IconName.UTILITIES: (
        '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>'
    ),
    IconName.MONITOR: (
        '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>'
    ),
    IconName.LOGS: (
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
        '<polyline points="14 2 14 8 20 8"/>'
        '<line x1="8" y1="13" x2="16" y2="13"/>'
        '<line x1="8" y1="17" x2="16" y2="17"/>'
    ),
    IconName.SETTINGS: (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>'
    ),
    IconName.SEARCH: (
        '<circle cx="11" cy="11" r="7"/>'
        '<line x1="21" y1="21" x2="16.65" y2="16.65"/>'
    ),
    IconName.REFRESH: (
        '<polyline points="23 4 23 10 17 10"/>'
        '<path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>'
    ),
    IconName.SCAN: (
        '<circle cx="12" cy="12" r="9"/>'
        '<circle cx="12" cy="12" r="4"/>'
        '<line x1="12" y1="3" x2="12" y2="12"/>'
    ),
    IconName.SUN: (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>'
    ),
    IconName.MOON: (
        '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
    ),
    IconName.USER: (
        '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/>'
        '<circle cx="12" cy="7" r="4"/>'
    ),
    IconName.SHIELD: (
        '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>'
    ),
    IconName.CHEVRON_LEFT: '<polyline points="15 18 9 12 15 6"/>',
    IconName.CHEVRON_RIGHT: '<polyline points="9 18 15 12 9 6"/>',
    IconName.CHEVRON_DOWN: '<polyline points="6 9 12 15 18 9"/>',
    IconName.CHECK_CIRCLE: (
        '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>'
        '<polyline points="22 4 12 14.01 9 11.01"/>'
    ),
    IconName.ALERT_TRIANGLE: (
        '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>'
        '<line x1="12" y1="9" x2="12" y2="13"/>'
        '<line x1="12" y1="17" x2="12.01" y2="17"/>'
    ),
    IconName.X_CIRCLE: (
        '<circle cx="12" cy="12" r="10"/>'
        '<line x1="15" y1="9" x2="9" y2="15"/>'
        '<line x1="9" y1="9" x2="15" y2="15"/>'
    ),
    IconName.INFO: (
        '<circle cx="12" cy="12" r="10"/>'
        '<line x1="12" y1="16" x2="12" y2="12"/>'
        '<line x1="12" y1="8" x2="12.01" y2="8"/>'
    ),
    IconName.CLOSE: (
        '<line x1="18" y1="6" x2="6" y2="18"/>'
        '<line x1="6" y1="6" x2="18" y2="18"/>'
    ),
    IconName.UPLOAD: (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<polyline points="17 8 12 3 7 8"/>'
        '<line x1="12" y1="3" x2="12" y2="15"/>'
    ),
    IconName.DOWNLOAD: (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<polyline points="7 10 12 15 17 10"/>'
        '<line x1="12" y1="15" x2="12" y2="3"/>'
    ),
    IconName.SEND: (
        '<line x1="22" y1="2" x2="11" y2="13"/>'
        '<polygon points="22 2 15 22 11 13 2 9 22 2"/>'
    ),
    IconName.CHAT: (
        '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'
    ),
    IconName.NETWORK: (
        '<rect x="9" y="2" width="6" height="6" rx="1"/>'
        '<rect x="2" y="16" width="6" height="6" rx="1"/>'
        '<rect x="16" y="16" width="6" height="6" rx="1"/>'
        '<path d="M5 16v-4h14v4M12 8v4"/>'
    ),
    IconName.SERVER: (
        '<rect x="2" y="3" width="20" height="7" rx="1.5"/>'
        '<rect x="2" y="14" width="20" height="7" rx="1.5"/>'
        '<line x1="6" y1="6.5" x2="6.01" y2="6.5"/>'
        '<line x1="6" y1="17.5" x2="6.01" y2="17.5"/>'
    ),
    IconName.ACTIVITY: (
        '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>'
    ),
    IconName.LOCK: (
        '<rect x="3" y="11" width="18" height="11" rx="2"/>'
        '<path d="M7 11V7a5 5 0 0 1 10 0v4"/>'
    ),
    IconName.TRASH: (
        '<polyline points="3 6 5 6 21 6"/>'
        '<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>'
        '<path d="M10 11v6M14 11v6"/>'
    ),
    IconName.PLUS: (
        '<line x1="12" y1="5" x2="12" y2="19"/>'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
    ),
    IconName.FILTER: (
        '<polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/>'
    ),
    IconName.BACKUP: (
        '<ellipse cx="12" cy="5" rx="9" ry="3"/>'
        '<path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/>'
        '<path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>'
    ),
    IconName.PAPERCLIP: (
        '<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/>'
    ),
    IconName.FOLDER: (
        '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>'
    ),
}

_PIXMAP_CACHE: Dict[Tuple[str, str, int], QPixmap] = {}


def clear_icon_cache() -> None:
    """Clear rendered SVG pixmap cache."""
    _PIXMAP_CACHE.clear()


def _render_svg_pixmap(name: str, color: str, size: int) -> QPixmap:
    key = (str(name), color, int(size))
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached

    body = _SVG_PATHS.get(name, _SVG_PATHS[IconName.INFO])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    _PIXMAP_CACHE[key] = pixmap
    return pixmap


def get_pixmap(name: IconName | str, color: str = "#94A3B8", size: int = 18) -> QPixmap:
    """Return a crisp vector QPixmap for the requested icon."""
    icon_key = name.value if isinstance(name, IconName) else str(name)
    return _render_svg_pixmap(icon_key, color, size)


def get_icon(name: IconName | str, color: str = "#94A3B8", size: int = 18) -> QIcon:
    """Return a QIcon rendered from inline SVG."""
    return QIcon(get_pixmap(name, color=color, size=size))
