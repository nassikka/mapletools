"""Named EXP/h measurements the user saves to compare spots/setups ("Hunting grounds 1, solo").

Stored as a small CSV (measurements.csv in the project root) so it also opens in Excel.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path

from .config import PROJECT_ROOT

DEFAULT_PATH = PROJECT_ROOT / "measurements.csv"


@dataclass
class Measurement:
    name: str
    level: str                 # "47", or "47-48" if leveled during the measurement; "" if unknown
    saved_at: str              # ISO date-time
    duration_s: float
    exp_per_h: float | None
    pct_per_h: float | None
    gained_exp: int
    level_ups: int
    meso_per_h: float | None = None   # None if the inventory wasn't seen long enough


_FIELDS = [f.name for f in fields(Measurement)]


def _opt_float(s: str) -> float | None:
    return float(s) if s not in ("", "None") else None


def load(path: Path = DEFAULT_PATH) -> list[Measurement]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [Measurement(
            name=row["name"], level=row.get("level") or "", saved_at=row["saved_at"],
            duration_s=float(row["duration_s"]),
            exp_per_h=_opt_float(row["exp_per_h"]), pct_per_h=_opt_float(row["pct_per_h"]),
            gained_exp=int(row["gained_exp"]), level_ups=int(row["level_ups"]),
            meso_per_h=_opt_float(row.get("meso_per_h") or ""),
        ) for row in csv.DictReader(f)]


def save_all(items: list[Measurement], path: Path = DEFAULT_PATH) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=_FIELDS)
        w.writeheader()
        for m in items:
            row = asdict(m)
            row["exp_per_h"] = "" if m.exp_per_h is None else round(m.exp_per_h)
            row["pct_per_h"] = "" if m.pct_per_h is None else round(m.pct_per_h, 2)
            row["duration_s"] = round(m.duration_s)
            row["meso_per_h"] = "" if m.meso_per_h is None else round(m.meso_per_h)
            w.writerow(row)


def add(m: Measurement, path: Path = DEFAULT_PATH) -> None:
    items = load(path)
    items.append(m)
    save_all(items, path)


def from_stats(name: str, stats, level: str = "", meso_per_h: float | None = None) -> Measurement:
    """Build a measurement from rate.Stats (session averages)."""
    return Measurement(
        name=name.strip(), level=level.strip(), saved_at=datetime.now().isoformat(timespec="minutes"),
        duration_s=stats.elapsed_s, exp_per_h=stats.exp_per_h, pct_per_h=stats.pct_per_h,
        gained_exp=stats.gained_exp, level_ups=stats.level_ups, meso_per_h=meso_per_h,
    )
