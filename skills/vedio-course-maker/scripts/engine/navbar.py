"""Bottom relay chapter progress bar: duration-proportional cells filling sequentially."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from PIL import Image, ImageDraw

from .draw import BG, F, GRAY, H, INK, TEAL, TEXT_LOG, W, clamp, text

BAR_Y = 1012


@lru_cache(maxsize=32)
def _relay_base(
    chapters: tuple[tuple[int, str, float, float], ...],
    total: float,
    active: int,
) -> tuple[Image.Image, tuple[tuple[int, int, float, float], ...], tuple[tuple[tuple[float, float, float, float], str, str], ...]]:
    layer = Image.new("RGB", (W, H - BAR_Y), BG)
    d = ImageDraw.Draw(layer)
    log_start = len(TEXT_LOG)
    spans: list[tuple[int, int, float, float]] = []
    gap, x0, x1 = 8, 16, W - 16
    span = x1 - x0 - gap * max(0, len(chapters) - 1)
    x = float(x0)
    for idx, (no, short, st, du) in enumerate(chapters):
        w = span * du / max(total, 0.001)
        a, b = int(x), int(x + w)
        cur = idx == active
        d.rectangle((a, 14, b, 19), fill=(51, 65, 85))
        font = F(20, cur)
        lbl = f"{no} {short}" if short else str(no)
        if font.getlength(lbl) > b - a - 8:
            lbl = str(no)
        text(d, ((a + b) / 2, 42), lbl, font, INK if cur else GRAY, 1.0, anchor="mm", base=BG, zone="nav")
        spans.append((a, b, st, du))
        x += w + gap
    labels = tuple(
        ((bb[0], bb[1] + BAR_Y, bb[2], bb[3] + BAR_Y), s, zone)
        for bb, s, zone in TEXT_LOG[log_start:]
    )
    del TEXT_LOG[log_start:]
    return layer, tuple(spans), labels


def chapter_relay(
    d: Any,
    gt: float,
    chapters: list[tuple[int, str, float, float]],
    total: float,
    accent: tuple[int, int, int] = TEAL,
) -> None:
    if not chapters or total <= 0:
        return
    key = tuple(tuple(ch) for ch in chapters)
    active = next((i for i, (_, _, st, du) in enumerate(chapters) if st <= gt < st + du), len(chapters) - 1)
    layer, spans, labels = _relay_base(key, total, active)
    d._image.paste(layer, (0, BAR_Y))
    TEXT_LOG.extend(labels)
    for a, b, st, du in spans:
        p = clamp((gt - st) / max(du, 0.001))
        if p > 0:
            d.rectangle((a, BAR_Y + 14, a + int((b - a) * p), BAR_Y + 19), fill=accent)
