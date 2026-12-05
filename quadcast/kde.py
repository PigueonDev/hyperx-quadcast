"""Tema de KDE Plasma.

Si el Qt del sistema trae Breeze, se usa tal cual. Si el programa corre con
el PySide6 de pip, se copian los colores de kdeglobals para que la ventana
siga el esquema de Plasma.
"""

from __future__ import annotations

import configparser
from pathlib import Path

BREEZE_DARK = {
    "Window.BackgroundNormal": (49, 54, 59),
    "Window.ForegroundNormal": (252, 252, 252),
    "Window.ForegroundInactive": (161, 169, 177),
    "Window.ForegroundLink": (29, 153, 243),
    "View.BackgroundNormal": (27, 30, 32),
    "View.BackgroundAlternate": (35, 38, 41),
    "View.ForegroundNormal": (252, 252, 252),
    "Button.BackgroundNormal": (49, 54, 59),
    "Button.ForegroundNormal": (252, 252, 252),
    "Button.ForegroundInactive": (161, 169, 177),
    "Selection.BackgroundNormal": (61, 174, 233),
    "Selection.ForegroundNormal": (252, 252, 252),
    "Tooltip.BackgroundNormal": (49, 54, 59),
    "Tooltip.ForegroundNormal": (252, 252, 252),
}

_REQUIRED = (
    "Window.BackgroundNormal",
    "Window.ForegroundNormal",
    "View.BackgroundNormal",
    "View.ForegroundNormal",
    "Button.BackgroundNormal",
    "Button.ForegroundNormal",
    "Selection.BackgroundNormal",
    "Selection.ForegroundNormal",
)


def kdeglobals_path() -> Path:
    import os

    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "kdeglobals"


def parse_kde_colors(text: str) -> dict[str, tuple[int, int, int]] | None:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    colors: dict[str, tuple[int, int, int]] = {}
    for section in parser.sections():
        if not section.startswith("Colors:"):
            continue
        group = section.split(":", 1)[1]
        for key, value in parser.items(section):
            parts = [piece.strip() for piece in value.split(",")]
            if len(parts) < 3:
                continue
            try:
                rgb = tuple(max(0, min(255, int(piece))) for piece in parts[:3])
            except ValueError:
                continue
            colors[f"{group}.{key}"] = rgb  # type: ignore[assignment]
    if any(key not in colors for key in _REQUIRED):
        return None
    return colors


def load_kde_colors() -> dict[str, tuple[int, int, int]]:
    path = kdeglobals_path()
    try:
        parsed = parse_kde_colors(path.read_text(encoding="utf-8"))
    except OSError:
        parsed = None
    return parsed or dict(BREEZE_DARK)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    return tuple(int(round(a[i] + (b[i] - a[i]) * amount)) for i in range(3))


def apply_theme(app) -> str:
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QStyleFactory

    styles = set(QStyleFactory.keys())
    if "Breeze" in styles:
        app.setStyle("Breeze")
        return "breeze"
    if "Fusion" in styles:
        app.setStyle("Fusion")
    colors = load_kde_colors()
    palette = QPalette()
    roles = {
        "Window.BackgroundNormal": QPalette.ColorRole.Window,
        "Window.ForegroundNormal": QPalette.ColorRole.WindowText,
        "View.BackgroundNormal": QPalette.ColorRole.Base,
        "View.BackgroundAlternate": QPalette.ColorRole.AlternateBase,
        "View.ForegroundNormal": QPalette.ColorRole.Text,
        "Button.BackgroundNormal": QPalette.ColorRole.Button,
        "Button.ForegroundNormal": QPalette.ColorRole.ButtonText,
        "Selection.BackgroundNormal": QPalette.ColorRole.Highlight,
        "Selection.ForegroundNormal": QPalette.ColorRole.HighlightedText,
        "Window.ForegroundLink": QPalette.ColorRole.Link,
        "Tooltip.BackgroundNormal": QPalette.ColorRole.ToolTipBase,
        "Tooltip.ForegroundNormal": QPalette.ColorRole.ToolTipText,
    }
    groups = (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive)
    for key, role in roles.items():
        rgb = colors.get(key)
        if rgb is None:
            continue
        color = QColor(*rgb)
        for group in groups:
            palette.setColor(group, role, color)
    inactive = colors.get("Window.ForegroundInactive", (140, 140, 140))
    button = colors["Button.BackgroundNormal"]
    for group in groups:
        palette.setColor(group, QPalette.ColorRole.Mid, QColor(*_mix(button, (0, 0, 0), 0.22)))
        palette.setColor(group, QPalette.ColorRole.Dark, QColor(*_mix(button, (0, 0, 0), 0.4)))
        palette.setColor(group, QPalette.ColorRole.Light, QColor(*_mix(button, (255, 255, 255), 0.14)))
        palette.setColor(group, QPalette.ColorRole.PlaceholderText, QColor(*inactive))
    disabled = QPalette.ColorGroup.Disabled
    palette.setColor(disabled, QPalette.ColorRole.Window, QColor(*colors["Window.BackgroundNormal"]))
    palette.setColor(disabled, QPalette.ColorRole.Base, QColor(*colors["View.BackgroundNormal"]))
    palette.setColor(disabled, QPalette.ColorRole.Button, QColor(*colors["Button.BackgroundNormal"]))
    palette.setColor(disabled, QPalette.ColorRole.WindowText, QColor(*inactive))
    palette.setColor(disabled, QPalette.ColorRole.Text, QColor(*inactive))
    palette.setColor(disabled, QPalette.ColorRole.ButtonText, QColor(*inactive))
    app.setPalette(palette)
    return "kdeglobals" if kdeglobals_path().is_file() else "brisa"
