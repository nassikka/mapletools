"""Tk dialog: drag a box on a game screenshot to choose a screen region."""
from __future__ import annotations

import tkinter as tk

from PIL import Image, ImageTk

from .config import Region
from .ocr import TextOcr, read_exp

BG, FG, DIM, ACCENT = "#15171c", "#e8e8e8", "#8a8f98", "#f5c542"
PREVIEW_MAX_W = 700


def select_region(master: tk.Misc, image: Image.Image, ocr: TextOcr | None = None,
                  initial: Region | None = None,
                  prompt: str = "Drag a box around the EXP text (number and %)") -> Region | None:
    """Show `image`, let the user drag a box, return it in image pixels (None if cancelled).

    With `ocr` given, each selection is OCR'd immediately so the user can see
    whether the text is readable before saving.
    """
    top = tk.Toplevel(master)
    top.title("Select region")
    top.configure(bg=BG)
    top.attributes("-topmost", True)

    sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
    scale = min(1.0, sw * 0.9 / image.width, sh * 0.7 / image.height)
    disp = image if scale == 1.0 else image.resize(
        (round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    photo = ImageTk.PhotoImage(disp, master=top)

    tk.Label(top, text=f"{prompt}.   Enter = save   Esc = cancel", bg=BG, fg=FG,
             font=("Segoe UI", 11), pady=6).pack(fill="x")
    canvas = tk.Canvas(top, width=disp.width, height=disp.height, cursor="crosshair",
                       highlightthickness=0, bg="black")
    canvas.pack()
    canvas.create_image(0, 0, anchor="nw", image=photo)
    preview = tk.Label(top, bg=BG)
    preview.pack(pady=(6, 0))
    info = tk.Label(top, text="", bg=BG, fg=DIM, font=("Consolas", 10), pady=6, justify="left")
    info.pack(fill="x")

    state: dict = {"photo": photo, "start": None, "rect": None, "box": None, "result": None}

    def clamp(x, y):
        return min(max(x, 0), disp.width), min(max(y, 0), disp.height)

    def on_press(e):
        state["start"] = clamp(e.x, e.y)
        if state["rect"]:
            canvas.delete(state["rect"])
        x, y = state["start"]
        state["rect"] = canvas.create_rectangle(x, y, x, y, outline=ACCENT, width=2)

    def on_drag(e):
        if state["start"]:
            x0, y0 = state["start"]
            x1, y1 = clamp(e.x, e.y)
            canvas.coords(state["rect"], x0, y0, x1, y1)

    def on_release(e):
        if not state["start"]:
            return
        x0, y0 = state["start"]
        x1, y1 = clamp(e.x, e.y)
        box = (round(min(x0, x1) / scale), round(min(y0, y1) / scale),
               round(max(x0, x1) / scale), round(max(y0, y1) / scale))
        if box[2] - box[0] < 4 or box[3] - box[1] < 4:
            return
        state["box"] = box
        show_preview(box)

    def show_preview(box):
        crop = image.crop(box)
        zoom = max(1, min(6, PREVIEW_MAX_W // max(1, crop.width)))
        big = crop.resize((crop.width * zoom, crop.height * zoom), Image.NEAREST)
        state["preview"] = ImageTk.PhotoImage(big, master=top)
        preview.configure(image=state["preview"])
        lines = [f"box {box[2] - box[0]}x{box[3] - box[1]} px at ({box[0]}, {box[1]})"]
        if ocr is not None:
            reading, attempts = read_exp(crop, ocr)
            lines.append(f"OCR read: {attempts[-1][1]!r}" if attempts else "OCR read: nothing")
            if reading.ok:
                exp = f"{reading.exp:,}" if reading.exp is not None else "?"
                pct = f"{reading.percent:.2f}%" if reading.percent is not None else "?"
                lines.append(f"parsed:   EXP {exp}   {pct}   -> press Enter to save")
                info.configure(fg="#6fcf97")
            else:
                lines.append("parsed:   nothing usable - try a box with a little margin around the text")
                info.configure(fg="#eb5757")
        info.configure(text="\n".join(lines))

    def on_enter(_e=None):
        if state["box"]:
            l, t, r, b = state["box"]
            state["result"] = Region(l, t, r - l, b - t, image.width, image.height)
            top.destroy()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    top.bind("<Return>", on_enter)
    top.bind("<Escape>", lambda _e: top.destroy())

    if initial is not None:
        l, t, r, b = initial.box_for(image.size)
        state["rect"] = canvas.create_rectangle(l * scale, t * scale, r * scale, b * scale,
                                                outline=ACCENT, width=2, dash=(4, 2))
        state["box"] = (l, t, r, b)
        show_preview(state["box"])

    top.wait_visibility()  # X11 refuses a grab on a window that isn't shown yet
    top.grab_set()
    top.focus_force()
    master.wait_window(top)
    return state["result"]
