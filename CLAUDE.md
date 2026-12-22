# CLAUDE.md

Personal efficiency/stat tools for **MapleStory Classic World**, used by one person on their own PC (Windows; Linux is also supported). First tool: an EXP/h tracker overlay.

## Hard rule: passive only

Tools may only **look at pixels** (window capture + OCR/image analysis) and the user's own files.
Never read or write game memory, inject or hook into the client, inspect its network traffic, or send keyboard/mouse input to the game. That is what anti-cheat flags and what the ToS bans, and the account is the user's. If a feature seems to need any of that, say so and propose a pixel-based alternative instead.

## Environment

- Windows 11, Python 3.13 via the `py` launcher. `python` is **not** on PATH (it's the Store alias), so always use the venv interpreter.
- Setup: `py -3.13 -m venv .venv` then `.venv\Scripts\python -m pip install -r requirements.txt`
- Linux: `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`, plus the system packages for Tk and (optional) `tesseract`. `xp.sh` is the launcher. **The Linux path has never been run on a real Linux machine**, only against a faked X server.
- On Windows, fallback OCR is the **Windows built-in engine** (`Windows.Media.Ocr` via the `winrt-*` packages). No Tesseract there. It needs an OCR-capable Windows language (English is installed here).

## Commands

```
.venv\Scripts\python -m unittest                                    # tests (pure logic only)
.venv\Scripts\python -m maple_tools.xp_tracker                      # overlay; asks for the EXP region on first run
.venv\Scripts\python -m maple_tools.xp_tracker run --demo           # overlay with fake data (UI work, no game)
.venv\Scripts\python -m maple_tools.xp_tracker select               # choose the EXP text region
.venv\Scripts\python -m maple_tools.xp_tracker test [--image PNG] [--whole]   # one-shot read, writes debug/
.venv\Scripts\python -m maple_tools.xp_tracker windows              # list window titles
```
`--config PATH` (before the subcommand) points at another config file. Use it for experiments so you don't overwrite the user's `config.json`. `xp.bat` is a double-click launcher for the user.

## Layout

- `maple_tools/capture.py`: find a window by title substring and capture its client area. It picks the platform backend; import from here, not from the backends.
- `maple_tools/capture_x11.py`: Linux backend (python-xlib, X11/XWayland). GetImage on the game window itself, because the root window is black under Wayland. One X connection per thread. Tests need python-xlib and are skipped without it.
- `maple_tools/capture_win32.py`: Windows backend. Uses PrintWindow(PW_RENDERFULLCONTENT), which works even when the window is covered, and falls back to an on-screen grab when that returns black. Pure ctypes; every Win32 function gets explicit `argtypes`/`restype`, because 64-bit handles get truncated otherwise. Importing it makes the process per-monitor DPI aware, so it **must be imported before any Tk window exists**.
- `maple_tools/digits.py`: **primary EXP reader.** It does exact template matching on the client's bitmap font (white 5x7 digits, plus `,` `.` `%`; the brackets are green, so they're ignored). Templates were captured from the live client at 1366x768 and are hardcoded. A partly obscured number returns None and is never guessed. Matching is exact (0 pixel mismatch), because 6, 8, 9 and 0 differ by one pixel. The EXP and the percent are split at the **green bracket**, not at gaps: the narrow `1` leaves wide gaps, which once turned `82.11%` into `1%`. The overlay writes every raw read and its outcome to `debug/reads_*.csv` and saves crops of rejected or unreadable reads in `debug/misreads/`. Check those first when the user reports wrong numbers.
- `maple_tools/ocr.py`: `read_exp()` runs the font reader first. It falls back to the engine from `create_ocr()` (preprocessing variants) only when no glyph matches the font, e.g. at a different resolution. Windows OCR misreads this font often (9 becomes `s`, `%` gets mangled, digits get dropped), so don't make it primary again. Engines: `ocr_windows.py` (Windows), `ocr_tesseract.py` (Linux, runs the `tesseract` command), or `NoOcr` when Tesseract isn't installed.
- `maple_tools/exp_parse.py`: OCR text to `ExpReading(exp, percent, needed)`. Pure, tolerant of OCR mistakes.
- `maple_tools/rate.py`: `XpTracker` turns readings into gains and rates. Pure, with explicit timestamps. It handles confirmation (a value counts once seen twice in a row), level-ups (a big % drop), deaths (a small drop, subtracted), pause, and the recent-window rate.
- `maple_tools/level.py`: reads "LV. 47" (white digits on orange boxes, `level_region` in the config). Templates are **learned** into `level_glyphs.json`: at a detected level-up, the new glyphs get labelled with level+1. Windows OCR returns nothing for these digits. Until a digit is learned, the level is start level + detected level-ups.
- `maple_tools/meso.py`: mesos come from the inventory window, which can be anywhere on screen and is often closed. Each frame is searched for the meso coin icon (`assets/meso_anchor.png`, an exact match in about 35 ms), and the number is read at a fixed offset from it (`FIELD`). The font is dark 8px digits on white. OCR returns nothing for it, so templates go in `meso_glyphs.json`, and unseen digits are taught by the user through the overlay's "Teach meso digits…" (they type the amount). `MesoTracker` computes meso/h as the net change between the first and the latest confirmed read, divided by the active time between them. Spending counts as negative.
- `maple_tools/measurements.py` / `measurements_ui.py`: named EXP/h (and meso/h) snapshots with a level or level range, stored in `measurements.csv`. They're saved and viewed from the overlay's right-click menu.
- `maple_tools/region_select.py`: Tk drag-a-box dialog that shows a live OCR preview.
- `maple_tools/xp_tracker.py`: CLI, background `Sampler` thread (capture, crop, OCR, queue), `DemoSampler`, Tk overlay, CSV `SessionLog`.
- `maple_tools/config.py`: `config.json` (per machine, gitignored). Regions are stored in client pixels with the client size they were picked at, and scale if the window is resized.

## Conventions

- Keep game-agnostic logic (parsing, rate math, future stat calculations) free of Windows/Tk imports and cover it with `unittest` tests in `tests/`. Windows/GUI code is verified by running it: `test --image`, `run --demo`, or a fake window.
- Threading: capture and OCR run in a worker thread. Tk widgets and `XpTracker` are only touched on the Tk main thread, fed through a `queue.Queue`. An OCR engine instance belongs to one thread.
- Console output stays ASCII. It may be piped to a cp1252 console.
- New tools go in `maple_tools/` as their own modules and reuse `capture`/`ocr`/`config`.
- Outputs: `logs/` holds the per-session CSVs (the user's stats history, so don't delete them). `debug/` holds scratch images from `test`.

## Game facts (verified on the live client)

- The window title is exactly `MapleStory`. The client area is 1366x768. PrintWindow returns black for this client, so capture uses the on-screen fallback, and the game window must be visible (not covered or minimized).
- The EXP text sits bottom-center: `EXP. 402,336 [72.40%]`. The number uses comma thousands separators, and the percent has 2 decimals and is truncated. In client pixels the region is about x=720, y=735, 124x14. Keep the bottom edge above the bar's white border.
- The tracker rejects reads where EXP and % disagree, and rejects "level-ups" where EXP doesn't drop or the implied next-level total isn't plausible. Both rules come from real misreads that produced fake losses and a phantom +2.5M.
- Not yet observed live: a real level-up, death EXP loss, other resolutions.
