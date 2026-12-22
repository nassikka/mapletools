"""EXP/h tracker: captures the game window, OCRs the EXP text, shows rates in a small overlay.

Run from the project root (or use xp.bat; on Linux xp.sh and .venv/bin/python):
    .venv\\Scripts\\python -m maple_tools.xp_tracker              overlay (picks a region on first run)
    .venv\\Scripts\\python -m maple_tools.xp_tracker run --demo   overlay with fake data, no game needed
    .venv\\Scripts\\python -m maple_tools.xp_tracker select       choose the EXP text region
    .venv\\Scripts\\python -m maple_tools.xp_tracker test         read once, save debug images
    .venv\\Scripts\\python -m maple_tools.xp_tracker windows      list window titles
"""
from __future__ import annotations

import argparse
import csv
import os
import queue
import random
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

from PIL import Image

from .capture import WindowInfo, capture_client, find_window, find_windows, is_window, list_windows
from .config import PROJECT_ROOT, Config, load_config, save_config
from .exp_parse import ExpReading, parse_exp_text
from .ocr import TextOcr, create_ocr, ocr_variants, read_exp
from .rate import XpTracker
from . import measurements
from .level import LevelReader, LevelTracker
from .meso import MesoReader, MesoTracker
from .measurements_ui import ask_name, show_measurements, teach_meso_dialog
from .region_select import select_region

BG, EDGE, FG, DIM, ACCENT, GOOD, BAD = (
    "#15171c", "#2a2e36", "#e8e8e8", "#8a8f98", "#f5c542", "#6fcf97", "#eb5757")
STALE_AFTER_S = 10.0


# ---------------------------------------------------------------- formatting
def fmt_num(n: float | None, signed: bool = False) -> str:
    if n is None:
        return "-"
    sign = "-" if n < 0 else ("+" if signed else "")
    a = abs(n)
    for div, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            v = a / div
            return f"{sign}{v:.0f}{suffix}" if v >= 100 else f"{sign}{v:.1f}{suffix}" if v >= 10 \
                else f"{sign}{v:.2f}{suffix}"
    return f"{sign}{a:.0f}"


def fmt_pct(p: float | None, signed: bool = False) -> str:
    if p is None:
        return "-"
    return f"{p:+.2f}%" if signed else f"{p:.2f}%"


def fmt_dur(seconds: float | None) -> str:
    if seconds is None or seconds < 0 or seconds > 999 * 3600:
        return "-"
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def fmt_reading(r: ExpReading) -> str:
    parts = []
    if r.exp is not None:
        parts.append(f"{r.exp:,}")
    if r.percent is not None:
        parts.append(f"{r.percent:.2f}%")
    return "  ".join(parts) or "-"


# ------------------------------------------------------------------- sources
class Sampler(threading.Thread):
    """Background thread: capture -> crop -> OCR, posting results to a queue."""

    def __init__(self, cfg: Config, out: queue.Queue, meso_reader: MesoReader | None = None):
        super().__init__(daemon=True, name="sampler")
        self.cfg, self.out = cfg, out
        self.meso_reader = meso_reader  # shared with the UI thread, which teaches it new digits
        self.stop_event = threading.Event()
        self._win: WindowInfo | None = None

    def run(self) -> None:
        try:
            ocr = create_ocr(self.cfg.ocr_language)
        except Exception as e:  # noqa: BLE001 - surface any OCR init problem in the overlay
            self.out.put(("error", f"OCR unavailable: {e}"))
            return
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                self._tick(ocr)
            except Exception as e:  # noqa: BLE001 - keep sampling through transient failures
                self.out.put(("error", f"{type(e).__name__}: {e}"))
            self.stop_event.wait(max(0.05, self.cfg.sample_interval_s - (time.monotonic() - started)))

    def _tick(self, ocr: TextOcr) -> None:
        region = self.cfg.exp_region
        if region is None:
            self.out.put(("error", "No EXP region set. Right-click > Select EXP region"))
            return
        if self._win is None or not is_window(self._win.hwnd):
            self._win = find_window(self.cfg.window_title)
        if self._win is None:
            self.out.put(("error", f"Game window not found (title contains '{self.cfg.window_title}')"))
            return
        t = time.monotonic()
        img = capture_client(self._win.hwnd)
        if img is None:
            self.out.put(("error", "Game window is minimized"))
            return
        crop = img.crop(region.box_for(img.size))
        reading, _ = read_exp(crop, ocr, self.cfg.ocr_scale)
        lv = self.cfg.level_region
        level_crop = img.crop(lv.box_for(img.size)) if lv else None
        self.out.put(("reading", reading, t, crop, level_crop))
        if self.meso_reader is not None:
            self.out.put(("meso", self.meso_reader.read(img), t))


class DemoSampler(threading.Thread):
    """Fake EXP stream (with level-ups and the odd OCR glitch) to try the overlay without the game."""

    def __init__(self, cfg: Config, out: queue.Queue):
        super().__init__(daemon=True, name="demo-sampler")
        self.cfg, self.out = cfg, out
        self.stop_event = threading.Event()

    def run(self) -> None:
        rng = random.Random()
        needed, exp = 150_000, 120_000
        while not self.stop_event.is_set():
            if rng.random() < 0.5:
                exp += rng.randint(800, 2500)
            if exp >= needed:
                exp -= needed
                needed = int(needed * 1.15)
            r = ExpReading(exp, round(exp * 100 / needed, 2), raw="demo")
            if rng.random() < 0.05:
                r = ExpReading(rng.randint(0, 10**7), round(rng.uniform(0, 100), 2), raw="demo glitch")
            self.out.put(("reading", r, time.monotonic()))
            self.stop_event.wait(self.cfg.sample_interval_s)


# ----------------------------------------------------------------------- log
class SessionLog:
    """One CSV per session in the log folder, a row per EXP change."""
    FIELDS = ["time", "elapsed_s", "event", "exp", "percent", "gained_exp", "gained_pct", "level_ups"]

    def __init__(self, folder: Path):
        self.folder = folder
        self.path: Path | None = None
        self._file = None
        self._writer = None

    def write(self, event: str, tracker: XpTracker, now: float) -> None:
        if self._file is None:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.path = self.folder / f"xp_{datetime.now():%Y%m%d_%H%M%S}.csv"
            self._file = self.path.open("w", newline="", encoding="utf-8")
            self._writer = csv.DictWriter(self._file, fieldnames=self.FIELDS)
            self._writer.writeheader()
        self._writer.writerow({
            "time": datetime.now().isoformat(timespec="seconds"),
            "elapsed_s": round(tracker.elapsed(now), 1),
            "event": event,
            "exp": tracker.exp,
            "percent": tracker.percent,
            "gained_exp": tracker.gained_exp,
            "gained_pct": round(tracker.gained_pct, 2),
            "level_ups": tracker.level_ups,
        })
        self._file.flush()

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = self._writer = None


class ReadLog:
    """Diagnostics: every raw read and its outcome, plus crops of the bad ones (debug/)."""
    MAX_IMAGES = 300

    def __init__(self, folder: Path):
        self.images = folder / "misreads"
        self.images.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"reads_{datetime.now():%Y%m%d_%H%M%S}.csv"
        self._file = self.path.open("w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._writer.writerow(["time", "raw", "exp", "percent", "outcome"])
        self._saved = 0

    def write(self, r: ExpReading, outcome: str, crop: Image.Image | None) -> None:
        now = datetime.now()
        self._writer.writerow([now.isoformat(timespec="milliseconds"), r.raw, r.exp, r.percent, outcome])
        self._file.flush()
        bad = outcome.startswith(("unreadable", "rejected"))
        if bad and crop is not None and self._saved < self.MAX_IMAGES:
            crop.save(self.images / f"{now:%H%M%S_%f}_{outcome.split(':')[0]}.png")
            self._saved += 1

    def close(self) -> None:
        self._file.close()


# ------------------------------------------------------------------- overlay
class TrackerApp:
    def __init__(self, cfg: Config, demo: bool = False):
        self.cfg, self.demo = cfg, demo
        self.root = tk.Tk()
        self.tracker = XpTracker(recent_window_s=cfg.recent_window_min * 60)
        self.queue: queue.Queue = queue.Queue()
        self.meso_reader = None if demo else MesoReader()
        self.meso = MesoTracker()
        self._meso_field = None      # latest inventory number crop, for teaching digits
        self._meso_unknown = False
        self.sampler = DemoSampler(cfg, self.queue) if demo else Sampler(cfg, self.queue, self.meso_reader)
        self.log = None if demo else SessionLog(cfg.log_path)
        self.read_log = None if demo else ReadLog(PROJECT_ROOT / "debug")
        self.status = ("Starting...", DIM)
        self._last_ok: float | None = None
        self._preview_ocr: TextOcr | None = None
        self._last_measurement_name = ""
        self.level = LevelTracker(LevelReader())
        self._drag = (0, 0)
        self._build()

    def _build(self) -> None:
        root = self.root
        root.title("XP Tracker")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", self.cfg.overlay_alpha)
        root.configure(bg=EDGE)
        root.report_callback_exception = self._on_callback_error
        root.protocol("WM_DELETE_WINDOW", self.quit)  # Alt+F4 / WM_CLOSE still saves and logs

        frame = tk.Frame(root, bg=BG, padx=12, pady=8)
        frame.pack(padx=1, pady=1)
        mono = ("Consolas", 10)

        def row(r: int, label: str, font=mono, fg=FG) -> tk.Label:
            tk.Label(frame, text=label, fg=DIM, bg=BG, font=mono).grid(row=r, column=0, sticky="w")
            value = tk.Label(frame, text="-", fg=fg, bg=BG, font=font)
            value.grid(row=r, column=1, sticky="e")
            return value

        title = "EXP/h" + ("  (demo)" if self.demo else "")
        self.v_rate = row(0, title, font=("Consolas", 18, "bold"), fg=ACCENT)
        self.v_recent = row(1, f"last {self.cfg.recent_window_min:g}m")
        self.v_pct = row(2, "%/h")
        self.v_gained = row(3, "gained")
        self.v_time = row(4, "time")
        self.v_eta = row(5, "next level")
        self.v_meso = row(6, "mesos")
        self.v_status = tk.Label(frame, text="", fg=DIM, bg=BG, font=("Segoe UI", 8),
                                 anchor="w", justify="left", wraplength=250)
        self.v_status.grid(row=7, column=0, columnspan=2, sticky="we", pady=(6, 0))
        frame.columnconfigure(1, minsize=170)

        self.menu = tk.Menu(root, tearoff=0)
        self.menu.add_command(label="Pause", command=self.toggle_pause)
        self.menu.add_command(label="Reset session", command=self.reset)
        self.menu.add_separator()
        self.menu.add_command(label="Save measurement...", command=self.save_measurement)
        self.menu.add_command(label="Saved measurements...", command=self.view_measurements)
        self.menu.add_command(label="Teach meso digits...", command=self.teach_meso)
        self.menu.add_separator()
        self.menu.add_command(label="Select EXP region...", command=self.select_region)
        self.menu.add_command(label="Open logs folder", command=self.open_logs)
        self.menu.add_separator()
        self.menu.add_command(label="Quit", command=self.quit)

        root.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        root.bind("<ButtonPress-1>", self._drag_start)
        root.bind("<B1-Motion>", self._drag_move)
        root.bind("p", lambda _e: self.toggle_pause())
        root.bind("r", lambda _e: self.reset())
        root.bind("q", lambda _e: self.quit())

        if self.cfg.overlay_pos:
            x, y = self.cfg.overlay_pos
        else:
            x, y = root.winfo_screenwidth() - 320, 40
        root.geometry(f"+{x}+{y}")

    # ------------------------------------------------------------ events
    def _drag_start(self, e) -> None:
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())
        if sys.platform != "win32":
            self.root.focus_force()  # X11 never focuses a borderless window by itself; p/r/q need it

    def _drag_move(self, e) -> None:
        self.root.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _on_callback_error(self, exc, val, tb) -> None:
        if issubclass(exc, KeyboardInterrupt):  # Ctrl+C in the console
            self.quit()
            return
        traceback.print_exception(exc, val, tb)

    def toggle_pause(self) -> None:
        now = time.monotonic()
        if self.tracker.paused:
            self.tracker.resume(now)
            self.menu.entryconfigure(0, label="Pause")
        else:
            self.tracker.pause(now)
            self.menu.entryconfigure(0, label="Resume")

    def reset(self) -> None:
        self._print_summary()
        self.tracker.reset()
        self.level.reset(self.level.current)  # new session starts at the current level
        self.meso.reset()
        if self.log:
            self.log.close()  # next event starts a new CSV
        self.menu.entryconfigure(0, label="Pause")

    def select_region(self) -> None:
        win = find_window(self.cfg.window_title)
        img = capture_client(win.hwnd) if win else None
        if img is None:
            messagebox.showwarning(
                "XP Tracker", f"Couldn't capture a window whose title contains "
                f"'{self.cfg.window_title}'.\nIs the game running and not minimized?", parent=self.root)
            return
        if self._preview_ocr is None:
            self._preview_ocr = create_ocr(self.cfg.ocr_language)
        region = select_region(self.root, img, self._preview_ocr, self.cfg.exp_region)
        if region is not None:
            self.cfg.exp_region = region
            save_config(self.cfg)
            self.reset()

    def save_measurement(self) -> None:
        s = self.tracker.stats(time.monotonic())
        if s.exp_per_h is None and s.pct_per_h is None:
            messagebox.showinfo("XP Tracker", "No EXP/h yet. Let it measure for a bit first.",
                                parent=self.root)
            return
        summary = (f"{fmt_num(s.exp_per_h)} EXP/h   {fmt_pct(s.pct_per_h)}/h   "
                   f"over {fmt_dur(s.elapsed_s)}")
        answer = ask_name(self.root, summary, default=self._last_measurement_name,
                          level=self.level.range_text())
        if answer:
            name, level = answer
            measurements.add(measurements.from_stats(name, s, level, meso_per_h=self.meso.per_h))
            self._last_measurement_name = name
            self.status = (f"Saved '{name}'", GOOD)

    def view_measurements(self) -> None:
        show_measurements(self.root)

    def open_logs(self) -> None:
        self.cfg.log_path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(self.cfg.log_path)
            return
        try:
            subprocess.Popen(["xdg-open", str(self.cfg.log_path)])
        except OSError:
            messagebox.showinfo("XP Tracker", f"Logs are in {self.cfg.log_path}", parent=self.root)

    def quit(self) -> None:
        self.sampler.stop_event.set()
        self.cfg.overlay_pos = [self.root.winfo_x(), self.root.winfo_y()]
        save_config(self.cfg)
        self._print_summary()
        if self.log:
            self.log.close()
        if self.read_log:
            self.read_log.close()
        self.root.destroy()

    # ------------------------------------------------------------- loop
    def _poll(self) -> None:
        try:
            while True:
                self._handle(self.queue.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _handle(self, item: tuple) -> None:
        kind = item[0]
        if kind == "reading":
            r, t = item[1], item[2]
            crop = item[3] if len(item) > 3 else None
            level_crop = item[4] if len(item) > 4 else None
            event = None
            if not r.ok:
                outcome = "unreadable"
                self.status = ("EXP text unreadable (covered by something?)", BAD)
            else:
                event = self.tracker.feed(r, t)
                if self.tracker.last_reject:
                    outcome = f"rejected: {self.tracker.last_reject}"
                    self.status = (f"Ignoring misread {fmt_reading(r)}: {self.tracker.last_reject}", ACCENT)
                else:
                    outcome = event or "ok"
                    self._last_ok = t
                    self.status = (f"reading {fmt_reading(r)}", DIM)
                if event and self.log:
                    self.log.write(event, self.tracker, t)
            self.level.observe(level_crop, levelup=event == "levelup")
            if self.read_log:
                self.read_log.write(r, outcome, crop)
        elif kind == "meso":
            self._handle_meso(item[1], item[2])
        else:
            self.status = (item[1], BAD)

    def _refresh(self) -> None:
        now = time.monotonic()
        s = self.tracker.stats(now)
        self.v_rate["text"] = fmt_num(s.exp_per_h) if s.exp_per_h is not None else fmt_pct(s.pct_per_h)
        self.v_recent["text"] = f"{fmt_num(s.recent_exp_per_h)}  {fmt_pct(s.recent_pct_per_h)}"
        self.v_pct["text"] = fmt_pct(s.pct_per_h)
        self.v_gained["text"] = (f"{fmt_num(s.gained_exp, signed=True)}  {fmt_pct(s.gained_pct, signed=True)}"
                                 if s.started else "-")
        lv = self.level.range_text()
        self.v_time["text"] = fmt_dur(s.elapsed_s) + (f"  lv {lv}" if lv else
                                                      f"  lv+{s.level_ups}" if s.level_ups else "")
        self.v_eta["text"] = fmt_dur(s.eta_s)
        self.v_meso["text"] = self._meso_text()

        text, color = self.status
        if s.paused:
            text, color = "Paused - right-click > Resume", ACCENT
        elif color == DIM and self._last_ok is not None and now - self._last_ok > STALE_AFTER_S:
            text, color = f"No good reading for {now - self._last_ok:.0f}s", BAD
        elif color == DIM and not s.started:
            text = "Waiting for a stable reading..."
        self.v_status.configure(text=text, fg=color)
        self.root.after(500, self._refresh)

    def _handle_meso(self, m, t: float) -> None:
        if m.field is not None:
            self._meso_field = m.field
        if m.status != "no_inventory":  # keep the "teach me" prompt while the inventory is closed
            self._meso_unknown = m.status == "unknown_digits"
        if m.status == "ok" and not self.tracker.paused:
            self.meso.feed(m.value, self.tracker.elapsed(t))

    def _meso_text(self) -> str:
        if self._meso_unknown:
            return "new digit: teach me"
        if self.meso.base is None:
            return "open inventory" if self.meso_reader else "-"
        gained = fmt_num(self.meso.gained, signed=True)
        rate = self.meso.per_h
        return f"{gained}  {fmt_num(rate)}/h" if rate is not None else f"{gained}  (measuring)"

    def teach_meso(self) -> None:
        if self.meso_reader is None:
            return
        if self._meso_field is None:
            messagebox.showinfo("XP Tracker", "Open the inventory first so I can see the mesos.",
                                parent=self.root)
            return
        teach_meso_dialog(self.root, self.meso_reader, self._meso_field)

    def _print_summary(self) -> None:
        if not self.tracker.started:
            return
        s = self.tracker.stats(time.monotonic())
        print(f"Session {fmt_dur(s.elapsed_s)} | gained {fmt_num(s.gained_exp, signed=True)} EXP "
              f"({fmt_pct(s.gained_pct, signed=True)}) | {fmt_num(s.exp_per_h)} EXP/h | "
              f"{fmt_pct(s.pct_per_h)}/h | level-ups {s.level_ups} | losses {s.losses}")
        if self.meso.gained is not None:
            print(f"Mesos {fmt_num(self.meso.gained, signed=True)} over {fmt_dur(self.meso.span_s)} "
                  f"| {fmt_num(self.meso.per_h)} mesos/h")
        if self.log and self.log.path:
            print(f"Log: {self.log.path}")

    def run(self) -> None:
        self.sampler.start()
        self.root.after(100, self._poll)
        self.root.after(300, self._refresh)
        self.root.mainloop()


# ----------------------------------------------------------------------- CLI
def choose_window(cfg: Config) -> WindowInfo | None:
    """Resolve the game window, asking in the console when it's ambiguous."""
    matches = find_windows(cfg.window_title)
    if len(matches) == 1:
        return matches[0]
    pool = matches or list_windows()
    if matches:
        print(f"Several windows match '{cfg.window_title}':")
    else:
        print(f"No window title contains '{cfg.window_title}'. Visible windows:")
    for i, w in enumerate(pool, 1):
        print(f"  {i:2}. {w.title}  ({w.width}x{w.height})")
    choice = input("Pick the game window by number (Enter to cancel): ").strip()
    if not choice.isdigit() or not 1 <= int(choice) <= len(pool):
        return None
    win = pool[int(choice) - 1]
    cfg.window_title = win.title
    return win


def cmd_windows(cfg: Config) -> int:
    needle = cfg.window_title.lower()
    for w in list_windows():
        mark = "*" if needle in w.title.lower() else " "
        print(f" {mark} {w.title}  ({w.width}x{w.height})")
    print(f"\n* = matches window_title '{cfg.window_title}' (set in {cfg.path})")
    return 0


def cmd_select(cfg: Config) -> int:
    win = choose_window(cfg)
    if win is None:
        print("Cancelled.")
        return 1
    img = capture_client(win.hwnd)
    if img is None:
        print(f"'{win.title}' is minimized; restore it and try again.")
        return 1
    print(f"Captured '{win.title}' {img.width}x{img.height} via {img.info['capture_method']}.")
    root = tk.Tk()
    root.withdraw()
    region = select_region(root, img, create_ocr(cfg.ocr_language), cfg.exp_region)
    root.destroy()
    if region is None:
        print("Cancelled.")
        return 1
    cfg.exp_region = region
    save_config(cfg)
    print(f"Saved EXP region {region.w}x{region.h} at ({region.x}, {region.y}) to {cfg.path}")
    return 0


def cmd_test(cfg: Config, image_path: str | None, whole: bool) -> int:
    debug = PROJECT_ROOT / "debug"
    debug.mkdir(exist_ok=True)
    if image_path:
        img = Image.open(image_path).convert("RGB")
        source = image_path
    else:
        win = find_window(cfg.window_title)
        img = capture_client(win.hwnd) if win else None
        if img is None:
            print(f"No capturable window matches '{cfg.window_title}' (run `windows` to list titles).")
            return 1
        source = f"window '{win.title}' via {img.info['capture_method']}"
    img.save(debug / "full.png")

    if whole:
        crop = img
    elif cfg.exp_region is None:
        print("No EXP region configured: run `select` first, or pass --whole for an already-cropped image.")
        return 1
    else:
        crop = img.crop(cfg.exp_region.box_for(img.size))
    crop.save(debug / "crop.png")

    ocr = create_ocr(cfg.ocr_language)
    print(f"Source: {source}, {img.width}x{img.height}; crop {crop.width}x{crop.height}; "
          f"OCR language {ocr.language}")
    for name, variant in ocr_variants(crop, cfg.ocr_scale):
        variant.save(debug / f"ocr_{name}.png")
        t0 = time.perf_counter()
        text = ocr.recognize(variant)
        ms = (time.perf_counter() - t0) * 1000
        r = parse_exp_text(text)
        print(f"  {name:<10} {ms:5.0f} ms  text={text!r}  -> exp={r.exp} percent={r.percent} needed={r.needed}")
    best, _ = read_exp(crop, ocr, cfg.ocr_scale)
    print(f"Result: {fmt_reading(best) if best.ok else 'nothing usable'}")
    print(f"Debug images saved in {debug}")
    return 0 if best.ok else 2


def cmd_measurements() -> int:
    items = sorted(measurements.load(), key=lambda m: m.exp_per_h or 0, reverse=True)
    if not items:
        print("No saved measurements yet (overlay: right-click > Save measurement...).")
        return 0
    width = max(len(m.name) for m in items)
    for m in items:
        print(f"  {m.name:<{width}}  lv {m.level or '?':<5}  {fmt_num(m.exp_per_h):>7} EXP/h  {fmt_pct(m.pct_per_h):>7}/h"
              f"  {fmt_num(m.meso_per_h):>7} mesos/h  {fmt_dur(m.duration_s):>8}  {m.saved_at.replace('T', ' ')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(errors="replace")  # window titles can contain anything
    parser = argparse.ArgumentParser(prog="xp_tracker", description="MapleStory EXP/h tracker overlay")
    parser.add_argument("--config", help="config file (default: config.json in the project root)")
    sub = parser.add_subparsers(dest="cmd")
    run = sub.add_parser("run", help="start the overlay (default)")
    run.add_argument("--demo", action="store_true", help="fake EXP data, no game needed")
    sub.add_parser("select", help="choose the EXP text region on a game screenshot")
    test = sub.add_parser("test", help="read EXP once and save debug images to debug/")
    test.add_argument("--image", help="use a saved screenshot instead of capturing the game")
    test.add_argument("--whole", action="store_true", help="the image is already cropped to the EXP text")
    sub.add_parser("windows", help="list visible window titles")
    sub.add_parser("measurements", help="print saved EXP/h measurements, best first")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    cmd = args.cmd or "run"
    if cmd == "windows":
        return cmd_windows(cfg)
    if cmd == "measurements":
        return cmd_measurements()
    if cmd == "select":
        return cmd_select(cfg)
    if cmd == "test":
        return cmd_test(cfg, args.image, args.whole)

    demo = getattr(args, "demo", False)
    if not demo and cfg.exp_region is None:
        print("No EXP region configured yet; let's pick one.")
        if cmd_select(cfg) != 0:
            return 1
    TrackerApp(cfg, demo=demo).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
