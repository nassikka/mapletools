"""Exact reader for the EXP number's bitmap font.

The client draws the EXP numbers in a fixed pixel font (digits are 5x7, white,
1px apart), so every glyph is pixel-identical every frame. Matching glyphs
against templates is exact, unlike OCR, which misreads this font a lot.

Templates were captured from the live client at 1366x768. If the game
resolution/UI scale changes the glyph shapes, reads fail (return None) rather
than guess, and `read_exp` falls back to OCR.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

WHITE_MIN = 150      # min(R,G,B) for a glyph pixel; the green brackets are excluded
MAX_MISMATCH = 0     # exact: the game renders pixel-perfect, and 6/8/9/0 differ by 1 pixel

_TEMPLATES_SRC = {
    "0": ".###./#...#/#...#/#...#/#...#/#...#/.###.",
    "1": ".#/##/.#/.#/.#/.#/.#",
    "2": ".###./#...#/....#/...#./..#../.#.../#####",
    "3": ".###./#...#/....#/..##./....#/#...#/.###.",
    "4": "...#./..##./.#.#./#..#./#####/...#./...#.",
    "5": "#####/#..../#..../.###./....#/#...#/.###.",
    "6": ".###./#...#/#..../####./#...#/#...#/.###.",
    "7": "#####/....#/....#/....#/...#./..#../..#..",
    "8": ".###./#...#/#...#/.###./#...#/#...#/.###.",
    "9": ".###./#...#/#...#/.####/....#/#...#/.###.",
    ",": ".#/#.",
    ".": "#",
    "%": ".#....#/#.#..#./.#..#../...#.../..#..#./.#..#.#/#....#.",
}


def _to_array(src: str) -> np.ndarray:
    return np.array([[c == "#" for c in row] for row in src.split("/")], dtype=bool)


TEMPLATES = {ch: _to_array(src) for ch, src in _TEMPLATES_SRC.items()}


def _match(glyph: np.ndarray) -> str | None:
    best, best_diff = None, MAX_MISMATCH + 1
    for ch, tpl in TEMPLATES.items():
        if tpl.shape == glyph.shape:
            diff = int(np.count_nonzero(tpl != glyph))
            if diff < best_diff:
                best, best_diff = ch, diff
    return best


def read_font_text(crop: Image.Image) -> tuple[str | None, int]:
    """Decode the crop to text like '422,365 76.01%'.

    Returns (text, known_glyphs). text is None when a glyph after the first
    digit is unrecognized (e.g. the mouse cursor or a damage number is over
    it), so a partial number is never reported. Unknown glyphs before the
    first digit (the bold "EXP." label) are skipped.
    """
    a = np.asarray(crop.convert("RGB")).astype(np.int16)
    mask = a.min(axis=2) >= WHITE_MIN
    cols = mask.any(axis=0)
    # The green '[' / ']' (about RGB 153,204,51) separate the EXP number from the percent.
    # Gaps can't be used for that: '1' is narrow, so spacing around it is wider.
    bracket = ((a[:, :, 1] >= 150) & (a[:, :, 2] < 100) & (a[:, :, 1] - a[:, :, 0] >= 30)).any(axis=0)
    out: list[str] = []
    known = 0
    last_end = None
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
        ch = _match(g[rows[0]:rows[-1] + 1])
        if ch is None:
            if known:
                return None, known
            continue  # leading label
        if last_end is not None and bracket[last_end:x0].any():
            out.append(" ")
        out.append(ch)
        known += 1
        last_end = x
    return ("".join(out) if known else None), known
