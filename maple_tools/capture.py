"""Find a top-level window and capture its client area, on Windows or Linux (X11/XWayland).

Passive only: this reads pixels the way a screenshot tool does. It never
touches the game process (no memory reads, injection or input).

The platform work is in capture_win32.py and capture_x11.py. On Windows,
importing this makes the process DPI aware, so import it before creating any
Tk window.
"""
from __future__ import annotations

import sys

from .capture_common import WindowInfo

if sys.platform == "win32":
    from .capture_win32 import capture_client, is_window, list_windows
else:
    from .capture_x11 import capture_client, is_window, list_windows

__all__ = ["WindowInfo", "capture_client", "find_window", "find_windows", "is_window", "list_windows"]


def find_windows(title_part: str) -> list[WindowInfo]:
    needle = title_part.lower()
    return [w for w in list_windows() if needle in w.title.lower()]


def find_window(title_part: str) -> WindowInfo | None:
    """Best match for a title substring: exact title first, else the largest window."""
    matches = find_windows(title_part)
    if not matches:
        return None
    for w in matches:
        if w.title.lower() == title_part.lower():
            return w
    return max(matches, key=lambda w: w.width * w.height)
