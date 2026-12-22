"""Parse OCR text of the EXP display into numbers.

Pure logic with no Windows/GUI dependencies, so it is unit-tested directly.
The exact Classic World EXP text format is not pinned down yet, so the parser
accepts several shapes:
    "EXP 1234567 [45.67%]"     "1,234,567 (45.67%)"     "EXP 12345 / 50000"
and tolerates common OCR mistakes (O->0, l->1, ']' read as ')', ...).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ExpReading:
    exp: int | None = None          # current EXP within the level
    percent: float | None = None    # 0..100
    needed: int | None = None       # total EXP of the level, if displayed ("a / b")
    raw: str = ""                   # OCR text this came from

    @property
    def score(self) -> int:
        return (self.exp is not None) + (self.percent is not None)

    @property
    def ok(self) -> bool:
        return self.score > 0

    def key(self) -> tuple[int | None, float | None]:
        return (self.exp, self.percent)


# Letters OCR commonly returns instead of digits. Only applied inside tokens
# that already contain a real digit, so words like "EXP" are left alone.
_LOOKALIKES = str.maketrans({
    "O": "0", "o": "0", "D": "0", "Q": "0", "U": "0",
    "l": "1", "I": "1", "i": "1", "|": "1", "!": "1",
    "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2",
})
_NUMISH = re.compile(r"[0-9OoDQUlIi|!SsBZz][0-9OoDQUlIi|!SsBZz,.]*")

_PCT = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,4})?)\s*%")
_BRACKET_PCT = re.compile(r"[\[({]\s*(\d{1,3}[.,]\d{1,4})\s*[%\])}]?")
# Last resort when '%' and brackets are lost: the game shows percent with exactly
# two decimals ("72.55"), while EXP uses 3-digit thousands groups ("403,127").
_TWO_DEC = re.compile(r"(?<![\d.,])(\d{1,3}[.,]\d{2})(?![\d])")
_SLASH = re.compile(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)")
_INT = re.compile(r"\d[\d,.]*\d|\d")


def _fix_lookalikes(text: str) -> str:
    def fix(m: re.Match) -> str:
        tok = m.group(0)
        return tok.translate(_LOOKALIKES) if any(c.isdigit() for c in tok) else tok
    return _NUMISH.sub(fix, text)


def _to_int(tok: str) -> int | None:
    """'1234567' / '1,234,567' / '1.234.567' -> int; decimals -> None."""
    tok = tok.strip(",.")
    if tok.isdigit():
        return int(tok)
    groups = re.split(r"[,.]", tok)
    if all(g.isdigit() for g in groups) and all(len(g) == 3 for g in groups[1:]):
        return int("".join(groups))
    return None


def _to_pct(tok: str) -> float | None:
    try:
        value = float(tok.replace(",", "."))
    except ValueError:
        return None
    return value if 0.0 <= value <= 100.0 else None


def _blank(text: str, span: tuple[int, int]) -> str:
    a, b = span
    return text[:a] + " " * (b - a) + text[b:]


def parse_exp_text(raw: str) -> ExpReading:
    text = _fix_lookalikes(raw or "")

    percent = None
    m = None
    for m in _PCT.finditer(text):
        pass
    if m is None:
        for m in _BRACKET_PCT.finditer(text):
            pass
    if m is None:
        for m in _TWO_DEC.finditer(text):
            pass
    if m is not None:
        percent = _to_pct(m.group(1))
        text = _blank(text, m.span())

    exp = needed = None
    sm = _SLASH.search(text)
    if sm:
        a, b = _to_int(sm.group(1)), _to_int(sm.group(2))
        if a is not None and b and a <= b:
            exp, needed = a, b
    if exp is None:
        candidates = [v for v in (_to_int(t) for t in _INT.findall(text)) if v is not None]
        if candidates:
            exp = max(candidates, key=lambda v: len(str(v)))  # most digits wins; first on ties

    if percent is None and exp is not None and needed:
        percent = round(exp * 100.0 / needed, 2)

    return ExpReading(exp=exp, percent=percent, needed=needed, raw=raw or "")
