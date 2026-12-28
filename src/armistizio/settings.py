# SPDX-License-Identifier: GPL-3.0-or-later
"""Choices of the user, in settings.json beside the programs."""

import json
import os

from . import runners, screen

SCALES = (0, 100, 125, 150, 175, 200, 225, 250, 300)  # per cent, of Windows programs; 0: as the desktop


def path():
    return os.path.join(os.path.dirname(runners.folder()), "settings.json")


def read():
    try:
        with open(path(), encoding="utf-8") as f:
            found = json.load(f)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def write(key, value):
    found = {**read(), key: value}
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    with open(path() + ".new", "w", encoding="utf-8") as f:
        json.dump(found, f)
    os.replace(path() + ".new", path())


def windows_scale():
    value = read().get("windows_scale", 0)
    return value if value in SCALES else 0


def copy_first():
    """Whether to copy a program before opening others in its environment. Off: a game can take tens of GB."""
    return read().get("copy_first") is True


def windows_dpi():
    """Dots per inch for Windows programs."""
    return round(windows_scale() * 96 / 100) or screen.dpi()
