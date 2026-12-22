"""Meso tracking from the inventory window, wherever it is and whenever it's open.

Finding it: the inventory can sit anywhere on screen, so each frame is searched
for the meso coin icon (exact pixel match, which the game's pixel-perfect UI
allows). The number sits in a fixed spot to the right of the coin.

Reading it: dark digits on white, 8px tall, a different font from the EXP. OCR
returns nothing for it, so glyphs are matched exactly against templates in
meso_glyphs.json. Digits that haven't been seen yet are taught once by the user
("Teach meso digits...": type the amount shown), so a read never guesses.

Rate: mesos are only visible now and then, so meso/h = change between the
first and the latest confirmed reading, divided by the active time between them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .config import PROJECT_ROOT

ANCHOR_PATH = Path(__file__).parent / "assets" / "meso_anchor.png"
GLYPHS_PATH = PROJECT_ROOT / "meso_glyphs.json"

# Number field relative to the coin's top-left: (left, top, right, bottom).
FIELD = (17, 0, 164, 15)
TOLERANCE = 12      # per-channel difference allowed when matching the coin
DARK_MAX = 90       # max(R,G,B) of a digit pixel; the field background is white


def find_anchor(arr: np.ndarray, tpl: np.ndarray, tol: int = TOLERANCE) -> tuple[int, int] | None:
    """Top-left (x, y) of an exact-ish match of `tpl` in `arr` (both HxWx3 int16), or None."""
    H, W, _ = arr.shape
    h, w, _ = tpl.shape
    if H < h or W < w:
        return None
    cy, cx = h // 2, w // 2  # the coin's center is distinctive: start from it
    center = arr[cy:cy + H - h + 1, cx:cx + W - w + 1]
    ys, xs = np.nonzero(np.abs(center - tpl[cy, cx]).max(axis=2) <= tol)
    for py, px in ((2, cx), (cy, 2), (h - 3, cx), (cy, w - 3)):  # cheap extra filters
        if len(ys) == 0:
            return None
        keep = np.abs(arr[ys + py, xs + px] - tpl[py, px]).max(axis=1) <= tol
        ys, xs = ys[keep], xs[keep]
    for y, x in zip(ys, xs):
        if np.abs(arr[y:y + h, x:x + w] - tpl).max() <= tol:
            return int(x), int(y)
    return None


def extract_glyphs(field: Image.Image) -> list[str]:
    """Dark glyphs left to right as 'row/row' strings; rows are kept at full field
    height so a comma (which hangs low) can't be confused with a digit."""
    a = np.asarray(field.convert("RGB"))
    mask = a.max(axis=2) <= DARK_MAX
    cols = mask.any(axis=0)
    rows = np.flatnonzero(mask.any(axis=1))
    if len(rows) == 0:
        return []
    mask = mask[rows[0]:]  # align on the top of the text, keep everything below
    glyphs = []
    x, width = 0, mask.shape[1]
    while x < width:
        if not cols[x]:
            x += 1
            continue
        x0 = x
        while x < width and cols[x]:
            x += 1
        g = mask[:, x0:x]
        bottom = np.flatnonzero(g.any(axis=1))[-1]
        glyphs.append("/".join("".join("#" if v else "." for v in row) for row in g[:bottom + 1]))
    return glyphs


@dataclass
class MesoRead:
    status: str                    # "no_inventory" | "unknown_digits" | "ok"
    value: int | None = None
    field: Image.Image | None = None


class MesoReader:
    def __init__(self, glyphs_path: Path = GLYPHS_PATH, anchor_path: Path = ANCHOR_PATH):
        self.glyphs_path = glyphs_path
        self.anchor = np.asarray(Image.open(anchor_path).convert("RGB")).astype(np.int16)
        self.templates: dict[str, str] = {}
        self._mtime = None
        self._reload()

    def _reload(self) -> None:
        """Pick up digits taught elsewhere (another tracker instance, a teaching script)."""
        try:
            mtime = self.glyphs_path.stat().st_mtime
        except FileNotFoundError:
            return
        if mtime != self._mtime:
            self._mtime = mtime
            self.templates.update(json.loads(self.glyphs_path.read_text(encoding="utf-8")))

    def read(self, img: Image.Image) -> MesoRead:
        self._reload()
        arr = np.asarray(img.convert("RGB")).astype(np.int16)
        pos = find_anchor(arr, self.anchor)
        if pos is None:
            return MesoRead("no_inventory")
        x, y = pos
        field = img.crop((x + FIELD[0], y + FIELD[1], x + FIELD[2], y + FIELD[3]))
        return MesoRead("ok", self.decode(field), field) if self.decode(field) is not None \
            else MesoRead("unknown_digits", None, field)

    def decode(self, field: Image.Image) -> int | None:
        glyphs = extract_glyphs(field)
        if not glyphs:
            return None
        chars = [self.templates.get(g) for g in glyphs]
        if None in chars:
            return None
        text = "".join(chars)
        if text.startswith(",") or ",," in text:
            return None
        return int(text.replace(",", ""))

    def learn(self, field: Image.Image, amount: int) -> str | None:
        """Label the field's glyphs with `amount` (shown with thousands commas).
        Returns None on success, or why it couldn't learn."""
        self._reload()  # merge with the file first so nothing taught elsewhere is overwritten
        glyphs = extract_glyphs(field)
        text = f"{amount:,}"
        if len(glyphs) != len(text):
            return f"the screen shows {len(glyphs)} characters, but {text} has {len(text)}"
        for g, ch in zip(glyphs, text):
            known = self.templates.get(g)
            if known is not None and known != ch:
                return f"that doesn't match digits already learned (a '{known}' where you typed '{ch}')"
        for g, ch in zip(glyphs, text):
            self.templates.setdefault(g, ch)
        self.glyphs_path.write_text(json.dumps(self.templates, indent=1) + "\n", encoding="utf-8")
        self._mtime = self.glyphs_path.stat().st_mtime
        return None

    def known_digits(self) -> str:
        return "".join(sorted({c for c in self.templates.values() if c.isdigit()}))


class MesoTracker:
    """Net meso change over the session, from sporadic readings (pure logic)."""
    CONFIRM = 2              # identical reads in a row before a value counts
    MIN_SPAN_S = 60.0        # don't show a rate over less than a minute

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.base: tuple[float, int] | None = None     # (active_t, mesos)
        self.latest: tuple[float, int] | None = None
        self._cand: int | None = None
        self._cand_n = 0

    def feed(self, value: int, active_t: float) -> bool:
        """Returns True when a new value got confirmed."""
        if value == self._cand:
            self._cand_n += 1
        else:
            self._cand, self._cand_n = value, 1
        if self._cand_n != self.CONFIRM:
            return False
        if self.base is None:
            self.base = (active_t, value)
        self.latest = (active_t, value)
        return True

    @property
    def gained(self) -> int | None:
        return None if self.base is None else self.latest[1] - self.base[1]

    @property
    def span_s(self) -> float:
        return 0.0 if self.base is None else self.latest[0] - self.base[0]

    @property
    def per_h(self) -> float | None:
        if self.base is None or self.span_s < self.MIN_SPAN_S:
            return None
        return self.gained / self.span_s * 3600.0
