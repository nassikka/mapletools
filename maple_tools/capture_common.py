"""Types shared by the per-platform capture backends."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int       # Win32 window handle, or X11 window id on Linux
    title: str
    width: int
    height: int
