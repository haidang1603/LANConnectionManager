"""Application constants including UI themes and enums."""
from enum import Enum, auto


class DeviceStatus(Enum):
    """Device connection status."""
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    UNKNOWN = "UNKNOWN"


class ConnectionState(Enum):
    """Connection state."""
    ESTABLISHED = "ESTABLISHED"
    LISTEN = "LISTEN"
    TIME_WAIT = "TIME_WAIT"
    CLOSE_WAIT = "CLOSE_WAIT"
    CLOSED = "CLOSED"
    SYN_SENT = "SYN_SENT"
    SYN_RECEIVED = "SYN_RECEIVED"
    FIN_WAIT_1 = "FIN_WAIT_1"
    FIN_WAIT_2 = "FIN_WAIT_2"
    LAST_ACK = "LAST_ACK"
    NONE = "NONE"


class Protocol(Enum):
    """Network protocol."""
    TCP = "TCP"
    UDP = "UDP"


class LogLevel(Enum):
    """Log levels."""
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class TransferStatus(Enum):
    """File transfer status."""
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ServerStatus(Enum):
    """Server status."""
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    ERROR = "ERROR"


# Navigation items
NAV_ITEMS = [
    ("dashboard", "Dashboard", "🏠"),
    ("devices", "Devices", "💻"),
    ("connections", "Connections", "🔗"),
    ("monitor", "Monitor", "📊"),
    ("logs", "Logs", "📋"),
    ("settings", "Settings", "⚙️"),
]


# ─── Dark Theme ──────────────────────────────────────────────────────
DARK_THEME = """
QMainWindow, QWidget {
    background-color: #0f1419;
    color: #e6edf3;
    font-family: 'Segoe UI', 'Inter', sans-serif;
    font-size: 13px;
}

/* Sidebar */
#sidebar {
    background-color: #161b22;
    border-right: 1px solid #30363d;
    min-width: 220px;
    max-width: 220px;
}

#sidebar_title {
    color: #58a6ff;
    font-size: 16px;
    font-weight: bold;
    padding: 20px 16px 10px 16px;
}

#sidebar_subtitle {
    color: #8b949e;
    font-size: 11px;
    padding: 0px 16px 20px 16px;
}

QPushButton#nav_button {
    background-color: transparent;
    color: #c9d1d9;
    text-align: left;
    padding: 12px 20px;
    border: none;
    border-radius: 8px;
    margin: 2px 8px;
    font-size: 13px;
}

QPushButton#nav_button:hover {
    background-color: #21262d;
    color: #f0f6fc;
}

QPushButton#nav_button[active="true"] {
    background-color: #1f6feb;
    color: #ffffff;
    font-weight: bold;
}

/* Content Area */
#content_area {
    background-color: #0d1117;
}

/* Page Title */
#page_title {
    font-size: 22px;
    font-weight: bold;
    color: #f0f6fc;
    padding: 20px 24px 8px 24px;
}

#page_subtitle {
    font-size: 13px;
    color: #8b949e;
    padding: 0px 24px 16px 24px;
}

/* Cards */
QFrame#card {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 12px;
    padding: 16px;
}

QFrame#card:hover {
    border-color: #58a6ff;
}

QFrame#stat_card {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 12px;
    padding: 20px;
}

QLabel#card_title {
    color: #8b949e;
    font-size: 12px;
    font-weight: bold;
    text-transform: uppercase;
}

QLabel#card_value {
    color: #f0f6fc;
    font-size: 28px;
    font-weight: bold;
}

QLabel#card_value_small {
    color: #f0f6fc;
    font-size: 18px;
    font-weight: bold;
}

QLabel#card_icon {
    font-size: 24px;
}

/* Status indicators */
QLabel#status_online {
    color: #3fb950;
    font-weight: bold;
}

QLabel#status_offline {
    color: #f85149;
    font-weight: bold;
}

/* Tables */
QTableWidget {
    background-color: #0d1117;
    alternate-background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 8px;
    gridline-color: #21262d;
    color: #e6edf3;
    selection-background-color: #1f6feb;
    selection-color: #ffffff;
}

QTableWidget::item {
    padding: 8px 12px;
    border-bottom: 1px solid #21262d;
}

QHeaderView::section {
    background-color: #161b22;
    color: #8b949e;
    font-weight: bold;
    font-size: 12px;
    padding: 10px 12px;
    border: none;
    border-bottom: 2px solid #30363d;
    text-transform: uppercase;
}

/* Buttons */
QPushButton {
    background-color: #238636;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 8px 20px;
    font-weight: bold;
    font-size: 13px;
}

QPushButton:hover {
    background-color: #2ea043;
}

QPushButton:pressed {
    background-color: #1a7f37;
}

QPushButton:disabled {
    background-color: #21262d;
    color: #484f58;
}

QPushButton#danger_button {
    background-color: #da3633;
}

QPushButton#danger_button:hover {
    background-color: #f85149;
}

QPushButton#secondary_button {
    background-color: #21262d;
    border: 1px solid #30363d;
    color: #c9d1d9;
}

QPushButton#secondary_button:hover {
    background-color: #30363d;
    border-color: #8b949e;
}

QPushButton#icon_button {
    background-color: transparent;
    border: none;
    padding: 6px;
    border-radius: 6px;
}

QPushButton#icon_button:hover {
    background-color: #21262d;
}

/* Input fields */
QLineEdit, QSpinBox, QComboBox {
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 8px;
    padding: 8px 12px;
    color: #e6edf3;
    font-size: 13px;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #58a6ff;
    outline: none;
}

QComboBox::drop-down {
    border: none;
    padding-right: 8px;
}

QComboBox QAbstractItemView {
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 8px;
    color: #e6edf3;
    selection-background-color: #1f6feb;
}

/* Progress Bar */
QProgressBar {
    background-color: #21262d;
    border: none;
    border-radius: 6px;
    height: 8px;
    text-align: center;
    color: transparent;
}

QProgressBar::chunk {
    background-color: #58a6ff;
    border-radius: 6px;
}

/* Scroll bars */
QScrollBar:vertical {
    background-color: #0d1117;
    width: 10px;
    border: none;
}

QScrollBar::handle:vertical {
    background-color: #30363d;
    border-radius: 5px;
    min-height: 30px;
}

QScrollBar::handle:vertical:hover {
    background-color: #484f58;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    background-color: #0d1117;
    height: 10px;
    border: none;
}

QScrollBar::handle:horizontal {
    background-color: #30363d;
    border-radius: 5px;
    min-width: 30px;
}

QScrollBar::handle:horizontal:hover {
    background-color: #484f58;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

/* Tab Widget */
QTabWidget::pane {
    border: 1px solid #30363d;
    border-radius: 8px;
    background-color: #0d1117;
}

QTabBar::tab {
    background-color: #161b22;
    color: #8b949e;
    padding: 10px 20px;
    border: 1px solid #30363d;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    margin-right: 2px;
    font-weight: bold;
}

QTabBar::tab:selected {
    background-color: #0d1117;
    color: #58a6ff;
    border-bottom: 2px solid #58a6ff;
}

QTabBar::tab:hover {
    color: #f0f6fc;
    background-color: #21262d;
}

/* Text areas */
QTextEdit, QPlainTextEdit {
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 8px;
    padding: 8px;
    color: #e6edf3;
    font-family: 'Consolas', 'Cascadia Code', monospace;
    font-size: 13px;
}

/* Group box */
QGroupBox {
    border: 1px solid #30363d;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 20px;
    color: #8b949e;
    font-weight: bold;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 4px 12px;
    color: #8b949e;
}

/* Tooltips */
QToolTip {
    background-color: #1c2128;
    color: #e6edf3;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 12px;
}

/* Status bar */
QStatusBar {
    background-color: #161b22;
    border-top: 1px solid #30363d;
    color: #8b949e;
    font-size: 12px;
    padding: 4px;
}

/* Splitter */
QSplitter::handle {
    background-color: #30363d;
    width: 1px;
}

/* Chat message styles */
QFrame#chat_message_sent {
    background-color: #1f6feb;
    border-radius: 12px;
    padding: 8px 14px;
}

QFrame#chat_message_received {
    background-color: #21262d;
    border-radius: 12px;
    padding: 8px 14px;
}

QLabel#chat_username {
    color: #58a6ff;
    font-weight: bold;
    font-size: 11px;
}

QLabel#chat_time {
    color: #484f58;
    font-size: 10px;
}

/* Toast notification */
QFrame#toast {
    background-color: #1c2128;
    border: 1px solid #30363d;
    border-radius: 10px;
    padding: 12px 20px;
}

QFrame#toast_success {
    border-left: 4px solid #3fb950;
}

QFrame#toast_error {
    border-left: 4px solid #f85149;
}

QFrame#toast_warning {
    border-left: 4px solid #d29922;
}

QFrame#toast_info {
    border-left: 4px solid #58a6ff;
}

/* Log level colors */
QLabel#log_debug { color: #8b949e; }
QLabel#log_info { color: #58a6ff; }
QLabel#log_warning { color: #d29922; }
QLabel#log_error { color: #f85149; }
"""

# ─── Light Theme ─────────────────────────────────────────────────────
LIGHT_THEME = """
QMainWindow, QWidget {
    background-color: #ffffff;
    color: #24292f;
    font-family: 'Segoe UI', 'Inter', sans-serif;
    font-size: 13px;
}

#sidebar {
    background-color: #f6f8fa;
    border-right: 1px solid #d0d7de;
    min-width: 220px;
    max-width: 220px;
}

#sidebar_title {
    color: #0969da;
    font-size: 16px;
    font-weight: bold;
    padding: 20px 16px 10px 16px;
}

#sidebar_subtitle {
    color: #57606a;
    font-size: 11px;
    padding: 0px 16px 20px 16px;
}

QPushButton#nav_button {
    background-color: transparent;
    color: #24292f;
    text-align: left;
    padding: 12px 20px;
    border: none;
    border-radius: 8px;
    margin: 2px 8px;
    font-size: 13px;
}

QPushButton#nav_button:hover {
    background-color: #eaeef2;
    color: #24292f;
}

QPushButton#nav_button[active="true"] {
    background-color: #0969da;
    color: #ffffff;
    font-weight: bold;
}

#content_area {
    background-color: #ffffff;
}

#page_title {
    font-size: 22px;
    font-weight: bold;
    color: #24292f;
    padding: 20px 24px 8px 24px;
}

#page_subtitle {
    font-size: 13px;
    color: #57606a;
    padding: 0px 24px 16px 24px;
}

QFrame#card {
    background-color: #f6f8fa;
    border: 1px solid #d0d7de;
    border-radius: 12px;
    padding: 16px;
}

QFrame#card:hover {
    border-color: #0969da;
}

QFrame#stat_card {
    background-color: #f6f8fa;
    border: 1px solid #d0d7de;
    border-radius: 12px;
    padding: 20px;
}

QLabel#card_title {
    color: #57606a;
    font-size: 12px;
    font-weight: bold;
}

QLabel#card_value {
    color: #24292f;
    font-size: 28px;
    font-weight: bold;
}

QLabel#card_value_small {
    color: #24292f;
    font-size: 18px;
    font-weight: bold;
}

QLabel#status_online { color: #1a7f37; font-weight: bold; }
QLabel#status_offline { color: #cf222e; font-weight: bold; }

QTableWidget {
    background-color: #ffffff;
    alternate-background-color: #f6f8fa;
    border: 1px solid #d0d7de;
    border-radius: 8px;
    gridline-color: #eaeef2;
    color: #24292f;
    selection-background-color: #0969da;
    selection-color: #ffffff;
}

QTableWidget::item {
    padding: 8px 12px;
    border-bottom: 1px solid #eaeef2;
}

QHeaderView::section {
    background-color: #f6f8fa;
    color: #57606a;
    font-weight: bold;
    font-size: 12px;
    padding: 10px 12px;
    border: none;
    border-bottom: 2px solid #d0d7de;
}

QPushButton {
    background-color: #2da44e;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 8px 20px;
    font-weight: bold;
    font-size: 13px;
}

QPushButton:hover { background-color: #2c974b; }
QPushButton:pressed { background-color: #1a7f37; }
QPushButton:disabled { background-color: #eaeef2; color: #8c959f; }

QPushButton#danger_button { background-color: #cf222e; }
QPushButton#danger_button:hover { background-color: #a40e26; }

QPushButton#secondary_button {
    background-color: #f6f8fa;
    border: 1px solid #d0d7de;
    color: #24292f;
}

QPushButton#secondary_button:hover {
    background-color: #eaeef2;
    border-color: #8c959f;
}

QPushButton#icon_button {
    background-color: transparent;
    border: none;
    padding: 6px;
    border-radius: 6px;
}

QPushButton#icon_button:hover { background-color: #eaeef2; }

QLineEdit, QSpinBox, QComboBox {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 8px;
    padding: 8px 12px;
    color: #24292f;
    font-size: 13px;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: #0969da;
}

QComboBox::drop-down { border: none; padding-right: 8px; }

QComboBox QAbstractItemView {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 8px;
    color: #24292f;
    selection-background-color: #0969da;
}

QProgressBar {
    background-color: #eaeef2;
    border: none;
    border-radius: 6px;
    height: 8px;
    text-align: center;
    color: transparent;
}

QProgressBar::chunk { background-color: #0969da; border-radius: 6px; }

QScrollBar:vertical {
    background-color: #ffffff;
    width: 10px;
    border: none;
}

QScrollBar::handle:vertical {
    background-color: #d0d7de;
    border-radius: 5px;
    min-height: 30px;
}

QScrollBar::handle:vertical:hover { background-color: #8c959f; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }

QScrollBar:horizontal {
    background-color: #ffffff;
    height: 10px;
    border: none;
}

QScrollBar::handle:horizontal {
    background-color: #d0d7de;
    border-radius: 5px;
    min-width: 30px;
}

QScrollBar::handle:horizontal:hover { background-color: #8c959f; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }

QTabWidget::pane {
    border: 1px solid #d0d7de;
    border-radius: 8px;
    background-color: #ffffff;
}

QTabBar::tab {
    background-color: #f6f8fa;
    color: #57606a;
    padding: 10px 20px;
    border: 1px solid #d0d7de;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    margin-right: 2px;
    font-weight: bold;
}

QTabBar::tab:selected {
    background-color: #ffffff;
    color: #0969da;
    border-bottom: 2px solid #0969da;
}

QTabBar::tab:hover { color: #24292f; background-color: #eaeef2; }

QTextEdit, QPlainTextEdit {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 8px;
    padding: 8px;
    color: #24292f;
    font-family: 'Consolas', 'Cascadia Code', monospace;
    font-size: 13px;
}

QGroupBox {
    border: 1px solid #d0d7de;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 20px;
    color: #57606a;
    font-weight: bold;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 4px 12px;
}

QToolTip {
    background-color: #ffffff;
    color: #24292f;
    border: 1px solid #d0d7de;
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 12px;
}

QStatusBar {
    background-color: #f6f8fa;
    border-top: 1px solid #d0d7de;
    color: #57606a;
    font-size: 12px;
    padding: 4px;
}

QSplitter::handle { background-color: #d0d7de; width: 1px; }

QFrame#chat_message_sent {
    background-color: #ddf4ff;
    border-radius: 12px;
    padding: 8px 14px;
}

QFrame#chat_message_received {
    background-color: #f6f8fa;
    border-radius: 12px;
    padding: 8px 14px;
}

QLabel#chat_username { color: #0969da; font-weight: bold; font-size: 11px; }
QLabel#chat_time { color: #8c959f; font-size: 10px; }

QFrame#toast {
    background-color: #ffffff;
    border: 1px solid #d0d7de;
    border-radius: 10px;
    padding: 12px 20px;
}

QFrame#toast_success { border-left: 4px solid #2da44e; }
QFrame#toast_error { border-left: 4px solid #cf222e; }
QFrame#toast_warning { border-left: 4px solid #bf8700; }
QFrame#toast_info { border-left: 4px solid #0969da; }

QLabel#log_debug { color: #8c959f; }
QLabel#log_info { color: #0969da; }
QLabel#log_warning { color: #bf8700; }
QLabel#log_error { color: #cf222e; }
"""
