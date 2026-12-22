import tempfile
import unittest
from pathlib import Path

from maple_tools import measurements as M
from maple_tools.rate import Stats


def stats(exp_h, pct_h, elapsed=600.0):
    return Stats(started=True, paused=False, elapsed_s=elapsed, gained_exp=1234, gained_pct=1.0,
                 exp_per_h=exp_h, pct_per_h=pct_h, recent_exp_per_h=None, recent_pct_per_h=None,
                 eta_s=None, level_ups=0, losses=0, exp=None, percent=None, needed=None)


class MeasurementsTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "m.csv"

    def test_missing_file_is_empty(self):
        self.assertEqual(M.load(self.path), [])

    def test_add_and_load_roundtrip(self):
        M.add(M.from_stats(" Hunting grounds 1, solo ", stats(123456.7, 22.271)), self.path)
        M.add(M.from_stats("Percent-only spot", stats(None, 5.5)), self.path)
        items = M.load(self.path)
        self.assertEqual([m.name for m in items], ["Hunting grounds 1, solo", "Percent-only spot"])
        self.assertEqual(items[0].exp_per_h, 123457)
        self.assertAlmostEqual(items[0].pct_per_h, 22.27)
        self.assertEqual(items[0].duration_s, 600)
        self.assertIsNone(items[1].exp_per_h)

    def test_level_saved_and_old_files_still_load(self):
        M.add(M.from_stats("spot", stats(1, 1), level="47-48"), self.path)
        self.assertEqual(M.load(self.path)[0].level, "47-48")
        old = self.path.with_name("old.csv")
        old.write_text("name,saved_at,duration_s,exp_per_h,pct_per_h,gained_exp,level_ups\n"
                       "x,2026-12-14T22:05,600,1000,1.5,10,0\n", encoding="utf-8")
        self.assertEqual(M.load(old)[0].level, "")

    def test_save_all_replaces(self):
        M.add(M.from_stats("a", stats(1, 1)), self.path)
        M.add(M.from_stats("b", stats(2, 2)), self.path)
        M.save_all([m for m in M.load(self.path) if m.name != "a"], self.path)
        self.assertEqual([m.name for m in M.load(self.path)], ["b"])


if __name__ == "__main__":
    unittest.main()
