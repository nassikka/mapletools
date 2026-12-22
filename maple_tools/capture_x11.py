"""Linux capture backend: reads a window's pixels from the X server.

The game runs under Wine/Proton, which draws to an X11 window. That also holds
on Wayland desktops, through XWayland. GetImage is asked for the game window
itself, not the screen, because on Wayland the X root window is black. With a
compositing desktop this works while the window is covered; without one the
window must be uncovered.

Wine's native Wayland driver is not supported: those windows aren't on the X server.
"""
from __future__ import annotations

import threading

from PIL import Image
from Xlib import X, display, error

from .capture_common import WindowInfo

ALL_PLANES = 0xFFFFFFFF
MAX_TREE_DEPTH = 3   # window manager frames put clients one or two levels below the root

_local = threading.local()


def _display() -> display.Display:
    """One X connection per thread: the sampler and the UI thread both capture."""
    d = getattr(_local, "display", None)
    if d is None:
        try:
            d = display.Display()
        except (error.DisplayError, OSError) as e:
            raise RuntimeError(f"Can't connect to an X server (is DISPLAY set?): {e}") from e
        _local.display = d
    return d


def _property(win, name: str):
    prop = win.get_full_property(_display().intern_atom(name), X.AnyPropertyType)
    return prop.value if prop is not None else None


def _title(win) -> str:
    value = _property(win, "_NET_WM_NAME")
    if not value:
        value = win.get_wm_name()
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return value or ""


def _is_shown(win) -> bool:
    """False when minimized (or on another workspace, for managers that unmap those)."""
    if win.get_attributes().map_state != X.IsViewable:
        return False
    hidden = _display().intern_atom("_NET_WM_STATE_HIDDEN")
    return hidden not in (_property(win, "_NET_WM_STATE") or [])


def _walk(win, depth: int = 0):
    for child in win.query_tree().children:
        yield child
        if depth + 1 < MAX_TREE_DEPTH:
            try:
                yield from _walk(child, depth + 1)
            except error.BadWindow:
                continue


def _candidates():
    d = _display()
    root = d.screen().root
    ids = _property(root, "_NET_CLIENT_LIST")
    if ids is not None:
        return [d.create_resource_object("window", int(i)) for i in ids]
    return _walk(root)  # window manager without EWMH support


def is_window(hwnd) -> bool:
    if not hwnd:
        return False
    try:
        _display().create_resource_object("window", hwnd).get_attributes()
        return True
    except error.BadWindow:
        return False


def list_windows() -> list[WindowInfo]:
    """Visible, titled application windows."""
    found: list[WindowInfo] = []
    for win in _candidates():
        try:
            title = _title(win)
            if title and _is_shown(win):
                geo = win.get_geometry()
                found.append(WindowInfo(win.id, title, geo.width, geo.height))
        except (error.BadWindow, error.BadDrawable):
            continue  # closed while listing
    return found


def capture_client(hwnd) -> Image.Image | None:
    """Screenshot of window `hwnd`, or None if gone/minimized.

    The method used is stored in img.info["capture_method"].
    """
    win = _display().create_resource_object("window", hwnd)
    try:
        if not _is_shown(win):
            return None
        geo = win.get_geometry()
        w, h = geo.width, geo.height
        reply = win.get_image(0, 0, w, h, X.ZPixmap, ALL_PLANES)
    except (error.BadWindow, error.BadDrawable):
        return None
    except error.BadMatch as e:
        # Without a compositor, X only hands out pixels that are on the screen.
        raise RuntimeError("Can't capture the game window: move it fully onto the screen") from e
    if reply.depth not in (24, 32) or len(reply.data) != w * h * 4:
        raise RuntimeError(f"Unsupported X11 pixel format (depth {reply.depth}); use a 24-bit display")
    img = Image.frombuffer("RGB", (w, h), reply.data, "raw", "BGRX", 0, 1)
    img.info["capture_method"] = "x11"
    return img
