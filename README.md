# maple tools

Personal tools for MapleStory Classic World. They are passive: they read the screen and never touch the game client.

## Quick start

Open a terminal in this folder.

**Windows** (needs Python 3.13)

```
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.\xp.bat
```

**Linux** (Debian/Ubuntu package names; not yet tested on a real Linux machine)

```
sudo apt install python3-venv python3-tk tesseract-ocr
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sh xp.sh
```

Have the game open and visible. The first time, drag a box around the EXP text and press Enter. After that, just run `xp.bat` (Windows) or `sh xp.sh` (Linux).

## EXP/h tracker

A small always-on-top overlay that reads the EXP text from the game window and shows:

- **EXP/h**: session average, plus the rate over the last 5 minutes
- **%/h**, EXP gained this session, elapsed time and level-ups
- **next level**: time to level at the recent rate

Each session is also logged to `logs/xp_YYYYMMDD_HHMMSS.csv` for later stats.

### Use

1. Start the game in **windowed or borderless** mode. Exclusive fullscreen hides overlays.
2. Run `xp.bat` (Linux: `sh xp.sh`).
3. First run: pick the game window if asked, then drag a box around the EXP text (the number and the %). The line under the screenshot shows what OCR reads. Press Enter to save.
4. The overlay starts after that. Drag it anywhere. Right-click it for **Pause / Reset session / Select EXP region / Open logs folder / Quit**. Keys when it's focused: `p` pause, `r` reset, `q` quit.

**Mesos:** open the inventory now and then (it can be anywhere on screen). The tool notes your mesos each time it sees them and shows the net mesos/h between the first and the latest look. Rates appear once at least a minute has passed between them. When the number contains a digit it hasn't learned yet, the mesos row says "new digit: teach me". Right-click, choose **Teach meso digits…**, and type the amount shown. After a few times all digits are known.

Rates appear after about 15 seconds. EXP lost on death is subtracted. Level-ups are detected automatically.

### Linux notes

- Where this page says `.venv\Scripts\python`, use `.venv/bin/python`.
- The game must run through Wine/Proton in an X11 window. XWayland on Wayland desktops is fine; Wine's native Wayland driver is not.
- Tesseract is optional. It's only used when the exact font reader doesn't recognize the text, e.g. at another resolution.

### When it can't read the EXP

```
.venv\Scripts\python -m maple_tools.xp_tracker test
```
This reads once, prints what OCR saw, and saves `debug/full.png`, `debug/crop.png` and the preprocessed images. Re-select the region with a little margin around the text, or share those images to tune the reader.

Other commands: `windows` (list window titles, in case the game window isn't found; then set `window_title` in `config.json`) and `run --demo` (overlay with fake data).

Settings are in `config.json`: sample interval, recent-rate window, overlay opacity and position, OCR language.
