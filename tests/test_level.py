import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from maple_tools.level import LevelReader, LevelTracker, extract_glyphs

DATA = Path(__file__).parent / "data"
EIGHT = ".#####./##...##/##...##/.#####./##...##/##...##/.#####."   # made-up shape for tests
NINE = ".#####./##...##/##...##/.######/.....##/##...##/.#####."


def crop_with(glyphs: list[str]) -> Image.Image:
    """Orange strip with white glyphs, 4px apart."""
    img = np.zeros((20, 44, 3), dtype=np.uint8)
    img[:] = (230, 120, 20)
    x = 4
    for g in glyphs:
        rows = g.split("/")
        for y, row in enumerate(rows):
            for dx, c in enumerate(row):
                if c == "#":
                    img[5 + y, x + dx] = 255
        x += len(rows[0]) + 4
    return Image.fromarray(img)


class LevelTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "glyphs.json"
        self.reader = LevelReader(self.path)
        self.real = Image.open(DATA / "level_47.png")

    def test_unknown_until_learned(self):
        self.assertIsNone(self.reader.read(self.real))
        self.assertTrue(self.reader.learn(self.real, 47))
        self.assertEqual(self.reader.read(self.real), 47)
        self.assertEqual(LevelReader(self.path).read(self.real), 47)  # persisted

    def test_levelup_teaches_new_digit(self):
        self.reader.learn(self.real, 47)
        four = extract_glyphs(self.real)[0]
        lt = LevelTracker(self.reader)
        lt.observe(self.real)
        self.assertEqual(lt.range_text(), "47")
        at48 = crop_with([four, EIGHT])
        lt.observe(at48)                                  # 8 unknown: stays 47 until the level-up event
        self.assertEqual(lt.current, 47)
        lt.observe(at48, levelup=True)
        self.assertEqual(lt.range_text(), "47-48")
        self.assertEqual(self.reader.read(at48), 48)      # learned the 8

    def test_does_not_learn_from_contradicting_crop(self):
        self.reader.learn(self.real, 47)
        self.assertFalse(self.reader.learn(self.real, 48))  # '7' is already known
        self.assertEqual(self.reader.read(self.real), 47)

    def test_reset_starts_from_current(self):
        self.reader.learn(self.real, 47)
        lt = LevelTracker(self.reader)
        lt.observe(self.real)
        lt.observe(crop_with([extract_glyphs(self.real)[0], NINE]), levelup=True)  # 48 (unlearnable: 9 != 8)
        self.assertEqual(lt.range_text(), "47-48")
        lt.reset(lt.current)
        self.assertEqual(lt.range_text(), "48")


if __name__ == "__main__":
    unittest.main()
