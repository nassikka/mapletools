"""Per-machine settings stored as JSON (config.json in the project root)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"


@dataclass
class Region:
    """A box in client-area pixels, remembered with the client size it was picked at."""
    x: int
    y: int
    w: int
    h: int
    ref_w: int
    ref_h: int

    def box_for(self, size: tuple[int, int]) -> tuple[int, int, int, int]:
        """(left, top, right, bottom) for a capture of `size`, scaled if the window was resized."""
        W, H = size
        if (W, H) == (self.ref_w, self.ref_h):
            return (self.x, self.y, self.x + self.w, self.y + self.h)
        sx, sy = W / self.ref_w, H / self.ref_h
        return (round(self.x * sx), round(self.y * sy),
                round((self.x + self.w) * sx), round((self.y + self.h) * sy))


@dataclass
class Config:
    window_title: str = "MapleStory"     # case-insensitive substring of the game window title
    exp_region: Region | None = None
    # "LV. 47" digits (bottom-left). Default fits the 1366x768 client; scales if resized.
    level_region: Region | None = field(default_factory=lambda: Region(320, 740, 44, 20, 1366, 768))
    sample_interval_s: float = 1.0
    recent_window_min: float = 5.0
    ocr_scale: int = 3
    ocr_language: str | None = None      # e.g. "en-US"; None = Windows profile language
    log_dir: str = "logs"                # relative to the project root unless absolute
    overlay_pos: list[int] | None = None
    overlay_alpha: float = 0.92
    path: Path = field(default=DEFAULT_CONFIG_PATH, repr=False, compare=False)

    @property
    def log_path(self) -> Path:
        p = Path(self.log_dir)
        return p if p.is_absolute() else PROJECT_ROOT / p


def load_config(path: Path | str | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    cfg = Config(path=path)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Config)} - {"path"}
        for key, value in data.items():
            if key in known:
                setattr(cfg, key, value)
        for key in ("exp_region", "level_region"):
            if isinstance(getattr(cfg, key), dict):
                setattr(cfg, key, Region(**getattr(cfg, key)))
    return cfg


def save_config(cfg: Config) -> None:
    data = asdict(cfg)
    data.pop("path")
    cfg.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
