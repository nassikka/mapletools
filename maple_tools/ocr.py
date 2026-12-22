"""Read the EXP crop: exact font matching first, general OCR as a fallback.

The font reader (digits.py) runs on any platform. The fallback engine is
Windows' built-in OCR on Windows and Tesseract (optional) on Linux.
"""
from __future__ import annotations

import sys
from typing import Protocol

import numpy as np
from PIL import Image, ImageOps

from .digits import read_font_text
from .exp_parse import ExpReading, parse_exp_text

# A pixel counts as "white text" when even its weakest channel is this bright.
# That keeps white glyphs but drops the yellow EXP bar (low blue) and dark UI.
# Lower = thicker strokes after upscaling; too high breaks thin glyphs like '%'.
WHITE_TEXT_MIN = 120
PAD = 12


class TextOcr(Protocol):
    """A general OCR engine. Use an instance from one thread only."""
    language: str

    def recognize(self, img: Image.Image) -> str: ...


class NoOcr:
    """Stand-in when no OCR engine is installed: only the font reader works."""
    language = "none (font reader only)"

    def recognize(self, img: Image.Image) -> str:
        return ""


def create_ocr(language: str | None = None) -> TextOcr:
    """The platform's fallback OCR engine. `language` applies to Windows only."""
    if sys.platform == "win32":
        from .ocr_windows import WindowsOcr
        return WindowsOcr(language)
    from .ocr_tesseract import TesseractOcr
    try:
        return TesseractOcr()
    except FileNotFoundError:
        return NoOcr()


def ocr_variants(crop: Image.Image, scale: int = 3) -> list[tuple[str, Image.Image]]:
    """Preprocessed versions of the crop to try, best guess first.

    Small game fonts OCR much better upscaled and with some margin around them.
    """
    crop = crop.convert("RGB")
    up = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
    arr = np.asarray(up)

    white = np.where(arr.min(axis=2) >= WHITE_TEXT_MIN, 0, 255).astype(np.uint8)
    white_img = ImageOps.expand(Image.fromarray(white, "L"), border=PAD, fill=255)

    edge = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])
    edge_color = tuple(int(c) for c in np.median(edge, axis=0))
    plain_img = ImageOps.expand(up, border=PAD, fill=edge_color)

    return [("white-text", white_img), ("plain", plain_img)]


def read_exp(crop: Image.Image, ocr: TextOcr, scale: int = 3
             ) -> tuple[ExpReading, list[tuple[str, str, ExpReading]]]:
    """Read the EXP crop. Returns the best reading and every attempt (for debugging).

    The exact bitmap-font reader goes first. OCR is only a fallback for when
    no glyph matches the font at all (different resolution/UI scale); if the
    font is recognized but partly obscured, the frame is skipped instead of
    guessed, since OCR misreads this font often.
    """
    text, known = read_font_text(crop)
    if known:
        reading = parse_exp_text(text) if text else ExpReading()
        return reading, [("font", text or "", reading)]

    best = ExpReading()
    attempts = []
    for name, img in ocr_variants(crop, scale):
        text = ocr.recognize(img)
        reading = parse_exp_text(text)
        attempts.append((name, text, reading))
        if reading.score > best.score:
            best = reading
        if best.score >= 2:
            break
    return best, attempts
