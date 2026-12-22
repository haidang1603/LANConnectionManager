"""Professional UI Components and Design System for LAN Connection Manager (Phase 05).

Provides 17 theme-aware reusable components built on ui.themes tokens and SVG icons:
- AppSidebar, PageHeader (SectionHeader), StatCard, StatusBadge, SearchBar, FilterBar,
  ModernButton, ModernLineEdit, ModernComboBox, ModernTable (DataTable), ProgressCard,
  EmptyState (EmptyStateWidget), LoadingState, ErrorState, ConfirmationDialog (ConfirmDialog),
  NotificationToast.
"""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ui.themes import IconName, ThemeManager, get_icon, get_pixmap, get_theme_manager


# Legacy color constants preserved for backwards compatibility
COLOR_ONLINE = "#22C55E"
COLOR_OFFLINE = "#64748B"
COLOR_WARNING = "#F59E0B"
COLOR_DANGER = "#EF4444"
COLOR_CYAN = "#3B82F6"
COLOR_ACCENT = "#3B82F6"
COLOR_PURPLE = "#8B5CF6"


def _apply_variant(widget: QWidget, prop_name: str, value: str | bool) -> None:
    """Update a dynamic Qt property and force QSS re-evaluation."""
    widget.setProperty(prop_name, value)
    ThemeManager.repolish(widget)


class StatusBadge(QFrame):
    """Pill badge with colored status dot for connection, member, and protocol states."""

    PRESETS = {
        "ONLINE": "success",
        "ACTIVE": "success",
        "RUNNING": "success",
        "ESTABLISHED": "success",
        "CONNECTED": "success",
        "OK": "success",
        "HEALTHY": "success",
        "OFFLINE": "neutral",
        "STOPPED": "neutral",
        "GUEST": "neutral",
        "IDLE": "neutral",
        "BLOCKED": "danger",
        "CLOSE_WAIT": "danger",
        "ERROR": "danger",
        "CRITICAL": "danger",
        "FAILED": "danger",
        "MUTED": "warning",
        "RESTRICTED": "warning",
        "TIME_WAIT": "warning",
        "WARNING": "warning",
        "STALE": "warning",
        "LISTEN": "info",
        "TCP": "info",
        "IPV4": "info",
        "MEMBER": "info",
        "UDP": "primary",
        "IPV6": "primary",
        "ADMIN": "primary",
        "DUAL-STACK": "primary",
    }

    def __init__(self, text: str, state_type: Optional[str] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("statusBadge")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(24)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 2, 10, 2)
        layout.setSpacing(6)

        self._dot = QFrame(self)
        self._dot.setFixedSize(7, 7)
        layout.addWidget(self._dot)

        self._label = QLabel(self)
        self._label.setObjectName("statusBadge")
        layout.addWidget(self._label)

        self._theme_mgr = get_theme_manager()
        self._current_text = text
        self._current_state = state_type
        self._theme_mgr.theme_changed.connect(self._refresh_colors)
        self.set_status(text, state_type)

    def _variant_color(self, variant: str) -> str:
        t = self._theme_mgr.tokens
        return {
            "success": t.success,
            "warning": t.warning,
            "danger": t.danger,
            "info": t.info,
            "primary": t.primary,
        }.get(variant, t.text_secondary)

    def _refresh_colors(self, _theme: str = "") -> None:
        self.set_status(self._current_text, self._current_state)

    def set_status(self, text: str, state_type: Optional[str] = None) -> None:
        self._current_text = text
        self._current_state = state_type
        key = (state_type or text).strip().upper()
        variant = self.PRESETS.get(key, "info")
        color = self._variant_color(variant)
        t = self._theme_mgr.tokens

        bg = {
            "success": t.success_subtle,
            "warning": t.warning_subtle,
            "danger": t.danger_subtle,
            "info": t.info_subtle,
            "primary": t.primary_subtle,
        }.get(variant, t.elevated_surface)

        self._dot.setStyleSheet(f"background-color: {color}; border-radius: 3px; border: none;")
        self._label.setText(text.upper())
        self._label.setStyleSheet(
            f"color: {color}; font-size: 11px; font-weight: 700; "
            f"letter-spacing: 0.4px; background: transparent; border: none; padding: 0px;"
        )
        self.setStyleSheet(
            f"QFrame#statusBadge {{ background-color: {bg}; "
            f"border: 1px solid {color}; border-radius: 12px; }}"
        )


class ModernButton(QPushButton):
    """Styled button supporting primary, secondary, danger, success, and ghost variants."""

    def __init__(
        self,
        text: str = "",
        variant: str = "secondary",
        icon_name: Optional[IconName | str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icon_name = icon_name
        self._variant = variant
        self._theme_mgr = get_theme_manager()
        self._theme_mgr.theme_changed.connect(self._update_icon)
        self.set_variant(variant)

    def set_variant(self, variant: str) -> None:
        self._variant = variant
        _apply_variant(self, "variant", variant)
        self._update_icon()

    def _update_icon(self, _theme: str = "") -> None:
        if self._icon_name is None:
            return
        t = self._theme_mgr.tokens
        color = t.text_on_primary if self._variant == "primary" else t.text_primary
        self.setIcon(get_icon(self._icon_name, color=color, size=16))
        self.setIconSize(QSize(16, 16))


class ModernLineEdit(QLineEdit):
    """Styled single-line input with optional validation state."""

    def __init__(self, placeholder: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        if placeholder:
            self.setPlaceholderText(placeholder)
        self.setMinimumHeight(34)

    def set_invalid(self, invalid: bool) -> None:
        _apply_variant(self, "invalid", invalid)


class ModernComboBox(QComboBox):
    """Styled dropdown selector."""

    def __init__(self, items: Optional[list[str]] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if items:
            self.addItems(items)


class StatCard(QFrame):
    """Modern statistics KPI card with top accent strip, optional SVG icon, value, and subtitle."""

    def __init__(
        self,
        title: str,
        value: str = "0",
        subtitle: str = "",
        accent_color: str = COLOR_CYAN,
        icon_name: Optional[IconName | str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("statCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(160)
        self.setMinimumHeight(112)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        # Backwards compatibility if 3rd arg is a hex color
        if subtitle and subtitle.startswith("#"):
            accent_color = subtitle
            subtitle = ""

        self._accent = accent_color
        self._icon_name = icon_name
        self._theme_mgr = get_theme_manager()

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self._top_strip = QFrame(self)
        self._top_strip.setFixedHeight(3)
        self._top_strip.setStyleSheet(
            f"background-color: {accent_color}; border-top-left-radius: 10px; border-top-right-radius: 10px;"
        )
        main_layout.addWidget(self._top_strip)

        content = QWidget(self)
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(16, 12, 16, 14)
        c_layout.setSpacing(4)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)

        self._title_lbl = QLabel(title.upper(), content)
        self._title_lbl.setObjectName("statTitle")
        title_row.addWidget(self._title_lbl, 1)

        self._icon_lbl = QLabel(content)
        self._icon_lbl.setFixedSize(22, 22)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if icon_name is not None:
            self._icon_lbl.setPixmap(get_pixmap(icon_name, color=accent_color, size=18))
        else:
            self._icon_lbl.hide()
        title_row.addWidget(self._icon_lbl)
        c_layout.addLayout(title_row)

        self._value_lbl = QLabel(value, content)
        self._value_lbl.setObjectName("statValue")
        self._value_lbl.setStyleSheet(
            f"color: {accent_color}; font-size: 26px; font-weight: 700; background: transparent;"
        )
        self._value_lbl.setMinimumHeight(34)
        self._value_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        c_layout.addWidget(self._value_lbl)

        self._sub_lbl = QLabel(subtitle, content)
        self._sub_lbl.setObjectName("statSubtitle")
        self._sub_lbl.setVisible(bool(subtitle))
        c_layout.addWidget(self._sub_lbl)

        main_layout.addWidget(content)

    def set_title(self, title: str) -> None:
        self._title_lbl.setText(title.upper())

    def set_value(self, value: str) -> None:
        self._value_lbl.setText(str(value))

    def set_subtitle(self, subtitle: str) -> None:
        if subtitle and subtitle.startswith("#"):
            return
        self._sub_lbl.setText(subtitle)
        self._sub_lbl.setVisible(bool(subtitle))


class SearchBar(QFrame):
    """Modern rounded search input with vector SVG search icon and clear button."""

    text_changed = Signal(str)

    def __init__(self, placeholder: str = "Search...", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("searchBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(36)

        self._theme_mgr = get_theme_manager()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 8, 0)
        layout.setSpacing(6)

        self._icon_label = QLabel(self)
        self._icon_label.setFixedSize(18, 18)
        self._icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._icon_label)

        self._input = QLineEdit(self)
        self._input.setPlaceholderText(placeholder)
        self._input.textChanged.connect(self._on_text_changed)
        layout.addWidget(self._input, 1)

        self._clear_btn = QPushButton(self)
        self._clear_btn.setObjectName("iconBtn")
        self._clear_btn.setProperty("variant", "ghost")
        self._clear_btn.setFixedSize(22, 22)
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setVisible(False)
        self._clear_btn.clicked.connect(self.clear)
        layout.addWidget(self._clear_btn)

        self._theme_mgr.theme_changed.connect(self._refresh_icons)
        self._refresh_icons()

    def _refresh_icons(self, _theme: str = "") -> None:
        color = self._theme_mgr.tokens.text_secondary
        self._icon_label.setPixmap(get_pixmap(IconName.SEARCH, color=color, size=15))
        self._clear_btn.setIcon(get_icon(IconName.CLOSE, color=color, size=13))
        self._clear_btn.setIconSize(QSize(13, 13))

    def _on_text_changed(self, text: str) -> None:
        self._clear_btn.setVisible(bool(text))
        self.text_changed.emit(text)

    def text(self) -> str:
        return self._input.text().strip()

    def setText(self, value: str) -> None:
        self._input.setText(value)

    def clear(self) -> None:
        self._input.clear()


class FilterBar(QFrame):
    """Toolbar card grouping search, filters, and primary/secondary actions."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("toolbarCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(12, 10, 12, 10)
        self._layout.setSpacing(10)

    def add_widget(self, widget: QWidget, stretch: int = 0) -> None:
        self._layout.addWidget(widget, stretch)

    def add_stretch(self) -> None:
        self._layout.addStretch()


class ModernTable(QTableWidget):
    """Pre-configured, theme-aware table widget for enterprise data presentation."""

    def __init__(self, headers: list[str], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setColumnCount(len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setShowGrid(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(40)
        self.setSortingEnabled(True)

        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setStretchLastSection(True)
        header.setHighlightSections(False)


# Backwards-compatible alias
DataTable = ModernTable


class ProgressCard(QFrame):
    """Card displaying an active transfer or background job with progress bar and status."""

    cancelled = Signal()

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("progressCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self._title_lbl = QLabel(title, self)
        self._title_lbl.setStyleSheet("font-weight: 600; font-size: 13px;")
        top.addWidget(self._title_lbl, 1)

        self._badge = StatusBadge("RUNNING", parent=self)
        top.addWidget(self._badge)
        layout.addLayout(top)

        self._bar = QProgressBar(self)
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        layout.addWidget(self._bar)

        bottom = QHBoxLayout()
        self._sub_lbl = QLabel(subtitle, self)
        self._sub_lbl.setProperty("role", "muted")
        bottom.addWidget(self._sub_lbl, 1)

        self._cancel_btn = ModernButton("Cancel", variant="ghost", parent=self)
        self._cancel_btn.setFixedHeight(26)
        self._cancel_btn.clicked.connect(self.cancelled.emit)
        self._cancel_btn.hide()
        bottom.addWidget(self._cancel_btn)
        layout.addLayout(bottom)

    def set_progress(self, value: int, subtitle: Optional[str] = None) -> None:
        self._bar.setValue(max(0, min(100, int(value))))
        if subtitle is not None:
            self._sub_lbl.setText(subtitle)

    def set_status(self, text: str, state_type: Optional[str] = None) -> None:
        self._badge.set_status(text, state_type)

    def set_cancellable(self, enabled: bool) -> None:
        self._cancel_btn.setVisible(enabled)


class EmptyState(QFrame):
    """Clean placeholder displayed when lists or tables contain no records."""

    def __init__(
        self,
        title: str,
        message: str,
        icon: IconName | str = IconName.DEVICES,
        action_text: Optional[str] = None,
        on_action: Optional[Callable] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("stateCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._theme_mgr = get_theme_manager()
        self._icon_name = icon if isinstance(icon, IconName) else IconName.DEVICES

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 40, 32, 40)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._icon_lbl = QLabel(self)
        self._icon_lbl.setFixedSize(44, 44)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._icon_lbl, alignment=Qt.AlignmentFlag.AlignCenter)

        self._title_lbl = QLabel(title, self)
        self._title_lbl.setObjectName("sectionTitle")
        self._title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._title_lbl)

        self._msg_lbl = QLabel(message, self)
        self._msg_lbl.setProperty("role", "muted")
        self._msg_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._msg_lbl.setWordWrap(True)
        layout.addWidget(self._msg_lbl)

        self._action_btn: Optional[ModernButton] = None
        if action_text and on_action:
            self._action_btn = ModernButton(action_text, variant="primary", parent=self)
            self._action_btn.clicked.connect(on_action)
            layout.addWidget(self._action_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self._theme_mgr.theme_changed.connect(self._refresh_icon)
        self._refresh_icon()

    def set_content(self, title: str, message: str, action_text: Optional[str] = None) -> None:
        self._title_lbl.setText(title)
        self._msg_lbl.setText(message)
        if action_text is not None and self._action_btn is not None:
            self._action_btn.setText(action_text)

    def _refresh_icon(self, _theme: str = "") -> None:
        color = self._theme_mgr.tokens.text_muted
        self._icon_lbl.setPixmap(get_pixmap(self._icon_name, color=color, size=36))


# Backwards-compatible alias
EmptyStateWidget = EmptyState


class LoadingState(QFrame):
    """Clean indeterminate progress indicator with message."""

    def __init__(self, message: str = "Loading data...", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("stateCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 36, 32, 36)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._bar = QProgressBar(self)
        self._bar.setRange(0, 0)
        self._bar.setFixedWidth(220)
        layout.addWidget(self._bar, alignment=Qt.AlignmentFlag.AlignCenter)

        self._msg_lbl = QLabel(message, self)
        self._msg_lbl.setProperty("role", "muted")
        self._msg_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._msg_lbl)

    def set_message(self, message: str) -> None:
        self._msg_lbl.setText(message)


class ErrorState(QFrame):
    """Error state panel with vector alert icon and optional Retry button."""

    retry_clicked = Signal()

    def __init__(
        self,
        title: str = "Operation Failed",
        message: str = "An unexpected error occurred.",
        on_retry: Optional[Callable] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("stateCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._theme_mgr = get_theme_manager()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 36, 32, 36)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._icon_lbl = QLabel(self)
        self._icon_lbl.setFixedSize(40, 40)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._icon_lbl, alignment=Qt.AlignmentFlag.AlignCenter)

        self._title_lbl = QLabel(title, self)
        self._title_lbl.setObjectName("sectionTitle")
        self._title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._title_lbl)

        self._msg_lbl = QLabel(message, self)
        self._msg_lbl.setProperty("role", "muted")
        self._msg_lbl.setWordWrap(True)
        self._msg_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._msg_lbl)

        self._retry_btn = ModernButton("Retry", variant="danger", icon_name=IconName.REFRESH, parent=self)
        self._retry_btn.clicked.connect(self.retry_clicked.emit)
        if on_retry is not None:
            self._retry_btn.clicked.connect(on_retry)
        layout.addWidget(self._retry_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self._theme_mgr.theme_changed.connect(self._refresh_icon)
        self._refresh_icon()

    def _refresh_icon(self, _theme: str = "") -> None:
        self._icon_lbl.setPixmap(get_pixmap(IconName.ALERT_TRIANGLE, color=self._theme_mgr.tokens.danger, size=34))

    def set_error(self, message: str, title: Optional[str] = None) -> None:
        if title is not None:
            self._title_lbl.setText(title)
        self._msg_lbl.setText(message)


class PageHeader(QWidget):
    """Page / section header with title, subtitle, and optional right-aligned action widget."""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        action_widget: Optional[QWidget] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 8)
        layout.setSpacing(12)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)

        self._title_lbl = QLabel(title, self)
        self._title_lbl.setObjectName("sectionTitle")
        text_layout.addWidget(self._title_lbl)

        self._sub_lbl = QLabel(subtitle, self)
        self._sub_lbl.setObjectName("pageSubtitle")
        self._sub_lbl.setVisible(bool(subtitle))
        text_layout.addWidget(self._sub_lbl)

        layout.addLayout(text_layout, 1)

        if action_widget is not None:
            layout.addWidget(action_widget)

    def set_text(self, title: str, subtitle: Optional[str] = None) -> None:
        self._title_lbl.setText(title)
        if subtitle is not None:
            self._sub_lbl.setText(subtitle)
            self._sub_lbl.setVisible(bool(subtitle))


# Backwards-compatible alias
SectionHeader = PageHeader


class ConfirmationDialog(QDialog):
    """Standardized theme-aware confirmation modal for destructive or administrative actions."""

    def __init__(
        self,
        title: str,
        message: str,
        confirm_label: str = "Confirm",
        danger: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setFixedWidth(430)

        theme_mgr = get_theme_manager()
        theme_mgr.apply_to(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)

        header_row = QHBoxLayout()
        header_row.setSpacing(10)
        icon_lbl = QLabel(self)
        icon_name = IconName.ALERT_TRIANGLE if danger else IconName.INFO
        icon_color = theme_mgr.tokens.danger if danger else theme_mgr.tokens.primary
        icon_lbl.setPixmap(get_pixmap(icon_name, color=icon_color, size=22))
        header_row.addWidget(icon_lbl)

        t_lbl = QLabel(title, self)
        t_lbl.setObjectName("sectionTitle")
        if danger:
            t_lbl.setStyleSheet(f"color: {theme_mgr.tokens.danger}; font-size: 16px; font-weight: 700;")
        header_row.addWidget(t_lbl, 1)
        layout.addLayout(header_row)

        m_lbl = QLabel(message, self)
        m_lbl.setProperty("role", "muted")
        m_lbl.setWordWrap(True)
        layout.addWidget(m_lbl)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        cancel_btn = ModernButton("Cancel", variant="secondary", parent=self)
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)

        confirm_btn = ModernButton(
            confirm_label,
            variant="danger" if danger else "primary",
            parent=self,
        )
        confirm_btn.clicked.connect(self.accept)
        btn_layout.addWidget(confirm_btn)

        layout.addLayout(btn_layout)


# Backwards-compatible alias
ConfirmDialog = ConfirmationDialog


class NotificationToast(QFrame):
    """Non-blocking toast notification banner with auto-dismiss."""

    closed = Signal()

    def __init__(
        self,
        message: str = "",
        variant: str = "info",
        duration_ms: int = 3500,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("notificationToast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(280)
        self.setMaximumWidth(420)

        self._theme_mgr = get_theme_manager()
        self._variant = variant

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 12, 10)
        layout.setSpacing(10)

        self._icon_lbl = QLabel(self)
        self._icon_lbl.setFixedSize(18, 18)
        layout.addWidget(self._icon_lbl)

        self._msg_lbl = QLabel(message, self)
        self._msg_lbl.setWordWrap(True)
        layout.addWidget(self._msg_lbl, 1)

        close_btn = QPushButton(self)
        close_btn.setObjectName("iconBtn")
        close_btn.setProperty("variant", "ghost")
        close_btn.setFixedSize(20, 20)
        close_btn.setIcon(get_icon(IconName.CLOSE, color=self._theme_mgr.tokens.text_secondary, size=12))
        close_btn.clicked.connect(self.dismiss)
        layout.addWidget(close_btn)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._duration_ms = duration_ms

        self.set_variant(variant)

    def set_variant(self, variant: str) -> None:
        self._variant = variant
        _apply_variant(self, "variant", variant)
        t = self._theme_mgr.tokens
        icon_map = {
            "success": (IconName.CHECK_CIRCLE, t.success),
            "warning": (IconName.ALERT_TRIANGLE, t.warning),
            "danger": (IconName.X_CIRCLE, t.danger),
            "info": (IconName.INFO, t.info),
        }
        icon_name, color = icon_map.get(variant, (IconName.INFO, t.info))
        self._icon_lbl.setPixmap(get_pixmap(icon_name, color=color, size=16))

    def show_message(self, message: str, variant: str = "info", duration_ms: int = 3500) -> None:
        self._msg_lbl.setText(message)
        self.set_variant(variant)
        self.adjustSize()
        self.show()
        self.raise_()
        if duration_ms > 0:
            self._timer.start(duration_ms)

    def dismiss(self) -> None:
        self._timer.stop()
        self.hide()
        self.closed.emit()


class AppSidebar(QFrame):
    """Collapsible navigation sidebar with SVG icons, grouped items, and smooth QPropertyAnimation."""

    nav_clicked = Signal(str)
    collapsed_changed = Signal(bool)

    EXPANDED_WIDTH = 232
    COLLAPSED_WIDTH = 68

    def __init__(
        self,
        nav_items: list[tuple[str, str]],
        groups: Optional[dict[str, list[str]]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(self.EXPANDED_WIDTH)

        self._collapsed = False
        self._active_key = ""
        self._nav_items = list(nav_items)
        self._labels: dict[str, str] = {k: lbl for k, lbl in nav_items}
        self._buttons: dict[str, QPushButton] = {}
        self._section_labels: list[tuple[str, QLabel]] = []
        self._theme_mgr = get_theme_manager()
        from app.i18n import get_language_manager
        self._lang_mgr = get_language_manager()

        self._anim = QPropertyAnimation(self, b"maximumWidth", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim_min = QPropertyAnimation(self, b"minimumWidth", self)
        self._anim_min.setDuration(180)
        self._anim_min.setEasingCurve(QEasingCurve.Type.OutCubic)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header / Brand
        brand_frame = QFrame(self)
        brand_frame.setObjectName("sidebarHeader")
        brand_layout = QHBoxLayout(brand_frame)
        brand_layout.setContentsMargins(14, 14, 12, 14)
        brand_layout.setSpacing(10)

        self._brand_icon = QLabel(brand_frame)
        self._brand_icon.setFixedSize(26, 26)
        self._brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_layout.addWidget(self._brand_icon)

        brand_text_col = QVBoxLayout()
        brand_text_col.setSpacing(1)
        self._brand_title = QLabel("LAN Manager", brand_frame)
        self._brand_title.setObjectName("sidebarBrandTitle")
        brand_text_col.addWidget(self._brand_title)
        self._brand_sub = QLabel("Dual-Stack v5.0", brand_frame)
        self._brand_sub.setObjectName("sidebarBrandSub")
        brand_text_col.addWidget(self._brand_sub)
        self._brand_text_widget = QWidget(brand_frame)
        self._brand_text_widget.setLayout(brand_text_col)
        brand_layout.addWidget(self._brand_text_widget, 1)

        self._toggle_btn = QPushButton(brand_frame)
        self._toggle_btn.setObjectName("sidebarToggleBtn")
        self._toggle_btn.setFixedSize(26, 26)
        self._toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_btn.setToolTip("Collapse sidebar")
        self._toggle_btn.clicked.connect(self.toggle_collapsed)
        brand_layout.addWidget(self._toggle_btn)

        root.addWidget(brand_frame)

        # Navigation items
        nav_container = QWidget(self)
        nav_layout = QVBoxLayout(nav_container)
        nav_layout.setContentsMargins(10, 12, 10, 12)
        nav_layout.setSpacing(4)

        default_groups = groups or {
            "CORE": ["dashboard", "devices", "topology", "alerts"],
            "OPERATIONS": ["connections", "utilities", "monitor"],
            "ADMINISTRATION": ["admin", "logs", "settings"],
        }
        grouped_keys = [k for keys in default_groups.values() for k in keys]
        remaining = [k for k, _ in nav_items if k not in grouped_keys]

        for section_name, keys in default_groups.items():
            present = [k for k in keys if k in self._labels]
            if not present:
                continue
            sec_lbl = QLabel(self._lang_mgr.tr_key(f"sidebar.section.{section_name.lower()}"), nav_container)
            sec_lbl.setObjectName("sidebarSectionLabel")
            sec_lbl.setContentsMargins(8, 8, 4, 4)
            nav_layout.addWidget(sec_lbl)
            self._section_labels.append((section_name.lower(), sec_lbl))

            for key in present:
                btn = self._create_nav_button(key, self._labels[key], nav_container)
                nav_layout.addWidget(btn)
                self._buttons[key] = btn

        for key in remaining:
            btn = self._create_nav_button(key, self._labels[key], nav_container)
            nav_layout.addWidget(btn)
            self._buttons[key] = btn

        nav_layout.addStretch()
        root.addWidget(nav_container, 1)

        # Footer
        footer = QFrame(self)
        footer.setObjectName("sidebarFooter")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(14, 10, 14, 12)
        footer_layout.setSpacing(2)

        self._host_label = QLabel("Host: Dual-Stack", footer)
        self._host_label.setProperty("role", "muted")
        self._host_label.setStyleSheet("font-size: 11px;")
        footer_layout.addWidget(self._host_label)

        root.addWidget(footer)

        self._theme_mgr.theme_changed.connect(self._refresh_icons)
        self._lang_mgr.language_changed.connect(self.retranslate)
        self._refresh_icons()
        self.retranslate()

    @staticmethod
    def _icon_for_key(key: str) -> IconName:
        mapping = {
            "dashboard": IconName.DASHBOARD,
            "admin": IconName.ADMIN,
            "devices": IconName.DEVICES,
            "topology": IconName.TOPOLOGY,
            "alerts": IconName.ALERTS,
            "connections": IconName.CONNECTIONS,
            "utilities": IconName.UTILITIES,
            "monitor": IconName.MONITOR,
            "logs": IconName.LOGS,
            "settings": IconName.SETTINGS,
        }
        return mapping.get(key, IconName.INFO)

    def _create_nav_button(self, key: str, label: str, parent: QWidget) -> QPushButton:
        btn = QPushButton(f"  {label}", parent)
        btn.setObjectName("navItem")
        btn.setCheckable(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setMinimumHeight(38)
        btn.setToolTip(label)
        btn.setIconSize(QSize(18, 18))
        btn.clicked.connect(lambda _checked=False, k=key: self.nav_clicked.emit(k))
        return btn

    def buttons(self) -> dict[str, QPushButton]:
        return self._buttons

    def host_label(self) -> QLabel:
        return self._host_label

    @property
    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_active(self, key: str) -> None:
        self._active_key = key
        for k, btn in self._buttons.items():
            is_active = k == key
            btn.setChecked(is_active)
            _apply_variant(btn, "active", is_active)
        self._refresh_icons()

    def _nav_text(self, key: str) -> str:
        t_key = f"nav.{key}"
        translated = self._lang_mgr.tr_key(t_key)
        return self._labels.get(key, key) if translated == t_key else translated

    def retranslate(self, _lang: str = "") -> None:
        self._brand_title.setText(self._lang_mgr.tr_key("sidebar.brand_title"))
        self._brand_sub.setText(self._lang_mgr.tr_key("sidebar.brand_sub"))
        if self._host_label.text().startswith(("Host:", "Máy chủ:")):
            self._host_label.setText(self._lang_mgr.tr_key("sidebar.host"))
        for sec_key, sec_lbl in self._section_labels:
            sec_lbl.setText(self._lang_mgr.tr_key(f"sidebar.section.{sec_key}"))
            sec_lbl.setVisible(not self._collapsed)
        for key, btn in self._buttons.items():
            label = self._nav_text(key)
            btn.setToolTip(label)
            btn.setText("" if self._collapsed else f"  {label}")
        self._toggle_btn.setToolTip(
            self._lang_mgr.tr_key("sidebar.expand" if self._collapsed else "sidebar.collapse")
        )

    def set_collapsed(self, collapsed: bool, animate: bool = True) -> None:
        if self._collapsed == collapsed:
            return
        self._collapsed = collapsed
        target_w = self.COLLAPSED_WIDTH if collapsed else self.EXPANDED_WIDTH

        self._brand_text_widget.setVisible(not collapsed)
        self._host_label.setVisible(not collapsed)
        for _sec_key, lbl in self._section_labels:
            lbl.setVisible(not collapsed)

        for key, btn in self._buttons.items():
            btn.setText("" if collapsed else f"  {self._nav_text(key)}")

        self._toggle_btn.setToolTip(
            self._lang_mgr.tr_key("sidebar.expand" if collapsed else "sidebar.collapse")
        )
        self._refresh_icons()

        if animate:
            current_w = self.width() or (self.EXPANDED_WIDTH if collapsed else self.COLLAPSED_WIDTH)
            self._anim.stop()
            self._anim_min.stop()
            self._anim.setStartValue(current_w)
            self._anim.setEndValue(target_w)
            self._anim_min.setStartValue(current_w)
            self._anim_min.setEndValue(target_w)
            self._anim.start()
            self._anim_min.start()
        else:
            self.setFixedWidth(target_w)

        self.collapsed_changed.emit(collapsed)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed, animate=True)

    def _refresh_icons(self, _theme: str = "") -> None:
        t = self._theme_mgr.tokens
        self._brand_icon.setPixmap(get_pixmap(IconName.NETWORK, color=t.primary, size=22))
        toggle_icon = IconName.CHEVRON_RIGHT if self._collapsed else IconName.CHEVRON_LEFT
        self._toggle_btn.setIcon(get_icon(toggle_icon, color=t.text_secondary, size=14))

        for key, btn in self._buttons.items():
            color = t.primary if key == self._active_key else t.text_secondary
            btn.setIcon(get_icon(self._icon_for_key(key), color=color, size=18))


class SegmentedNavBar(QFrame):
    """Reusable theme-aware segmented navigation bar with SVG icons and optional badge text."""

    current_changed = Signal(str)

    def __init__(
        self,
        items: list[tuple[str, str, IconName, str]],
        parent: Optional[QWidget] = None,
    ):
        """Initialize segmented navigation bar.

        Args:
            items: List of (key, label, icon_name, tooltip) tuples.
        """
        super().__init__(parent)
        self.setObjectName("segmentedNav")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._theme_mgr = get_theme_manager()
        self._items_meta: dict[str, tuple[str, IconName, str]] = {}
        self._badges: dict[str, str] = {}
        self._buttons: dict[str, QPushButton] = {}
        self._active_key: str = ""

        from PySide6.QtWidgets import QButtonGroup
        self._btn_group = QButtonGroup(self)
        self._btn_group.setExclusive(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        for key, label, icon_name, tooltip in items:
            self._items_meta[key] = (label, icon_name, tooltip)
            self._badges[key] = ""

            btn = QPushButton(f"  {label}", self)
            btn.setObjectName("segmentedNavBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tooltip or label)
            btn.setIconSize(QSize(16, 16))
            btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda checked=False, k=key: self._on_btn_clicked(k))
            self._btn_group.addButton(btn)
            self._buttons[key] = btn
            layout.addWidget(btn)

        self._theme_mgr.theme_changed.connect(self._refresh_icons)
        if items:
            self.set_current(items[0][0], emit_signal=False)
        else:
            self._refresh_icons()

    @property
    def current_key(self) -> str:
        return self._active_key

    def button(self, key: str) -> Optional[QPushButton]:
        return self._buttons.get(key)

    def _format_label(self, key: str) -> str:
        label, _icon, _tip = self._items_meta[key]
        badge = self._badges.get(key, "").strip()
        return f"  {label}  ({badge})" if badge else f"  {label}"

    def set_item_text(self, key: str, label: str, tooltip: Optional[str] = None) -> None:
        if key not in self._items_meta:
            return
        _old_lbl, icon_name, old_tip = self._items_meta[key]
        new_tip = tooltip if tooltip is not None else old_tip
        self._items_meta[key] = (label, icon_name, new_tip)
        btn = self._buttons[key]
        btn.setText(self._format_label(key))
        btn.setToolTip(new_tip or label)

    def set_badge(self, key: str, badge_text: str = "") -> None:
        if key not in self._buttons:
            return
        self._badges[key] = badge_text.strip()
        self._buttons[key].setText(self._format_label(key))

    def set_current(self, key: str, emit_signal: bool = True) -> None:
        if key not in self._buttons:
            return
        changed = key != self._active_key
        self._active_key = key
        btn = self._buttons[key]
        btn.setChecked(True)
        self._refresh_icons()
        if emit_signal and changed:
            self.current_changed.emit(key)

    def _on_btn_clicked(self, key: str) -> None:
        self.set_current(key, emit_signal=True)

    def _refresh_icons(self, _theme: str = "") -> None:
        t = self._theme_mgr.tokens
        for key, btn in self._buttons.items():
            _lbl, icon_name, _tip = self._items_meta[key]
            color = t.primary if key == self._active_key else t.text_secondary
            btn.setIcon(get_icon(icon_name, color=color, size=16))
