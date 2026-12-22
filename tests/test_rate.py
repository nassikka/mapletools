import unittest

from maple_tools.exp_parse import ExpReading
from maple_tools.rate import XpTracker


def R(exp=None, pct=None, needed=None):
    return ExpReading(exp=exp, percent=pct, needed=needed)


class XpTrackerTest(unittest.TestCase):
    def feed_twice(self, tr, reading, t):
        """Readings must repeat to be confirmed (confirm=2)."""
        tr.feed(reading, t)
        return tr.feed(reading, t + 0.5)

    def test_baseline_needs_confirmation(self):
        tr = XpTracker()
        self.assertIsNone(tr.feed(R(1000, 10.0), 0))
        self.assertFalse(tr.started)
        self.assertEqual(tr.feed(R(1000, 10.0), 1), "start")
        self.assertTrue(tr.started)

    def test_gain_and_session_rate(self):
        tr = XpTracker()
        self.feed_twice(tr, R(1000, 10.0), 0)          # clock starts at t=0.5
        self.assertEqual(self.feed_twice(tr, R(2000, 20.0), 1800), "gain")
        s = tr.stats(3600.5)
        self.assertEqual(s.gained_exp, 1000)
        self.assertAlmostEqual(s.gained_pct, 10.0)
        self.assertAlmostEqual(s.exp_per_h, 1000.0)
        self.assertAlmostEqual(s.pct_per_h, 10.0)
        # 80% left at 10%/h -> 8h
        self.assertAlmostEqual(s.eta_s, 8 * 3600, delta=1)

    def test_single_glitch_is_ignored(self):
        tr = XpTracker()
        self.feed_twice(tr, R(1000, 10.0), 0)
        tr.feed(R(9999999, 99.0), 5)                     # one-off misread
        self.feed_twice(tr, R(1100, 11.0), 10)
        self.assertEqual(tr.gained_exp, 100)
        self.assertEqual(tr.level_ups, 0)

    def test_levelup_uses_estimated_level_total(self):
        tr = XpTracker()
        self.feed_twice(tr, R(9000, 90.0), 0)            # level total ~ 10000
        self.assertEqual(self.feed_twice(tr, R(500, 4.0), 60), "levelup")
        self.assertEqual(tr.level_ups, 1)
        self.assertEqual(tr.gained_exp, 1000 + 500)
        self.assertAlmostEqual(tr.gained_pct, 10.0 + 4.0)

    def test_levelup_with_displayed_total(self):
        tr = XpTracker()
        self.feed_twice(tr, R(48000, 96.0, needed=50000), 0)
        self.feed_twice(tr, R(1000, 1.67, needed=60000), 30)
        self.assertEqual(tr.gained_exp, 2000 + 1000)
        self.assertEqual(tr.needed, 60000)

    def test_death_loss_is_subtracted(self):
        tr = XpTracker()
        self.feed_twice(tr, R(5000, 50.0), 0)
        self.assertEqual(self.feed_twice(tr, R(4000, 40.0), 10), "loss")
        self.assertEqual(tr.gained_exp, -1000)
        self.assertEqual(tr.losses, 1)
        self.assertEqual(tr.level_ups, 0)

    def test_percent_only_display(self):
        tr = XpTracker()
        self.feed_twice(tr, R(pct=10.0), 0)
        self.feed_twice(tr, R(pct=15.5), 600)
        s = tr.stats(1800.5)
        self.assertIsNone(s.exp_per_h)
        self.assertAlmostEqual(s.pct_per_h, 11.0)

    def test_missing_value_does_not_lose_gain(self):
        tr = XpTracker()
        self.feed_twice(tr, R(1000, 10.0), 0)
        self.feed_twice(tr, R(None, 10.5), 5)            # exp unreadable for a moment
        self.feed_twice(tr, R(1200, 12.0), 10)
        self.assertEqual(tr.gained_exp, 200)
        self.assertAlmostEqual(tr.gained_pct, 2.0)

    def test_pause_excludes_time_and_exp(self):
        tr = XpTracker()
        self.feed_twice(tr, R(1000, 10.0), 0)            # starts at 0.5
        self.feed_twice(tr, R(2000, 20.0), 100)
        tr.pause(100.5)                                  # 100s active
        self.feed_twice(tr, R(5000, 50.0), 200)          # ignored while paused
        tr.resume(300)
        self.assertEqual(self.feed_twice(tr, R(6000, 60.0), 300), "start")   # rebase, no gain
        self.feed_twice(tr, R(7000, 70.0), 400)          # +1000
        s = tr.stats(400.5)
        self.assertEqual(s.gained_exp, 2000)
        self.assertAlmostEqual(s.elapsed_s, 200.0)

    def test_recent_window_rate(self):
        tr = XpTracker(recent_window_s=600)
        self.feed_twice(tr, R(0, 0.0), -0.5)             # starts at t=0
        self.feed_twice(tr, R(10000, 10.0), 599.5)       # slow first 10 min: +10000
        self.feed_twice(tr, R(40000, 40.0), 1199.5)      # fast last 10 min: +30000
        s = tr.stats(1200)
        self.assertAlmostEqual(s.exp_per_h, 40000 / 1200 * 3600)
        self.assertAlmostEqual(s.recent_exp_per_h, 30000 / 600 * 3600)

    def test_no_rates_before_enough_data(self):
        tr = XpTracker()
        self.feed_twice(tr, R(1000, 10.0), 0)
        self.feed_twice(tr, R(1100, 11.0), 3)
        self.assertIsNone(tr.stats(5).exp_per_h)

    def test_rejects_inconsistent_exp_and_percent(self):
        # Seen live: % digit misread (72.82 instead of ~72.77) produced a fake loss.
        tr = XpTracker()
        self.feed_twice(tr, R(404627, 72.77), 0)          # level total ~556,000
        self.assertIsNone(self.feed_twice(tr, R(404627, 72.82), 5))
        self.feed_twice(tr, R(404810, 72.80), 10)
        self.assertEqual(tr.losses, 0)
        self.assertEqual(tr.gained_exp, 183)

    def test_partial_reads_ignored_once_both_values_seen(self):
        tr = XpTracker()
        self.feed_twice(tr, R(404270, 72.75), 0)
        self.assertIsNone(self.feed_twice(tr, R(None, 72.81), 5))
        self.assertEqual(tr.percent, 72.75)

    def test_rejects_fake_levelup_from_misread(self):
        # Seen live: '417,714 [75.17%]' misread as '2417714 [5.17%]' added ~2.5M phantom EXP.
        tr = XpTracker()
        self.feed_twice(tr, R(417555, 75.15), 0)
        self.assertIsNone(self.feed_twice(tr, R(2417714, 5.17), 5))
        self.assertEqual(tr.level_ups, 0)
        self.assertEqual(tr.losses, 0)
        self.feed_twice(tr, R(417714, 75.17), 10)
        self.assertEqual(tr.gained_exp, 159)

    def test_rejects_levelup_with_implausible_new_total(self):
        tr = XpTracker()
        self.feed_twice(tr, R(9000, 90.0), 0)             # level total 10,000
        self.assertIsNone(self.feed_twice(tr, R(5000, 5.0), 5))   # implies 100,000: misread
        self.assertEqual(tr.level_ups, 0)

    def test_persistent_inconsistent_value_is_eventually_trusted(self):
        tr = XpTracker()
        self.feed_twice(tr, R(1000, 10.0), 0)             # estimate: total 10,000
        tr.needed = 9000                                  # pretend the estimate went stale
        for i in range(XpTracker.REJECT_OVERRIDE - 1):
            self.assertIsNone(tr.feed(R(1100, 11.0), 1 + i))
            self.assertEqual(tr.last_reject, "EXP and % disagree")
        tr.feed(R(1100, 11.0), 20)
        tr.feed(R(1100, 11.0), 21)
        self.assertIsNone(tr.last_reject)
        self.assertEqual(tr.gained_exp, 100)
        self.assertEqual(tr.needed, 10000)

    def test_reset(self):
        tr = XpTracker()
        self.feed_twice(tr, R(1000, 10.0), 0)
        self.feed_twice(tr, R(2000, 20.0), 30)
        tr.reset()
        self.assertFalse(tr.started)
        self.assertEqual(tr.gained_exp, 0)


if __name__ == "__main__":
    unittest.main()
