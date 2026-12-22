"""Tk dialogs for saving and viewing named EXP/h measurements."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageTk

from . import measurements as M

BG, FG, DIM, ACCENT = "#15171c", "#e8e8e8", "#8a8f98", "#f5c542"


def _fmt_num(n: float | None) -> str:
    if n is None:
        return "-"
    for div, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div:
            return f"{n / div:.2f}{suffix}"
    return f"{n:.0f}"


def _fmt_dur(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def ask_name(master: tk.Misc, summary: str, default: str = "",
             level: str = "") -> tuple[str, str] | None:
    """Small 'name this measurement' dialog. Returns (name, level), or None if cancelled."""
    top = tk.Toplevel(master)
    top.title("Save measurement")
    top.configure(bg=BG, padx=14, pady=12)
    top.attributes("-topmost", True)
    top.resizable(False, False)
    tk.Label(top, text=summary, bg=BG, fg=ACCENT, font=("Consolas", 11, "bold")).pack(anchor="w")
    tk.Label(top, text="Name (spot, party/solo, gear...):", bg=BG, fg=DIM,
             font=("Segoe UI", 9)).pack(anchor="w", pady=(8, 2))
    var = tk.StringVar(value=default)
    entry = tk.Entry(top, textvariable=var, width=36, font=("Segoe UI", 11))
    entry.pack(fill="x")
    entry.select_range(0, "end")
    tk.Label(top, text="Level (e.g. 47 or 47-48):", bg=BG, fg=DIM,
             font=("Segoe UI", 9)).pack(anchor="w", pady=(8, 2))
    level_var = tk.StringVar(value=level)
    tk.Entry(top, textvariable=level_var, width=10, font=("Segoe UI", 11)).pack(anchor="w")
    result: dict = {"answer": None}

    def ok(_e=None):
        if var.get().strip():
            result["answer"] = (var.get().strip(), level_var.get().strip())
            top.destroy()

    buttons = tk.Frame(top, bg=BG)
    buttons.pack(fill="x", pady=(10, 0))
    tk.Button(buttons, text="Cancel", command=top.destroy, width=9).pack(side="right")
    tk.Button(buttons, text="Save", command=ok, width=9).pack(side="right", padx=6)
    top.bind("<Return>", ok)
    top.bind("<Escape>", lambda _e: top.destroy())
    top.wait_visibility()  # X11 refuses a grab on a window that isn't shown yet
    top.grab_set()
    top.focus_force()
    entry.focus_set()
    master.wait_window(top)
    return result["answer"]


COLUMNS = [  # (key, heading, width, anchor)
    ("name", "Name", 230, "w"),
    ("level", "Level", 55, "center"),
    ("exp_per_h", "EXP/h", 80, "e"),
    ("pct_per_h", "%/h", 65, "e"),
    ("meso_per_h", "Mesos/h", 75, "e"),
    ("duration_s", "Duration", 70, "e"),
    ("saved_at", "Saved", 120, "w"),
]


def show_measurements(master: tk.Misc, path: Path = M.DEFAULT_PATH) -> None:
    """Table of saved measurements: click a heading to sort, Delete removes the selected rows."""
    top = tk.Toplevel(master)
    top.title("Saved measurements")
    top.attributes("-topmost", True)
    top.configure(padx=8, pady=8)

    tree = ttk.Treeview(top, columns=[c[0] for c in COLUMNS], show="headings", height=14,
                        selectmode="extended")
    for key, heading, width, anchor in COLUMNS:
        tree.heading(key, text=heading, command=lambda k=key: sort_by(k))
        tree.column(key, width=width, anchor=anchor)
    scroll = ttk.Scrollbar(top, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    top.rowconfigure(0, weight=1)
    top.columnconfigure(0, weight=1)

    footer = tk.Frame(top)
    footer.grid(row=1, column=0, columnspan=2, sticky="we", pady=(6, 0))
    info = tk.Label(footer, text="", fg="#666")
    info.pack(side="left")
    tk.Button(footer, text="Close", width=9, command=top.destroy).pack(side="right")
    tk.Button(footer, text="Delete selected", command=lambda: delete()).pack(side="right", padx=6)

    state = {"items": M.load(path), "sort": "exp_per_h", "desc": True}

    def sort_key(m: M.Measurement):
        if state["sort"] == "level":  # numeric by start level; unknown last
            head = m.level.split("-")[0]
            return (not head.isdigit(), int(head) if head.isdigit() else 0)
        v = getattr(m, state["sort"])
        return (v is None, v if v is not None else 0) if not isinstance(v, str) else (False, v.lower())

    def refresh():
        tree.delete(*tree.get_children())
        order = sorted(range(len(state["items"])), key=lambda i: sort_key(state["items"][i]),
                       reverse=state["desc"])
        items = state["items"]
        for idx in order:
            m = items[idx]
            tree.insert("", "end", iid=str(idx), values=(
                m.name, m.level or "-", _fmt_num(m.exp_per_h),
                "-" if m.pct_per_h is None else f"{m.pct_per_h:.2f}%",
                _fmt_num(m.meso_per_h),
                _fmt_dur(m.duration_s), m.saved_at.replace("T", " ")))
        info.configure(text=f"{len(items)} saved  -  {path}" if items else
                       "Nothing saved yet. Right-click the overlay > Save measurement...")

    def sort_by(key):
        state["desc"] = not state["desc"] if state["sort"] == key else key != "name"
        state["sort"] = key
        refresh()

    def delete():
        chosen = {int(i) for i in tree.selection()}
        if chosen:
            state["items"] = [m for i, m in enumerate(state["items"]) if i not in chosen]
            M.save_all(state["items"], path)
            refresh()

    tree.bind("<Delete>", lambda _e: delete())
    refresh()
    top.focus_force()


def teach_meso_dialog(master: tk.Misc, reader, field: Image.Image) -> None:
    """Show the inventory's meso number zoomed in and let the user type it, so new digits get learned."""
    top = tk.Toplevel(master)
    top.title("Teach meso digits")
    top.configure(bg=BG, padx=14, pady=12)
    top.attributes("-topmost", True)
    top.resizable(False, False)
    big = field.resize((field.width * 4, field.height * 4), Image.NEAREST)
    photo = ImageTk.PhotoImage(big, master=top)
    tk.Label(top, text="Type the meso amount shown in the inventory:", bg=BG, fg=FG,
             font=("Segoe UI", 10)).pack(anchor="w")
    img_label = tk.Label(top, image=photo, bg=BG)
    img_label.image = photo
    img_label.pack(pady=8)
    var = tk.StringVar()
    entry = tk.Entry(top, textvariable=var, width=20, font=("Segoe UI", 12))
    entry.pack(anchor="w")
    msg = tk.Label(top, text=f"Digits known so far: {reader.known_digits() or 'none'}", bg=BG, fg=DIM,
                   font=("Segoe UI", 9), justify="left", wraplength=560)
    msg.pack(anchor="w", pady=(6, 0))

    def ok(_e=None):
        digits = var.get().replace(",", "").replace(" ", "").replace(".", "")
        if not digits.isdigit():
            msg.configure(text="Please type just the number, e.g. 1058310", fg="#eb5757")
            return
        error = reader.learn(field, int(digits))
        if error:
            msg.configure(text=f"Not saved: {error}. Check the number and try again.", fg="#eb5757")
            return
        top.destroy()

    buttons = tk.Frame(top, bg=BG)
    buttons.pack(fill="x", pady=(10, 0))
    tk.Button(buttons, text="Cancel", command=top.destroy, width=9).pack(side="right")
    tk.Button(buttons, text="Save", command=ok, width=9).pack(side="right", padx=6)
    top.bind("<Return>", ok)
    top.bind("<Escape>", lambda _e: top.destroy())
    top.wait_visibility()  # X11 refuses a grab on a window that isn't shown yet
    top.grab_set()
    top.focus_force()
    entry.focus_set()
