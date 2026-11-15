"""Centralized design tokens for Light & Dark themes (Phase 05)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThemeTokens:
    """Color and surface tokens for a single theme."""

    name: str
    background: str
    sidebar: str
    surface: str
    elevated_surface: str
    primary: str
    primary_hover: str
    primary_pressed: str
    primary_subtle: str
    success: str
    success_subtle: str
    warning: str
    warning_subtle: str
    danger: str
    danger_subtle: str
    info: str
    info_subtle: str
    text_primary: str
    text_secondary: str
    text_muted: str
    text_on_primary: str
    border: str
    border_subtle: str
    hover_surface: str
    selected_surface: str
    input_bg: str
    scrollbar_thumb: str
    scrollbar_track: str
    chart_grid: str
    chart_rx: str
    chart_tx: str
    chart_fill_rx: str
    chart_fill_tx: str


DARK_TOKENS = ThemeTokens(
    name="dark",
    background="#0F172A",
    sidebar="#111827",
    surface="#1E293B",
    elevated_surface="#273449",
    primary="#3B82F6",
    primary_hover="#60A5FA",
    primary_pressed="#2563EB",
    primary_subtle="rgba(59, 130, 246, 0.16)",
    success="#22C55E",
    success_subtle="rgba(34, 197, 94, 0.16)",
    warning="#F59E0B",
    warning_subtle="rgba(245, 158, 11, 0.16)",
    danger="#EF4444",
    danger_subtle="rgba(239, 68, 68, 0.16)",
    info="#38BDF8",
    info_subtle="rgba(56, 189, 248, 0.16)",
    text_primary="#F8FAFC",
    text_secondary="#94A3B8",
    text_muted="#64748B",
    text_on_primary="#FFFFFF",
    border="#334155",
    border_subtle="#243044",
    hover_surface="#263348",
    selected_surface="rgba(59, 130, 246, 0.18)",
    input_bg="#0F172A",
    scrollbar_thumb="#334155",
    scrollbar_track="#0F172A",
    chart_grid="#243044",
    chart_rx="#3B82F6",
    chart_tx="#22C55E",
    chart_fill_rx="rgba(59, 130, 246, 0.14)",
    chart_fill_tx="rgba(34, 197, 94, 0.14)",
)

LIGHT_TOKENS = ThemeTokens(
    name="light",
    background="#F8FAFC",
    sidebar="#FFFFFF",
    surface="#FFFFFF",
    elevated_surface="#F1F5F9",
    primary="#2563EB",
    primary_hover="#1D4ED8",
    primary_pressed="#1E40AF",
    primary_subtle="rgba(37, 99, 235, 0.10)",
    success="#16A34A",
    success_subtle="rgba(22, 163, 74, 0.10)",
    warning="#D97706",
    warning_subtle="rgba(217, 119, 6, 0.10)",
    danger="#DC2626",
    danger_subtle="rgba(220, 38, 38, 0.10)",
    info="#0284C7",
    info_subtle="rgba(2, 132, 199, 0.10)",
    text_primary="#0F172A",
    text_secondary="#64748B",
    text_muted="#94A3B8",
    text_on_primary="#FFFFFF",
    border="#E2E8F0",
    border_subtle="#F1F5F9",
    hover_surface="#F1F5F9",
    selected_surface="rgba(37, 99, 235, 0.10)",
    input_bg="#FFFFFF",
    scrollbar_thumb="#CBD5E1",
    scrollbar_track="#F8FAFC",
    chart_grid="#E2E8F0",
    chart_rx="#2563EB",
    chart_tx="#16A34A",
    chart_fill_rx="rgba(37, 99, 235, 0.12)",
    chart_fill_tx="rgba(22, 163, 74, 0.12)",
)

SPACING = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
    "2xl": 32,
}

RADIUS = {
    "sm": 6,
    "md": 8,
    "lg": 10,
    "xl": 12,
    "pill": 999,
}

TYPOGRAPHY = {
    "font_family": '"Inter", "Segoe UI", system-ui, sans-serif',
    "mono_family": '"JetBrains Mono", "Cascadia Code", "Consolas", monospace',
    "page_title_size": 22,
    "section_title_size": 16,
    "card_title_size": 14,
    "body_size": 13,
    "caption_size": 12,
    "kpi_value_size": 28,
}


def get_tokens(theme_name: str | None) -> ThemeTokens:
    """Return ThemeTokens for 'light' or 'dark' (defaults to dark)."""
    if (theme_name or "").strip().lower() == "light":
        return LIGHT_TOKENS
    return DARK_TOKENS
