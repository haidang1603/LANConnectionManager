"""Centralized ThemeManager with QSS compilation, persistence, and hot-reload signals."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QApplication, QWidget

from ui.themes.tokens import RADIUS, TYPOGRAPHY, ThemeTokens, get_tokens


def compile_stylesheet(tokens: ThemeTokens) -> str:
    """Compile a single clean QSS stylesheet from ThemeTokens."""
    r_sm = RADIUS["sm"]
    r_md = RADIUS["md"]
    r_lg = RADIUS["lg"]
    r_xl = RADIUS["xl"]
    font_family = TYPOGRAPHY["font_family"]
    mono_family = TYPOGRAPHY["mono_family"]

    return f"""
/* ─── Global Base ─── */
QMainWindow, QDialog {{
    background-color: {tokens.background};
    color: {tokens.text_primary};
    font-family: {font_family};
    font-size: 13px;
}}

QWidget#centralContainer, QStackedWidget#pageStack {{
    background-color: {tokens.background};
    color: {tokens.text_primary};
}}

QScrollArea, QScrollArea > QWidget > QWidget {{
    background-color: transparent;
    border: none;
}}

QLabel {{
    color: {tokens.text_primary};
    background-color: transparent;
}}

QLabel[role="muted"], QLabel#pageSubtitle, QLabel#breadcrumbLabel {{
    color: {tokens.text_secondary};
}}

QLabel[role="mono"] {{
    font-family: {mono_family};
}}

QLabel#pageTitle {{
    color: {tokens.text_primary};
    font-size: 20px;
    font-weight: 700;
}}

QLabel#sectionTitle {{
    color: {tokens.text_primary};
    font-size: 15px;
    font-weight: 600;
}}

/* ─── Sidebar ─── */
QFrame#sidebar {{
    background-color: {tokens.sidebar};
    border-right: 1px solid {tokens.border};
}}

QFrame#sidebarHeader {{
    background-color: {tokens.sidebar};
    border-bottom: 1px solid {tokens.border_subtle};
}}

QLabel#sidebarBrandTitle {{
    color: {tokens.text_primary};
    font-size: 14px;
    font-weight: 700;
}}

QLabel#sidebarBrandSub, QLabel#sidebarSectionLabel {{
    color: {tokens.text_muted};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.6px;
}}

QFrame#sidebarFooter {{
    background-color: {tokens.sidebar};
    border-top: 1px solid {tokens.border_subtle};
}}

QPushButton#navItem {{
    background-color: transparent;
    color: {tokens.text_secondary};
    border: 1px solid transparent;
    border-radius: {r_md}px;
    padding: 9px 12px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
}}

QPushButton#navItem:hover {{
    background-color: {tokens.hover_surface};
    color: {tokens.text_primary};
}}

QPushButton#navItem:checked, QPushButton#navItem[active="true"] {{
    background-color: {tokens.selected_surface};
    color: {tokens.primary};
    border: 1px solid {tokens.primary_subtle};
    font-weight: 600;
}}

QPushButton#sidebarToggleBtn {{
    background-color: {tokens.elevated_surface};
    color: {tokens.text_secondary};
    border: 1px solid {tokens.border};
    border-radius: {r_sm}px;
    padding: 4px;
}}

QPushButton#sidebarToggleBtn:hover {{
    color: {tokens.text_primary};
    border-color: {tokens.primary};
}}

/* ─── Header ─── */
QFrame#appHeader {{
    background-color: {tokens.surface};
    border-bottom: 1px solid {tokens.border};
}}

QFrame#netPill, QFrame#userPill {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_md}px;
}}

QLabel#netInfoLabel, QLabel#userPillLabel {{
    color: {tokens.text_secondary};
    font-size: 12px;
    font-weight: 500;
}}

/* ─── Cards & Panels ─── */
QFrame#card, QFrame#statCard, QFrame#progressCard, QFrame#stateCard, QFrame#toolbarCard {{
    background-color: {tokens.surface};
    border: 1px solid {tokens.border};
    border-radius: {r_xl}px;
}}

QFrame#elevatedCard {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_lg}px;
}}

QFrame#statCard:hover {{
    border-color: {tokens.primary};
}}

QLabel#statTitle {{
    color: {tokens.text_secondary};
    font-size: 12px;
    font-weight: 600;
}}

QLabel#statValue {{
    color: {tokens.text_primary};
    font-size: 26px;
    font-weight: 700;
}}

QLabel#statSubtitle {{
    color: {tokens.text_muted};
    font-size: 11px;
}}

/* ─── Status Badges ─── */
QLabel#statusBadge {{
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}}

QLabel#statusBadge[variant="success"] {{
    background-color: {tokens.success_subtle};
    color: {tokens.success};
    border: 1px solid {tokens.success};
}}

QLabel#statusBadge[variant="warning"] {{
    background-color: {tokens.warning_subtle};
    color: {tokens.warning};
    border: 1px solid {tokens.warning};
}}

QLabel#statusBadge[variant="danger"] {{
    background-color: {tokens.danger_subtle};
    color: {tokens.danger};
    border: 1px solid {tokens.danger};
}}

QLabel#statusBadge[variant="info"] {{
    background-color: {tokens.info_subtle};
    color: {tokens.info};
    border: 1px solid {tokens.info};
}}

QLabel#statusBadge[variant="primary"] {{
    background-color: {tokens.primary_subtle};
    color: {tokens.primary};
    border: 1px solid {tokens.primary};
}}

QLabel#statusBadge[variant="neutral"] {{
    background-color: {tokens.elevated_surface};
    color: {tokens.text_secondary};
    border: 1px solid {tokens.border};
}}

/* ─── Buttons ─── */
QPushButton {{
    background-color: {tokens.elevated_surface};
    color: {tokens.text_primary};
    border: 1px solid {tokens.border};
    border-radius: {r_md}px;
    padding: 7px 14px;
    font-size: 13px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {tokens.hover_surface};
    border-color: {tokens.primary};
}}

QPushButton:pressed {{
    background-color: {tokens.selected_surface};
}}

QPushButton:disabled {{
    opacity: 0.45;
    color: {tokens.text_muted};
}}

QPushButton[variant="primary"], QPushButton#primaryBtn {{
    background-color: {tokens.primary};
    color: {tokens.text_on_primary};
    border: 1px solid {tokens.primary};
    font-weight: 600;
}}

QPushButton[variant="primary"]:hover, QPushButton#primaryBtn:hover {{
    background-color: {tokens.primary_hover};
    border-color: {tokens.primary_hover};
}}

QPushButton[variant="primary"]:pressed, QPushButton#primaryBtn:pressed {{
    background-color: {tokens.primary_pressed};
}}

QPushButton[variant="danger"], QPushButton#dangerBtn {{
    background-color: {tokens.danger_subtle};
    color: {tokens.danger};
    border: 1px solid {tokens.danger};
    font-weight: 600;
}}

QPushButton[variant="danger"]:hover, QPushButton#dangerBtn:hover {{
    background-color: {tokens.danger};
    color: {tokens.text_on_primary};
}}

QPushButton[variant="success"], QPushButton#successBtn {{
    background-color: {tokens.success_subtle};
    color: {tokens.success};
    border: 1px solid {tokens.success};
    font-weight: 600;
}}

QPushButton[variant="success"]:hover, QPushButton#successBtn:hover {{
    background-color: {tokens.success};
    color: {tokens.text_on_primary};
}}

QPushButton[variant="ghost"], QPushButton#iconBtn {{
    background-color: transparent;
    color: {tokens.text_secondary};
    border: 1px solid transparent;
}}

QPushButton[variant="ghost"]:hover, QPushButton#iconBtn:hover {{
    background-color: {tokens.hover_surface};
    color: {tokens.text_primary};
    border-color: {tokens.border};
}}

/* ─── Inputs & Combos ─── */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {tokens.input_bg};
    color: {tokens.text_primary};
    border: 1px solid {tokens.border};
    border-radius: {r_md}px;
    padding: 7px 11px;
    selection-background-color: {tokens.primary};
    selection-color: {tokens.text_on_primary};
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{
    border: 1px solid {tokens.primary};
}}

QFrame#searchBar {{
    background-color: {tokens.input_bg};
    border: 1px solid {tokens.border};
    border-radius: {r_md}px;
}}

QFrame#searchBar QLineEdit {{
    background-color: transparent;
    border: none;
    padding: 6px 4px;
}}

QComboBox {{
    background-color: {tokens.input_bg};
    color: {tokens.text_primary};
    border: 1px solid {tokens.border};
    border-radius: {r_md}px;
    padding: 7px 12px;
    min-height: 20px;
}}

QComboBox:hover, QComboBox:focus {{
    border-color: {tokens.primary};
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {tokens.surface};
    color: {tokens.text_primary};
    border: 1px solid {tokens.border};
    selection-background-color: {tokens.selected_surface};
    selection-color: {tokens.primary};
    outline: none;
}}

/* ─── Tables ─── */
QTableWidget, QTableView {{
    background-color: {tokens.surface};
    alternate-background-color: {tokens.elevated_surface};
    color: {tokens.text_primary};
    gridline-color: {tokens.border_subtle};
    border: 1px solid {tokens.border};
    border-radius: {r_lg}px;
    selection-background-color: {tokens.selected_surface};
    selection-color: {tokens.text_primary};
    outline: none;
}}

QTableWidget::item, QTableView::item {{
    padding: 8px 10px;
    border-bottom: 1px solid {tokens.border_subtle};
}}

QTableWidget::item:selected, QTableView::item:selected {{
    background-color: {tokens.selected_surface};
    color: {tokens.text_primary};
}}

QHeaderView::section {{
    background-color: {tokens.elevated_surface};
    color: {tokens.text_secondary};
    border: none;
    border-bottom: 1px solid {tokens.border};
    border-right: 1px solid {tokens.border_subtle};
    padding: 9px 10px;
    font-size: 12px;
    font-weight: 600;
}}

/* ─── Tabs ─── */
QTabWidget::pane {{
    background-color: {tokens.surface};
    border: 1px solid {tokens.border};
    border-radius: {r_lg}px;
    top: -1px;
}}

QTabBar::tab {{
    background-color: transparent;
    color: {tokens.text_secondary};
    border: 1px solid transparent;
    border-bottom: 2px solid transparent;
    padding: 9px 16px;
    font-weight: 500;
}}

QTabBar::tab:hover {{
    color: {tokens.text_primary};
    background-color: {tokens.hover_surface};
    border-top-left-radius: {r_sm}px;
    border-top-right-radius: {r_sm}px;
}}

QTabBar::tab:selected {{
    color: {tokens.primary};
    border-bottom: 2px solid {tokens.primary};
    font-weight: 600;
}}

/* ─── GroupBox & ProgressBar ─── */
QGroupBox {{
    background-color: {tokens.surface};
    border: 1px solid {tokens.border};
    border-radius: {r_lg}px;
    margin-top: 14px;
    padding-top: 12px;
    font-weight: 600;
    color: {tokens.text_primary};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 6px;
    color: {tokens.text_secondary};
}}

QProgressBar {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_sm}px;
    text-align: center;
    color: {tokens.text_primary};
    min-height: 16px;
}}

QProgressBar::chunk {{
    background-color: {tokens.primary};
    border-radius: {r_sm - 2}px;
}}

/* ─── CheckBox ─── */
QCheckBox {{
    color: {tokens.text_primary};
    spacing: 8px;
}}

/* ─── Scrollbars ─── */
QScrollBar:vertical {{
    background-color: {tokens.scrollbar_track};
    width: 8px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background-color: {tokens.scrollbar_thumb};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background-color: {tokens.scrollbar_track};
    height: 8px;
    margin: 0px;
}}

QScrollBar::handle:horizontal {{
    background-color: {tokens.scrollbar_thumb};
    border-radius: 4px;
    min-width: 28px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ─── Toast Notification ─── */
QFrame#notificationToast {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_lg}px;
}}

QFrame#notificationToast[variant="success"] {{
    border-left: 4px solid {tokens.success};
}}

QFrame#notificationToast[variant="warning"] {{
    border-left: 4px solid {tokens.warning};
}}

QFrame#notificationToast[variant="danger"] {{
    border-left: 4px solid {tokens.danger};
}}

QFrame#notificationToast[variant="info"] {{
    border-left: 4px solid {tokens.info};
}}

/* ─── Chat Bubbles ─── */
QFrame#chatBubbleOwn {{
    background-color: {tokens.primary_subtle};
    border: 1px solid {tokens.primary};
    border-radius: {r_lg}px;
}}

QFrame#chatBubblePeer {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_lg}px;
}}

/* ─── Segmented Navigation Bar ─── */
QFrame#segmentedNav {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_lg}px;
}}

QPushButton#segmentedNavBtn {{
    background-color: transparent;
    color: {tokens.text_secondary};
    border: 1px solid transparent;
    border-radius: {r_md}px;
    padding: 8px 16px;
    font-size: 13px;
    font-weight: 500;
}}

QPushButton#segmentedNavBtn:hover {{
    background-color: {tokens.hover_surface};
    color: {tokens.text_primary};
    border: 1px solid {tokens.border};
}}

QPushButton#segmentedNavBtn:pressed {{
    background-color: {tokens.selected_surface};
}}

QPushButton#segmentedNavBtn:checked {{
    background-color: {tokens.surface};
    color: {tokens.primary};
    border: 1px solid {tokens.primary};
    font-weight: 600;
}}

QPushButton#segmentedNavBtn:disabled {{
    background-color: transparent;
    color: {tokens.text_muted};
    border: 1px solid transparent;
}}

/* ─── Banners & Chips ─── */
QFrame#warningBanner, QLabel#warningBanner {{
    background-color: {tokens.danger_subtle};
    color: {tokens.danger};
    border: 1px solid {tokens.danger};
    border-radius: {r_md}px;
    padding: 8px 12px;
    font-weight: 600;
}}

QFrame#sessionStrip {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_md}px;
}}

QFrame#localIpChip {{
    background-color: {tokens.elevated_surface};
    border: 1px solid {tokens.border};
    border-radius: {r_md}px;
}}

QLabel#localIpChipLabel {{
    color: {tokens.text_secondary};
    font-family: {mono_family};
    font-size: 12px;
    font-weight: 600;
}}

/* ─── ToolTip ─── */
QToolTip {{
    background-color: {tokens.elevated_surface};
    color: {tokens.text_primary};
    border: 1px solid {tokens.border};
    border-radius: {r_sm}px;
    padding: 5px 8px;
}}
"""


class ThemeManager(QObject):
    """Manages active Light/Dark theme, QSS hot-reload, and persistence."""

    theme_changed = Signal(str)

    def __init__(self, initial_theme: Optional[str] = None, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._settings = QSettings("LANConnectionManager", "DesktopApp")
        if initial_theme is None:
            saved = self._settings.value("ui/theme", "dark")
            initial_theme = str(saved) if saved else "dark"
        self._current_theme: str = self._normalize(initial_theme)

    @staticmethod
    def _normalize(theme_name: str) -> str:
        return "light" if (theme_name or "").strip().lower() == "light" else "dark"

    @property
    def current_theme(self) -> str:
        return self._current_theme

    @property
    def tokens(self) -> ThemeTokens:
        return get_tokens(self._current_theme)

    def set_theme(self, theme_name: str, target: Optional[QWidget | QApplication] = None) -> str:
        """Apply theme, persist to QSettings, and emit theme_changed."""
        normalized = self._normalize(theme_name)
        self._current_theme = normalized
        self._settings.setValue("ui/theme", normalized)

        qss = compile_stylesheet(self.tokens)
        app = QApplication.instance()
        if target is not None:
            target.setStyleSheet(qss)
        elif app is not None:
            app.setStyleSheet(qss)

        self.theme_changed.emit(normalized)
        return normalized

    def toggle_theme(self, target: Optional[QWidget | QApplication] = None) -> str:
        """Toggle between dark and light themes."""
        next_theme = "light" if self._current_theme == "dark" else "dark"
        return self.set_theme(next_theme, target=target)

    def apply_to(self, target: QWidget | QApplication) -> None:
        """Apply the current theme stylesheet to a widget or QApplication."""
        target.setStyleSheet(compile_stylesheet(self.tokens))

    @staticmethod
    def repolish(widget: QWidget) -> None:
        """Force Qt to re-evaluate dynamic property QSS rules on a widget."""
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()


_DEFAULT_MANAGER: Optional[ThemeManager] = None


def get_theme_manager(initial_theme: Optional[str] = None) -> ThemeManager:
    """Return the shared ThemeManager singleton."""
    global _DEFAULT_MANAGER
    if _DEFAULT_MANAGER is None:
        _DEFAULT_MANAGER = ThemeManager(initial_theme=initial_theme)
    elif initial_theme is not None and initial_theme.strip().lower() in ("light", "dark"):
        _DEFAULT_MANAGER._current_theme = ThemeManager._normalize(initial_theme)
    return _DEFAULT_MANAGER
