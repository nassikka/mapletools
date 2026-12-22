"""Read the character level ("LV. 47": white pixel digits on orange boxes, bottom-left).

Exact glyph matching like digits.py, but the level font's digits can't all be
collected up front (you only see your current level), so templates are learned:
when a level-up is detected and the previous level is known, the new screen
glyphs are labelled with the digits of level+1 and saved to level_glyphs.json.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from .config import PROJECT_ROOT

DEFAULT_PATH = PROJECT_ROOT / "level_glyphs.json"
WHITE_MIN = 200


def extract_glyphs(crop: Image.Image) -> list[str]:
    """White glyphs left to right, each as a 'row/row/...' string of '#' and '.'."""
    a = np.asarray(crop.convert("RGB"))
    mask = a.min(axis=2) >= WHITE_MIN
    cols = mask.any(axis=0)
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
        rows = np.flatnonzero(g.any(axis=1))
        g = g[rows[0]:rows[-1] + 1]
        glyphs.append("/".join("".join("#" if v else "." for v in row) for row in g))
    return glyphs


class LevelReader:
    def __init__(self, path: Path = DEFAULT_PATH):
        self.path = path
        self.templates: dict[str, str] = {}  # glyph key -> digit
        if path.exists():
            self.templates = json.loads(path.read_text(encoding="utf-8"))

    def read(self, crop: Image.Image) -> int | None:
        """The level, or None if any glyph is unknown (not learned yet) or nothing is there."""
        glyphs = extract_glyphs(crop)
        if not glyphs or len(glyphs) > 3:
            return None
        digits = [self.templates.get(g) for g in glyphs]
        if None in digits:
            return None
        level = int("".join(digits))
        return level if 1 <= level <= 300 else None

    def learn(self, crop: Image.Image, level: int) -> bool:
        """Label the crop's glyphs with the digits of `level`. Returns True if anything new was learned."""
        glyphs = extract_glyphs(crop)
        digits = str(level)
        if len(glyphs) != len(digits):
            return False
        new = False
        for g, d in zip(glyphs, digits):
            known = self.templates.get(g)
            if known is not None and known != d:
                return False  # contradicts what we know: the crop is probably obscured, don't learn
        for g, d in zip(glyphs, digits):
            if g not in self.templates:
                self.templates[g] = d
                new = True
        if new:
            self.path.write_text(json.dumps(self.templates, indent=1) + "\n", encoding="utf-8")
        return new


class LevelTracker:
    """Session level range: from screen reads, or start level + detected level-ups."""

    def __init__(self, reader: LevelReader):
        self.reader = reader
        self.reset(None)

    def reset(self, current: int | None) -> None:
        self.start = current
        self.current = current

    def observe(self, crop: Image.Image | None, levelup: bool = False) -> None:
        if levelup and self.current is not None:
            self.current += 1
            if crop is not None:
                self.reader.learn(crop, self.current)
        lvl = self.reader.read(crop) if crop is not None else None
        if lvl is not None and (self.current is None or abs(lvl - self.current) <= 1):
            self.current = lvl  # trust a screen read close to what we expect
        if self.start is None:
            self.start = self.current

    def range_text(self) -> str:
        if self.start is None:
            return ""
        return str(self.start) if self.current in (None, self.start) else f"{self.start}-{self.current}"
