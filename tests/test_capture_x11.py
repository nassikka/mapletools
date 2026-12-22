"""X11 backend logic against a fake X server (needs python-xlib, not a display)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

try:
    from Xlib import X, error
    from Xlib.xobject.drawable import Window
    from maple_tools import capture_x11
except ImportError:
    raise unittest.SkipTest("python-xlib is not installed (Linux only)")


def x_error(cls):
    return cls.__new__(cls)  # the real constructor wants a raw server packet


class FakeDisplay:
    """Windows are autospecced from python-xlib, so calling a missing method fails."""

    def __init__(self):
        self.windows, self.props = {}, {}
        self.root = self.add(1, None, None)

    def add(self, wid, title, img, depth=24, state=X.IsViewable):
        win = mock.create_autospec(Window, instance=True)
        win.id = wid
        win.get_attributes.return_value = SimpleNamespace(map_state=state)
        win.get_wm_name.return_value = title
        win.get_full_property.side_effect = lambda atom, _type: self.props.get((wid, atom))
        win.query_tree.return_value = SimpleNamespace(children=[])
        if img is not None:
            r, g, b = img.split()
            data = Image.merge("RGBA", (b, g, r, Image.new("L", img.size))).tobytes()
            win.get_geometry.return_value = SimpleNamespace(width=img.width, height=img.height)
            win.get_image.return_value = SimpleNamespace(depth=depth, data=data)
        self.windows[wid] = win
        return win

    def set_prop(self, wid, name, value):
        self.props[(wid, name)] = SimpleNamespace(value=value)

    def intern_atom(self, name):
        return name

    def screen(self):
        return SimpleNamespace(root=self.root)

    def create_resource_object(self, _kind, wid):
        return self.windows[wid]


class X11CaptureTest(unittest.TestCase):
    def setUp(self):
        self.d = FakeDisplay()
        patch = mock.patch.object(capture_x11, "_display", lambda: self.d)
        patch.start()
        self.addCleanup(patch.stop)
        pixels = np.random.default_rng(1).integers(0, 256, (6, 9, 3), dtype=np.uint8)
        self.img = Image.fromarray(pixels)

    def test_pixels_survive_exactly(self):
        for depth in (24, 32):
            self.d.add(5, "MapleStory", self.img, depth=depth)
            got = capture_x11.capture_client(5)
            self.assertEqual(got.tobytes(), self.img.tobytes())
            self.assertEqual(got.info["capture_method"], "x11")

    def test_lists_managed_windows_with_utf8_title(self):
        self.d.add(5, None, self.img)
        self.d.add(6, "not managed", self.img)
        self.d.set_prop(5, "_NET_WM_NAME", "MapleStory é".encode())
        self.d.set_prop(1, "_NET_CLIENT_LIST", [5])
        found = capture_x11.list_windows()
        self.assertEqual([(w.hwnd, w.title, w.width, w.height) for w in found],
                         [(5, "MapleStory é", 9, 6)])

    def test_walks_the_tree_without_a_client_list(self):
        frame = self.d.add(4, None, self.img)
        game = self.d.add(5, "MapleStory", self.img)
        self.d.root.query_tree.return_value = SimpleNamespace(children=[frame])
        frame.query_tree.return_value = SimpleNamespace(children=[game])
        self.assertEqual([w.hwnd for w in capture_x11.list_windows()], [5])

    def test_minimized_is_none(self):
        self.d.add(5, "MapleStory", self.img, state=X.IsUnmapped)
        self.assertIsNone(capture_x11.capture_client(5))
        self.d.add(6, "MapleStory", self.img)
        self.d.set_prop(6, "_NET_WM_STATE", ["_NET_WM_STATE_HIDDEN"])
        self.assertIsNone(capture_x11.capture_client(6))

    def test_closed_window(self):
        win = self.d.add(5, "MapleStory", self.img)
        self.assertTrue(capture_x11.is_window(5))
        win.get_attributes.side_effect = x_error(error.BadWindow)
        self.assertFalse(capture_x11.is_window(5))
        self.assertIsNone(capture_x11.capture_client(5))

    def test_off_screen_and_odd_depth_are_explained(self):
        win = self.d.add(5, "MapleStory", self.img, depth=30)
        with self.assertRaisesRegex(RuntimeError, "depth 30"):
            capture_x11.capture_client(5)
        win.get_image.side_effect = x_error(error.BadMatch)
        with self.assertRaisesRegex(RuntimeError, "onto the screen"):
            capture_x11.capture_client(5)


if __name__ == "__main__":
    unittest.main()
