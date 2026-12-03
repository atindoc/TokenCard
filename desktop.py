"""XDG settings and desktop entries; no system-wide writes."""

import json
import os
import tempfile
from pathlib import Path

from gi.repository import GLib


APP_ID = "io.github.tokencard.TokenCard"
ROOT = Path(__file__).resolve().parent
ICON = ROOT / "assets" / "tokencard-token.png"


def xdg(name, default):
    value = Path(os.environ.get(name) or Path.home() / default)
    return value if value.is_absolute() else Path.home() / default


CONFIG = xdg("XDG_CONFIG_HOME", ".config")
DATA = xdg("XDG_DATA_HOME", ".local/share")
CACHE = xdg("XDG_CACHE_HOME", ".cache")
PREFS = CONFIG / "tokencard" / "settings.json"
CARD_CACHE = CACHE / "tokencard" / "card.json"
AUTOSTART = CONFIG / "autostart" / f"{APP_ID}.desktop"
LAUNCHER = DATA / "applications" / f"{APP_ID}.desktop"


def load_settings():
    try:
        data = json.loads(PREFS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    atomic_write(PREFS, json.dumps(settings, ensure_ascii=False, indent=2) + "\n")


def atomic_write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(contents)
            temp.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


def desktop_entry(path):
    entry = GLib.KeyFile()
    group = "Desktop Entry"
    app = str(ROOT / "app.py")
    quoted = "".join("\\" + c if c in '\\`"$' else "%%" if c == "%" else c for c in app)
    for key, value in {
        "Type": "Application", "Name": "Token Card", "Comment": "AI Token 用量、预算和余额",
        # XWayland is used for TokenCard because native Wayland deliberately
        # does not expose or restore arbitrary top-level window coordinates.
        "Exec": f'/usr/bin/env GDK_BACKEND=x11 /usr/bin/python3 "{quoted}"', "Icon": str(ICON),
        "Categories": "Utility;",
    }.items():
        entry.set_string(group, key, value)
    entry.set_boolean(group, "Terminal", False)
    atomic_write(path, entry.to_data()[0])


def set_autostart(enabled):
    if enabled:
        desktop_entry(AUTOSTART)
    else:
        AUTOSTART.unlink(missing_ok=True)


if __name__ == "__main__":
    desktop_entry(LAUNCHER)
    set_autostart(True)
    print(f"应用入口：{LAUNCHER}\n登录自启动：{AUTOSTART}")
