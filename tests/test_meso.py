import tempfile
import unittest
from pathlib import Path

from PIL import Image

from maple_tools.meso import MesoReader, MesoTracker

DATA = Path(__file__).parent / "data"


def screen_with_inventory(x: int, y: int) -> Image.Image:
    """A game-sized frame with the real inventory meso strip pasted at (x, y)."""
    frame = Image.new("RGB", (1366, 768), (90, 140, 200))
    frame.paste(Image.open(DATA / "inventory_mesos_1058310.png"), (x, y))
    return frame


class MesoReaderTest(unittest.TestCase):
    def setUp(self):
        self.reader = MesoReader(glyphs_path=Path(tempfile.mkdtemp()) / "g.json")

    def test_no_inventory(self):
        self.assertEqual(self.reader.read(Image.new("RGB", (1366, 768), (90, 140, 200))).status,
                         "no_inventory")

    def test_unknown_until_taught_then_found_anywhere(self):
        first = self.reader.read(screen_with_inventory(955, 555))
        self.assertEqual(first.status, "unknown_digits")
        self.assertIsNone(self.reader.learn(first.field, 1058310))
        for x, y in [(955, 555), (0, 0), (1150, 730), (400, 300)]:   # the window moved
            r = self.reader.read(screen_with_inventory(x, y))
            self.assertEqual((r.status, r.value), ("ok", 1058310), (x, y))

    def test_learn_rejects_wrong_amounts(self):
        field = self.reader.read(screen_with_inventory(10, 10)).field
        self.assertIn("characters", self.reader.learn(field, 58310))      # wrong length
        self.assertIsNone(self.reader.learn(field, 1058310))
        self.assertIn("already learned", self.reader.learn(field, 1058311))
        self.assertEqual(self.reader.known_digits(), "01358")


class MesoReaderSharingTest(unittest.TestCase):
    def test_picks_up_digits_taught_by_another_instance(self):
        path = Path(tempfile.mkdtemp()) / "g.json"
        running, teacher = MesoReader(glyphs_path=path), MesoReader(glyphs_path=path)
        screen = screen_with_inventory(100, 100)
        self.assertEqual(running.read(screen).status, "unknown_digits")
        teacher.learn(teacher.read(screen).field, 1058310)
        self.assertEqual(running.read(screen).value, 1058310)


class MesoTrackerTest(unittest.TestCase):
    def test_rate_from_sporadic_reads(self):
        mt = MesoTracker()
        mt.feed(1_000_000, 0)
        self.assertIsNone(mt.base)                    # needs confirmation
        self.assertTrue(mt.feed(1_000_000, 1))
        mt.feed(1_050_000, 1800)                      # inventory opened again 30 min later
        mt.feed(1_050_000, 1801)
        self.assertEqual(mt.gained, 50_000)
        self.assertAlmostEqual(mt.per_h, 50_000 / 1800 * 3600)

    def test_single_glitch_ignored_and_short_span_has_no_rate(self):
        mt = MesoTracker()
        mt.feed(500, 0); mt.feed(500, 1)
        mt.feed(999999, 2)                            # one-off
        mt.feed(600, 10); mt.feed(600, 11)
        self.assertEqual(mt.gained, 100)
        self.assertIsNone(mt.per_h)                   # under a minute

    def test_spending_counts_as_negative(self):
        mt = MesoTracker()
        mt.feed(10_000, 0); mt.feed(10_000, 1)
        mt.feed(4_000, 600); mt.feed(4_000, 601)      # bought potions
        self.assertEqual(mt.gained, -6_000)


if __name__ == "__main__":
    unittest.main()
