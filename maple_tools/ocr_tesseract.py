"""Fallback OCR for Linux through the `tesseract` command, if it is installed."""
from __future__ import annotations

import io
import os
import shutil
import subprocess

from PIL import Image


class TesseractOcr:
    language = "eng (tesseract)"

    def __init__(self):
        exe = shutil.which("tesseract")
        if exe is None:
            raise FileNotFoundError("tesseract is not installed")
        self._exe = exe

    def recognize(self, img: Image.Image) -> str:
        png = io.BytesIO()
        img.save(png, "PNG")
        # psm 7 = a single text line. One thread is faster for an image this small.
        done = subprocess.run(
            [self._exe, "stdin", "stdout", "--psm", "7", "-l", "eng"],
            input=png.getvalue(), capture_output=True, timeout=15,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        if done.returncode != 0:
            raise RuntimeError(f"tesseract failed: {done.stderr.decode('utf-8', 'replace').strip()}")
        return done.stdout.decode("utf-8", "replace").strip()
