"""OCR through the Windows built-in engine (Windows.Media.Ocr).

No external install is needed, only an OCR-capable Windows language such as
English. One WindowsOcr instance must be used from a single thread at a time.
"""
from __future__ import annotations

import asyncio

from PIL import Image
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter


class WindowsOcr:
    def __init__(self, language: str | None = None):
        engine = None
        if language:
            engine = OcrEngine.try_create_from_language(Language(language))
        if engine is None:
            engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            langs = list(OcrEngine.available_recognizer_languages)
            if langs:
                engine = OcrEngine.try_create_from_language(langs[0])
        if engine is None:
            raise RuntimeError(
                "No Windows OCR language is installed. Add English under "
                "Settings > Time & language > Language & region.")
        self._engine = engine
        self._loop = asyncio.new_event_loop()
        self.language = engine.recognizer_language.language_tag

    def recognize(self, img: Image.Image) -> str:
        rgba = img.convert("RGBA")
        r, g, b, a = rgba.split()
        writer = DataWriter()
        writer.write_bytes(Image.merge("RGBA", (b, g, r, a)).tobytes())
        bitmap = SoftwareBitmap.create_copy_from_buffer(
            writer.detach_buffer(), BitmapPixelFormat.BGRA8,
            rgba.width, rgba.height, BitmapAlphaMode.PREMULTIPLIED)
        return self._loop.run_until_complete(self._recognize(bitmap))

    async def _recognize(self, bitmap) -> str:
        result = await self._engine.recognize_async(bitmap)
        return result.text
