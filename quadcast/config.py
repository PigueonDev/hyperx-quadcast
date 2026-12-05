"""Preferencias locales en ~/.config/hyperx-quadcast/config.json."""

from __future__ import annotations

import json
import os
from pathlib import Path

from quadcast.protocol import format_color, parse_color

DEFAULTS = {
    "brightness": 70,
    "color": "#F0263A",
    "bottom": "#3D7EFF",
    "split": False,
    "effect": "solid",
    "monitoring": 0,
}

EFFECTS = ("solid", "breath", "cycle", "wave")


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "hyperx-quadcast"


def config_path() -> Path:
    return config_dir() / "config.json"


def load_settings(path: Path | None = None) -> dict:
    target = path or config_path()
    settings = dict(DEFAULTS)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return settings
    if not isinstance(raw, dict):
        return settings
    try:
        settings["brightness"] = max(0, min(100, int(raw.get("brightness", settings["brightness"]))))
    except (TypeError, ValueError):
        pass
    for key in ("color", "bottom"):
        try:
            settings[key] = format_color(parse_color(str(raw.get(key, settings[key]))))
        except ValueError:
            pass
    settings["split"] = bool(raw.get("split", False))
    effect = raw.get("effect", "solid")
    settings["effect"] = effect if effect in EFFECTS else "solid"
    try:
        settings["monitoring"] = max(0, min(100, int(raw.get("monitoring", settings["monitoring"]))))
    except (TypeError, ValueError):
        pass
    return settings


def save_settings(settings: dict, path: Path | None = None) -> None:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "brightness": int(settings["brightness"]),
        "color": settings["color"],
        "bottom": settings["bottom"],
        "split": bool(settings["split"]),
        "effect": settings["effect"],
        "monitoring": int(settings.get("monitoring", 0)),
    }
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
