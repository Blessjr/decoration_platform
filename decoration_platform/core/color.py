"""Small color helpers for accessibility (contrast) and brand derivation.

WCAG 2.2 relative-luminance contrast ratio is used to pick readable text color
on top of the owner-chosen brand color and to derive accessible shades.
"""

from __future__ import annotations


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = (value or "").strip().lstrip("#")
    if len(value) == 3:  # short form #abc
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        raise ValueError(f"Not a hex color: {value!r}")
    try:
        r = int(value[0:2], 16)
        g = int(value[2:4], 16)
        b = int(value[4:6], 16)
    except ValueError as exc:  # pragma: no cover - defensive
        raise ValueError(f"Not a hex color: {value!r}") from exc
    return r, g, b


def _srgb_channel(c: float) -> float:
    c = c / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    """WCAG relative luminance in [0, 1]."""
    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * _srgb_channel(r) + 0.7152 * _srgb_channel(g) + 0.0722 * _srgb_channel(b)


def contrast_ratio(color_a: str, color_b: str) -> float:
    """WCAG contrast ratio between two hex colors (1.0 .. 21.0)."""
    la = relative_luminance(color_a)
    lb = relative_luminance(color_b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


def best_text_color(background_hex: str, *, light="#ffffff", dark="#1e2a3a") -> str:
    """Return whichever of light/dark has the higher contrast on ``background_hex``."""
    try:
        if contrast_ratio(background_hex, light) >= contrast_ratio(background_hex, dark):
            return light
        return dark
    except ValueError:
        return light


def is_valid_hex_color(value: str) -> bool:
    try:
        _hex_to_rgb(value)
    except ValueError:
        return False
    return True
