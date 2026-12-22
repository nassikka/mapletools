"""EXP rate bookkeeping: turns a stream of EXP readings into gains and rates.

Pure logic (no Windows/GUI), driven with explicit timestamps so it is easy to
unit-test. Rules:
  * A reading only counts once the same value was read `confirm` times in a
    row, which filters one-off OCR misreads.
  * A big percent drop is a level-up: the gain across it is
    (rest of the old level) + (progress in the new one). The old level's total
    EXP comes from the display ("a / b") or is estimated as exp / percent.
  * A small drop is an EXP loss (death) and is subtracted, so rates reflect
    real net progress.
  * Time only runs while not paused. After a resume, the next confirmed
    reading becomes the new baseline, so EXP earned while paused is ignored.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .exp_parse import ExpReading


@dataclass(frozen=True)
class Stats:
    started: bool
    paused: bool
    elapsed_s: float
    gained_exp: int
    gained_pct: float
    exp_per_h: float | None          # session average
    pct_per_h: float | None
    recent_exp_per_h: float | None   # over the last `recent_window_s`
    recent_pct_per_h: float | None
    eta_s: float | None              # time to next level at the recent rate
    level_ups: int
    losses: int
    exp: int | None
    percent: float | None
    needed: int | None


class XpTracker:
    MIN_RATE_ELAPSED_S = 15.0   # don't show rates from a few seconds of data
    NEEDED_EST_MIN_PCT = 2.0    # below this, exp/percent is too imprecise
    PCT_TOLERANCE = 0.03        # max gap between shown % and exp/needed (display truncates to 0.01)
    REJECT_OVERRIDE = 8         # identical "inconsistent" reads in a row before trusting them

    def __init__(self, recent_window_s: float = 300.0, confirm: int = 2,
                 levelup_drop_pct: float = 20.0):
        self.recent_window_s = recent_window_s
        self.confirm = max(1, confirm)
        self.levelup_drop_pct = levelup_drop_pct
        self.reset()

    # ----------------------------------------------------------------- state
    def reset(self) -> None:
        self.exp: int | None = None
        self.percent: float | None = None
        self.needed: int | None = None
        self.gained_exp = 0
        self.gained_pct = 0.0
        self.level_ups = 0
        self.losses = 0
        self._seen_exp = False
        self._seen_pct = False
        self._cand_key = None
        self._cand_n = 0
        self._rej_key = None
        self._rej_n = 0
        self.last_reject: str | None = None
        self._needs_baseline = True
        self._started = False
        self._paused = False
        self._active_accum = 0.0
        self._active_since: float | None = None
        self._history: deque[tuple[float, int, float]] = deque()  # (active_t, gained_exp, gained_pct)

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def started(self) -> bool:
        return self._started

    def elapsed(self, now: float) -> float:
        running = (now - self._active_since) if self._active_since is not None else 0.0
        return self._active_accum + running

    def pause(self, now: float) -> None:
        if self._paused:
            return
        self._paused = True
        if self._active_since is not None:
            self._active_accum += now - self._active_since
            self._active_since = None
        self._cand_key, self._cand_n = None, 0

    def resume(self, now: float) -> None:
        if not self._paused:
            return
        self._paused = False
        self._needs_baseline = True  # clock restarts at the next confirmed reading

    # ------------------------------------------------------------------ feed
    def feed(self, r: ExpReading, now: float) -> str | None:
        """Process one reading. Returns 'start', 'gain', 'loss', 'levelup' or None."""
        self.last_reject = None
        if self._paused or not r.ok:
            return None
        self.last_reject = self._reject_reason(r)
        if self.last_reject:
            return None
        key = r.key()
        if key == self._cand_key:
            self._cand_n += 1
        else:
            self._cand_key, self._cand_n = key, 1
        if self._cand_n != self.confirm:  # act exactly once, when it becomes confirmed
            return None

        if self._needs_baseline:
            self._needs_baseline = False
            self.exp, self.percent, self.needed = r.exp, r.percent, None
            self._update_needed(r)
            self._note_seen(r)
            self._started = True
            self._active_since = now
            self._record(now)
            return "start"

        event = self._apply(r)
        if event:
            self._record(now)
        return event

    def _apply(self, r: ExpReading) -> str | None:
        levelup = self._is_levelup(r)
        d_exp: int | None = None
        d_pct: float | None = None

        if levelup:
            if r.percent is not None and self.percent is not None:
                d_pct = (100.0 - self.percent) + r.percent
            if r.exp is not None and self.exp is not None:
                if self.needed and self.needed >= self.exp:
                    d_exp = (self.needed - self.exp) + r.exp
                else:
                    d_exp = r.exp  # old level total unknown: undercount rather than guess
            self.needed = None    # new level, new total
            self.exp = r.exp
            self.percent = r.percent
        else:
            if r.exp is not None:
                if self.exp is not None:
                    d_exp = r.exp - self.exp
                self.exp = r.exp
            if r.percent is not None:
                if self.percent is not None:
                    d_pct = r.percent - self.percent
                self.percent = r.percent

        self._update_needed(r)
        self._note_seen(r)
        if not levelup and not d_exp and not d_pct:
            return None  # no change (possibly just filled in a missing value)

        if d_exp is not None:
            self.gained_exp += d_exp
        if d_pct is not None:
            self.gained_pct += d_pct
        if levelup:
            self.level_ups += 1
            return "levelup"
        if (d_exp is not None and d_exp < 0) or (d_pct is not None and d_pct < 0):
            self.losses += 1
            return "loss"
        return "gain"

    def _reject_reason(self, r: ExpReading) -> str | None:
        """Why `r` should be ignored, or None if it's plausible."""
        if self._seen_exp and self._seen_pct and r.score < 2:
            return "only one of EXP/% readable"  # pairing it with a stale other value skews gains
        if (r.percent is not None and self.percent is not None
                and r.percent < self.percent - self.levelup_drop_pct):
            # a big % drop is either a real level-up or a misread
            return None if self._is_levelup(r) else "% dropped but not a valid level-up"
        if r.exp is not None and r.percent is not None and self.needed:
            expected = r.exp * 100.0 / self.needed
            if abs(expected - r.percent) > self.PCT_TOLERANCE:
                # A misread digit, or our level-total estimate is off. The font reader is
                # exact, so the same value read many times in a row is trusted and the
                # estimate is rebuilt from it, so the tracker can never get stuck.
                if r.key() == self._rej_key:
                    self._rej_n += 1
                else:
                    self._rej_key, self._rej_n = r.key(), 1
                if self._rej_n < self.REJECT_OVERRIDE:
                    return "EXP and % disagree"
                self.needed = None
        return None

    def _is_levelup(self, r: ExpReading) -> bool:
        if r.percent is not None and self.percent is not None:
            if not r.percent < self.percent - self.levelup_drop_pct:
                return False
            if r.exp is not None and self.exp is not None:
                if r.exp >= self.exp:
                    return False  # EXP can't grow while % resets: a misread
                if self.needed and r.percent >= self.NEEDED_EST_MIN_PCT:
                    new_needed = r.exp * 100.0 / r.percent
                    if not 0.9 * self.needed <= new_needed <= 3 * self.needed:
                        return False  # next level's total must be similar or a bit larger
            return True
        if r.exp is not None and self.exp is not None and r.exp < self.exp:
            if self.needed:
                return (self.exp - r.exp) > 0.2 * self.needed
            return r.exp < 0.5 * self.exp
        return False

    def _update_needed(self, r: ExpReading) -> None:
        if r.needed:
            self.needed = r.needed
        elif r.exp is not None and r.percent is not None and r.percent >= self.NEEDED_EST_MIN_PCT:
            self.needed = round(r.exp * 100.0 / r.percent)

    def _note_seen(self, r: ExpReading) -> None:
        self._seen_exp |= r.exp is not None
        self._seen_pct |= r.percent is not None

    def _record(self, now: float) -> None:
        t = self.elapsed(now)
        self._history.append((t, self.gained_exp, self.gained_pct))
        cutoff = t - self.recent_window_s
        while len(self._history) >= 2 and self._history[1][0] <= cutoff:
            self._history.popleft()

    # ----------------------------------------------------------------- stats
    def stats(self, now: float) -> Stats:
        el = self.elapsed(now)
        enough = self._started and el >= self.MIN_RATE_ELAPSED_S

        def per_h(gain: float, seen: bool, seconds: float) -> float | None:
            return gain / seconds * 3600.0 if (enough and seen and seconds > 0) else None

        exp_h = per_h(self.gained_exp, self._seen_exp, el)
        pct_h = per_h(self.gained_pct, self._seen_pct, el)
        recent_exp_h, recent_pct_h = exp_h, pct_h
        start = el - self.recent_window_s
        if enough and start > 0:
            base = None
            for point in self._history:
                if point[0] <= start:
                    base = point
                else:
                    break
            if base is not None:
                w = self.recent_window_s
                recent_exp_h = per_h(self.gained_exp - base[1], self._seen_exp, w)
                recent_pct_h = per_h(self.gained_pct - base[2], self._seen_pct, w)

        eta = None
        pct_rate = recent_pct_h or pct_h
        exp_rate = recent_exp_h or exp_h
        if self.percent is not None and pct_rate and pct_rate > 0:
            eta = (100.0 - self.percent) / pct_rate * 3600.0
        elif self.exp is not None and self.needed and exp_rate and exp_rate > 0:
            eta = max(0, self.needed - self.exp) / exp_rate * 3600.0

        return Stats(
            started=self._started, paused=self._paused, elapsed_s=el,
            gained_exp=self.gained_exp, gained_pct=self.gained_pct,
            exp_per_h=exp_h, pct_per_h=pct_h,
            recent_exp_per_h=recent_exp_h, recent_pct_per_h=recent_pct_h,
            eta_s=eta, level_ups=self.level_ups, losses=self.losses,
            exp=self.exp, percent=self.percent, needed=self.needed,
        )
