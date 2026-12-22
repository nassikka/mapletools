import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from maple_tools.digits import _TEMPLATES_SRC, read_font_text


GREEN = (153, 204, 51)
DATA = Path(__file__).parent / "data"


def render(text: str) -> Image.Image:
    """Draw text like the game: white glyphs in 5px cells (so '1' gets wide gaps),
    1px apart, with a green bracket where `text` has a space."""
    cols, green = [np.zeros((14, 3), dtype=bool)], [np.zeros(3, dtype=bool)]
    for ch in text:
        if ch == " ":
            cols.append(np.zeros((14, 6), dtype=bool))
            green.append(np.array([0, 0, 1, 1, 0, 0], dtype=bool))
            continue
        rows = _TEMPLATES_SRC[ch].split("/")
        w = max(len(rows[0]), 5) if ch.isdigit() else len(rows[0])
        g = np.zeros((14, w + 1), dtype=bool)
        for i, row in enumerate(rows):  # bottom-align at row 11 like the game
            g[12 - len(rows) + i, :len(row)] = [c == "#" for c in row]
        cols.append(g)
        green.append(np.zeros(w + 1, dtype=bool))
    mask = np.concatenate(cols, axis=1)
    gcols = np.concatenate(green)
    rgb = np.full(mask.shape + (3,), 40, dtype=np.uint8)
    rgb[mask] = 255
    rgb[4:12, gcols] = GREEN
    return Image.fromarray(rgb)


class FontReaderTest(unittest.TestCase):
    def test_reads_exp_and_percent(self):
        text, known = read_font_text(render("422,365 76.01%"))
        self.assertEqual(text, "422,365 76.01%")
        self.assertEqual(known, 13)

    def test_all_digits(self):
        self.assertEqual(read_font_text(render("1,234,567,890 98.76%"))[0], "1,234,567,890 98.76%")

    def test_narrow_one_does_not_split_numbers(self):
        # Seen live: '82.11%' was read as '82.1 1%' (= 1%) because of the gap after '1'.
        self.assertEqual(read_font_text(render("441,111 82.11%"))[0], "441,111 82.11%")

    def test_real_capture_with_ones(self):
        text, _ = read_font_text(Image.open(DATA / "exp_456269_82.11.png"))
        self.assertEqual(text, "456,269 82.11%")

    def test_obscured_glyph_fails_instead_of_guessing(self):
        img = render("422,365 76.01%")
        a = np.asarray(img).copy()
        a[5:12, 30:33] = 255  # e.g. cursor over a digit
        text, known = read_font_text(Image.fromarray(a))
        self.assertIsNone(text)

    def test_no_font_found(self):
        blank = Image.new("RGB", (60, 14), (40, 40, 40))
        self.assertEqual(read_font_text(blank), (None, 0))


if __name__ == "__main__":
    unittest.main()
