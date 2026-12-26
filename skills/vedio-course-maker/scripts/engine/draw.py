"""Fixed dark-editorial palette, typography, vector pictograms, and dual-mode code panel."""
from __future__ import annotations

from functools import lru_cache
import math
import os
from pathlib import Path
import re
from typing import Any

from PIL import ImageFont

W, H = 1920, 1080
CAP_TOP = 899
CAP_Y = 952


def rgb(hex_str: str) -> tuple[int, int, int]:
    return tuple(bytes.fromhex(hex_str))  # type: ignore[return-value]


BG = rgb("0c0c0f")
PANEL = rgb("15191f")
INK = rgb("ece9e3")
DIM = rgb("b4b8c2")
FAINT = rgb("41444c")
GOLD = rgb("e6c978")      # Reserved exclusively for active beat focus
TEAL = rgb("65beb5")
SKY = rgb("70c7e2")
LILAC = rgb("b39bdc")
ROSE = rgb("d88fae")
COMMENT_GREEN = (134, 239, 172)
CODE_DIM = (203, 213, 225)
GRAY = rgb("929397")


def _pick_font(env: str, candidates: list[tuple[str, int]]) -> tuple[str, int]:
    override = os.environ.get(env)
    if override:
        path, _, idx = override.partition(":")
        return path, int(idx or 0)
    for path, idx in candidates:
        if os.path.exists(path):
            return path, idx
    raise FileNotFoundError(f"Font not found. Set {env}=/path/to/font.ttc[:index]")


_NOTO = "/usr/share/fonts/opentype/noto/"
CJK_F = _pick_font(
    "VEDIO_FONT_CJK",
    [
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/System/Library/Fonts/PingFang.ttc", 0),
        ("/System/Library/Fonts/STHeiti Light.ttc", 0),
        (_NOTO + "NotoSansCJK-Regular.ttc", 2),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ],
)
CJKB_F = _pick_font(
    "VEDIO_FONT_CJK_BOLD",
    [
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 1),
        ("/System/Library/Fonts/PingFang.ttc", 0),
        ("/System/Library/Fonts/STHeiti Medium.ttc", 0),
        (_NOTO + "NotoSansCJK-Bold.ttc", 2),
        CJK_F,
    ],
)
MONO_F = _pick_font(
    "VEDIO_FONT_MONO",
    [
        ("/System/Library/Fonts/Menlo.ttc", 0),
        ("/System/Library/Fonts/Monaco.ttf", 0),
        (_NOTO + "NotoSansCJK-Regular.ttc", 7),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 0),
        CJK_F,
    ],
)

_FONT_CACHE: dict[tuple[int, bool, bool], ImageFont.FreeTypeFont] = {}


def F(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    key = (int(size), bold, mono)
    if key not in _FONT_CACHE:
        path, idx = MONO_F if mono else (CJKB_F if bold else CJK_F)
        _FONT_CACHE[key] = ImageFont.truetype(path, int(size), index=idx)
    return _FONT_CACHE[key]


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def ease(x: float) -> float:
    x = clamp(x)
    return x * x * (3.0 - 2.0 * x)


def ap(t: float, t0: float, dur: float = 0.55) -> float:
    return ease((t - t0) / dur) if dur > 0 else (1.0 if t >= t0 else 0.0)


def mix(color: tuple[int, int, int], alpha: float, base: tuple[int, int, int] = BG) -> tuple[int, int, int]:
    a = clamp(alpha)
    return (
        int(base[0] + (color[0] - base[0]) * a),
        int(base[1] + (color[1] - base[1]) * a),
        int(base[2] + (color[2] - base[2]) * a),
    )


def tint(color: tuple[int, int, int], alpha: float, base: tuple[int, int, int] = BG) -> tuple[int, int, int]:
    return mix(color, alpha, base)


def lerp(p: tuple[float, float], q: tuple[float, float], a: float) -> tuple[float, float]:
    return (p[0] + (q[0] - p[0]) * a, p[1] + (q[1] - p[1]) * a)


TEXT_LOG: list[tuple[tuple[float, float, float, float], str, str]] = []


def text(
    d: Any,
    xy: tuple[float, float],
    s: str,
    font: ImageFont.FreeTypeFont,
    color: tuple[int, int, int],
    a: float = 1.0,
    anchor: str = "la",
    base: tuple[int, int, int] = BG,
    spacing: int = 8,
    zone: str = "body",
) -> None:
    if a <= 0 or not s:
        return
    align = "center" if anchor.startswith("m") else ("right" if anchor.startswith("r") else "left")
    d.multiline_text(xy, s, font=font, fill=mix(color, a, base), anchor=anchor, spacing=spacing, align=align)
    if a > 0.5:
        TEXT_LOG.append((d.multiline_textbbox(xy, s, font=font, anchor=anchor, spacing=spacing), s, zone))


@lru_cache(maxsize=2048)
def wrap(s: str, font: ImageFont.FreeTypeFont, maxw: float) -> str:
    """Wrap CJK prose while keeping English identifiers intact."""
    if font.getlength(s) <= maxw:
        return s
    tokens = re.findall(r"[A-Za-z0-9_./:-]+|[^A-Za-z0-9_./:-]", s)
    boundaries: list[int] = []
    cursor = 0
    for token in tokens[:-1]:
        cursor += len(token)
        boundaries.append(cursor)
    candidates = [
        i
        for i in boundaries
        if font.getlength(s[:i].rstrip()) <= maxw and font.getlength(s[i:].lstrip()) <= maxw
    ]
    if candidates:
        i = min(
            candidates,
            key=lambda idx: abs(font.getlength(s[:idx]) - font.getlength(s[idx:]))
            + (0 if s[idx - 1] in "，。：；、？！ " else 200),
        )
        return s[:i].rstrip() + "\n" + s[i:].lstrip()
    out: list[str] = []
    cur = ""
    for token in tokens:
        if cur and font.getlength(cur + token) > maxw:
            out.append(cur.rstrip())
            cur = token.lstrip()
        else:
            cur += token
    return "\n".join(out + [cur.rstrip()])


@lru_cache(maxsize=2048)
def fit(s: str, size: int, bold: bool, maxw: float, mono: bool = False) -> ImageFont.FreeTypeFont:
    for z in range(size, 15, -1):
        font = F(z, bold, mono)
        if all(font.getlength(line) <= maxw for line in s.splitlines()):
            return font
    raise ValueError(f"Label exceeds width {maxw}px even at 16px: {s!r}")


@lru_cache(maxsize=4096)
def fit_prose(s: str, size: int, maxw: float, max_lines: int = 2, bold: bool = False) -> tuple[str, ImageFont.FreeTypeFont]:
    for z in range(size, 16, -1):
        font = F(z, bold)
        wrapped = wrap(s, font, maxw)
        if wrapped.count("\n") < max_lines and all(font.getlength(row) <= maxw for row in wrapped.splitlines()):
            return wrapped, font
    raise ValueError(f"Prose exceeds {max_lines} lines at width {maxw}px: {s!r}")


def label(
    d: Any,
    x: float,
    y: float,
    s: str,
    size: int,
    fill: tuple[int, int, int] = INK,
    bold: bool = False,
    w: float = 1600,
    anchor: str = "lm",
    mono: bool = False,
    base: tuple[int, int, int] = BG,
    zone: str = "body",
) -> None:
    font = fit(s, size, bold, w, mono)
    text(d, (x, y), s, font, fill, anchor=anchor, base=base, zone=zone)


def prose(
    d: Any,
    x: float,
    y: float,
    s: str,
    size: int,
    w: float,
    fill: tuple[int, int, int] = INK,
    anchor: str = "mm",
    max_lines: int = 2,
    bold: bool = False,
    zone: str = "body",
    alpha: float = 1.0,
) -> None:
    wrapped, font = fit_prose(s, size, w, max_lines, bold)
    text(d, (x, y), wrapped, font, fill, alpha, anchor=anchor, base=BG, spacing=12, zone=zone)


def outline(
    d: Any,
    bounds: tuple[float, float, float, float],
    fill: tuple[int, int, int],
    edge: tuple[int, int, int],
    r: int = 16,
    width: int = 2,
) -> None:
    d.rounded_rectangle(bounds, r, fill=fill, outline=edge, width=width)


def dashed_line(d: Any, p: tuple[float, float], q: tuple[float, float], color: tuple[int, int, int], dash: int = 10, width: int = 2) -> None:
    n = max(1, int(math.dist(p, q) // dash))
    for i in range(0, n, 2):
        d.line([lerp(p, q, i / n), lerp(p, q, min(1.0, (i + 1) / n))], fill=color, width=width)


def arrow(
    d: Any,
    p: tuple[float, float],
    q: tuple[float, float],
    color: tuple[int, int, int],
    width: int = 4,
    prog: float = 1.0,
) -> None:
    if prog <= 0:
        return
    q2 = lerp(p, q, clamp(prog))
    d.line([p, q2], fill=color, width=width)
    ang = math.atan2(q2[1] - p[1], q2[0] - p[0])
    s = 15
    d.polygon(
        [
            q2,
            (q2[0] - s * math.cos(ang - 0.4), q2[1] - s * math.sin(ang - 0.4)),
            (q2[0] - s * math.cos(ang + 0.4), q2[1] - s * math.sin(ang + 0.4)),
        ],
        fill=color,
    )


def packet(d: Any, path: list[tuple[float, float]], prog: float, color: tuple[int, int, int] = GOLD, r: int = 8, tail: float = 0.14) -> None:
    if prog <= 0 or prog >= 1:
        return
    segs = list(zip(path, path[1:]))
    lengths = [math.dist(a, b) for a, b in segs]
    tot = sum(lengths)
    if tot <= 0:
        return

    def at(u: float) -> tuple[float, float]:
        dist = clamp(u) * tot
        for (a, b), seg_len in zip(segs, lengths):
            if dist <= seg_len:
                return lerp(a, b, dist / seg_len if seg_len else 0.0)
            dist -= seg_len
        return path[-1]

    for k in range(5, 0, -1):
        pt = at(prog - tail * k / 5)
        rr = r * (1.0 - k / 7.0)
        d.ellipse((pt[0] - rr, pt[1] - rr, pt[0] + rr, pt[1] + rr), fill=mix(color, 0.5 * (1.0 - k / 6.0)))
    pt = at(prog)
    d.ellipse((pt[0] - r, pt[1] - r, pt[0] + r, pt[1] + r), fill=color)


def icon(d: Any, x: float, y: float, text_hint: str, color: tuple[int, int, int], scale: float = 1.0) -> None:
    """Minimal vector stroke pictograms chosen from semantic keywords."""
    cx, cy = int(x), int(y)

    def line(*pts: tuple[float, float], w: int = 4) -> None:
        d.line([(cx + int(a * scale), cy + int(b * scale)) for a, b in pts], fill=color, width=w, joint="curve")

    def bnd(x1: float, y1: float, x2: float, y2: float) -> tuple[float, float, float, float]:
        return (cx + x1 * scale, cy + y1 * scale, cx + x2 * scale, cy + y2 * scale)

    def circle(x1: float, y1: float, r: float, fill: tuple[int, int, int] | None = None) -> None:
        d.ellipse(bnd(x1 - r, y1 - r, x1 + r, y1 + r), outline=color, fill=fill, width=4)

    def has(pattern: str) -> bool:
        return bool(re.search(pattern, text_hint, re.I))

    if has(r"检索|召回|搜索|查询|查找|定位|核对|find|search|query"):
        circle(-7, -7, 20)
        line((8, 8), (27, 27), w=6)
    elif has(r"磁盘|数据库|持久|存储|落盘|SQLite|写入|快照|WAL|fsync|checkpoint|store"):
        d.ellipse(bnd(-26, -28, 26, -10), outline=color, width=4)
        for dy in (-6, 7, 19):
            d.arc(bnd(-26, dy - 9, 26, dy + 9), 0, 180, fill=color, width=4)
        line((-26, -19), (-26, 19))
        line((26, -19), (26, 19))
    elif has(r"回滚|重试|重放|恢复|重启|继续|重连|resume|recover|replay|loop"):
        d.arc(bnd(-24, -24, 24, 24), -48, 236, fill=color, width=4)
        line((-24, -17), (-10, -23), (-7, -7))
        line((-5, -8), (10, 0), (-5, 9), (-5, -8))
    elif has(r"文件|文档|代码|日志|记录|源码|json|file|log|record"):
        line((-19, 26), (-19, -26), (5, -26), (20, -11), (20, 26), (-19, 26))
        line((4, -25), (4, -11), (19, -11))
        for dy in (-2, 8, 17):
            line((-9, dy), (10 if dy < 15 else 3, dy), w=3)
    elif has(r"完成|成功|校验|通过|确认|安全|crc|ok|pass|valid"):
        circle(0, 0, 26)
        line((-13, 0), (-3, 10), (15, -10), w=5)
    elif has(r"失败|错误|拒绝|终止|异常|崩溃|损坏|crash|error|fail|torn"):
        line((-28, 23), (0, -26), (28, 23), (-28, 23))
        line((0, -8), (0, 5))
        circle(0, 14, 2, color)
    elif has(r"状态|排队|调度|等待|时间|轮次|中断|queue|state|timer"):
        circle(0, 0, 25)
        line((0, -16), (0, 0), (13, 7))
    else:
        for a, b in [(-20, -15), (20, -15), (0, 19)]:
            circle(a, b, 8)
        line((-11, -15), (11, -15))
        line((17, -8), (4, 12))
        line((-17, -8), (-4, 12))


# ---------- Source & Dual-Mode Code Panel ----------

class SourceReader:
    """Read-only source repository reader for real-mode code panels."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self._cache: dict[str, list[str]] = {}

    def resolve_safe(self, rel_path: str) -> Path:
        candidate = (self.root / rel_path).resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError(f"Source path escapes repo root: {rel_path}")
        if not candidate.is_file():
            raise FileNotFoundError(f"Source file not found: {candidate}")
        return candidate

    def lines(self, rel_path: str) -> list[str]:
        if rel_path not in self._cache:
            target = self.resolve_safe(rel_path)
            self._cache[rel_path] = target.read_text(encoding="utf-8").splitlines()
        return self._cache[rel_path]

    def line(self, rel_path: str, n: int) -> str:
        rows = self.lines(rel_path)
        if n < 1 or n > len(rows):
            raise IndexError(f"Line {n} out of bounds for {rel_path} (1..{len(rows)})")
        return rows[n - 1]


def _code_line(d: Any, xy: tuple[float, float], s: str, mono: ImageFont.FreeTypeFont, size: int, color: tuple[int, int, int], a: float, base: tuple[int, int, int]) -> None:
    """Render mixed ASCII/CJK source lines without missing-glyph tofu boxes."""
    x, y = xy
    for run in re.findall(r"[^\u2e80-\uffff]+|[\u2e80-\uffff]+", s):
        font = F(size) if ord(run[0]) >= 0x2E80 else mono
        text(d, (x, y), run, font, color, a, base=base)
        x += font.getlength(run)


@lru_cache(maxsize=8192)
def code_wrap(s: str, size: int, width: float) -> tuple[str, ...]:
    """Visually wrap source without dropping characters."""
    mono = F(size, mono=True)

    def measure(val: str) -> float:
        return sum(
            (F(size) if ord(run[0]) >= 0x2E80 else mono).getlength(run)
            for run in re.findall(r"[^\u2e80-\uffff]+|[\u2e80-\uffff]+", val)
        )

    rows: list[str] = []
    while s and measure(s) > width:
        lo, hi = 1, len(s)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if measure(s[:mid]) <= width:
                lo = mid
            else:
                hi = mid - 1
        cut = lo
        breaks = [m.end() for m in re.finditer(r"\s+|(?<=[,;(){}])", s[:cut])]
        if breaks and breaks[-1] >= cut * 0.45:
            cut = breaks[-1]
        rows.append(s[:cut])
        s = s[cut:]
    rows.append(s)
    return tuple(rows)


def compute_code_panels(
    raw_lines: dict[int, str],
    ranges: list[list[int]],
    focus_sets: list[list[int]],
    header_height: int,
    width: int,
    panel_height: int = 516,
) -> list[tuple[list[list[int]], int]]:
    """Budget physical rows including wrapped lines; shrink to active context only if needed."""
    all_nums = [n for lo, hi in ranges for n in range(lo, hi + 1)]
    norm = {n: raw_lines[n].replace("\t", "  ") for n in all_nums}

    def try_layout(numbers: list[int] | set[int]) -> tuple[list[list[int]], int] | None:
        ordered = sorted(numbers)
        spans: list[list[int]] = []
        for n in ordered:
            if spans and spans[-1][1] + 1 == n:
                spans[-1][1] = n
            else:
                spans.append([n, n])
        ind = min((len(norm[n]) - len(norm[n].lstrip(" ")) for n in ordered if norm[n].strip()), default=0)
        for z in range(24, 17, -1):
            num_right = max(62, int(22 + F(z, mono=True).getlength(str(spans[-1][1]))))
            avail = width - num_right - 36
            count = sum(len(code_wrap(norm[n][ind:], z, avail)) for n in ordered) + max(0, len(spans) - 1)
            if header_height + count * int(z * 1.45) <= panel_height - 14:
                return spans, z
        return None

    full = try_layout(all_nums)
    if full is not None:
        return [full] * len(focus_sets)

    result: list[tuple[list[list[int]], int]] = []
    for active in focus_sets:
        selected = set(active or all_nums[:1])
        if try_layout(selected) is None:
            raise ValueError(f"Focus lines {active} do not fit inside code panel")
        for n in sorted(set(all_nums) - selected, key=lambda v: (min(abs(v - k) for k in selected), v)):
            if try_layout(selected | {n}) is not None:
                selected.add(n)
        chosen = try_layout(selected)
        assert chosen is not None
        result.append(chosen)
    return result


def code_panel(
    d: Any,
    dt: float,
    raw_lines: dict[int, str],
    spans: list[list[int]],
    focus: set[int],
    *,
    mode: str,
    header_title: str,
    badge_text: str = "",
    rect: tuple[int, int, int, int] = (650, 274, 1196, 516),
    size: int = 22,
) -> None:
    """Render real source code OR explicitly badged illustrative/pseudo code."""
    X, Y, Wd, Hd = rect
    mono = F(size, mono=True)
    lh = int(size * 1.45)
    edge = tint(LILAC, 0.45) if mode == "illustrative" else (51, 65, 85)
    d.rounded_rectangle((X, Y, X + Wd, Y + Hd), 16, fill=PANEL, outline=edge, width=2)

    y = Y + 16
    if mode == "illustrative":
        pill = badge_text or "示意代码"
        pf = F(18, True)
        pw = int(pf.getlength(pill)) + 24
        d.rounded_rectangle((X + 20, y - 2, X + 20 + pw, y + 28), 8, fill=tint(LILAC, 0.22, PANEL), outline=LILAC, width=1)
        text(d, (X + 20 + pw / 2, y + 13), pill, pf, LILAC, 1.0, anchor="mm", base=PANEL)
        title_x = X + 34 + pw
        title_max = Wd - (title_x - X) - 20
        wrapped_title = wrap(header_title, F(20, True), title_max)
        text(d, (title_x, y + 2), wrapped_title, F(20, True), INK, 1.0, base=PANEL)
        y += max(34, 28 * len(wrapped_title.splitlines()) + 8)
    else:
        wrapped_path = wrap(header_title, F(20, True), Wd - 40)
        text(d, (X + 20, y), wrapped_path, F(20, True), SKY, 1.0, base=PANEL)
        y += 28 * len(wrapped_path.splitlines())
        range_label = " / ".join(f"L{lo}–{hi}" if lo != hi else f"L{lo}" for lo, hi in spans)
        text(d, (X + 20, y), range_label, F(18), DIM, 1.0, base=PANEL)
        y += 30

    nums = [n for lo, hi in spans for n in range(lo, hi + 1)]
    norm = {n: raw_lines[n].replace("\t", "  ") for n in nums}
    ind = min((len(norm[n]) - len(norm[n].lstrip(" ")) for n in nums if norm[n].strip()), default=0)
    last_num = spans[-1][1]
    num_right = max(62, int(22 + mono.getlength(str(last_num))))
    code_left = num_right + 16

    ha = ap(dt, 0.0, 0.35)
    prev: int | None = None
    for n in nums:
        if prev is not None and n != prev + 1:
            text(d, (X + code_left, y - 4), "...", mono, DIM, 1.0, base=PANEL)
            y += lh
        on = n in focus
        row_base = PANEL
        wrapped_rows = code_wrap(norm[n][ind:], size, Wd - code_left - 20)
        for ri, row_str in enumerate(wrapped_rows):
            if y + lh > Y + Hd - 10:
                raise ValueError(f"Code panel vertical overflow at line {n} ({header_title})")
            if on:
                row_base = mix((92, 76, 24), ha, PANEL)
                d.rectangle((X + 8, y - 2, X + Wd - 8, y + lh - 4), fill=row_base)
                d.rectangle((X + 8, y - 2, X + 14, y + lh - 4), fill=mix(GOLD, ha, PANEL))
            if ri == 0:
                text(d, (X + num_right, y), str(n), mono, GOLD if on else GRAY, 1.0, anchor="ra", base=row_base)
            stripped = norm[n][ind:].lstrip()
            col = COMMENT_GREEN if stripped.startswith(("//", "#", "--")) else (INK if on else CODE_DIM)
            _code_line(d, (X + code_left, y), row_str, mono, size, col, 1.0, row_base)
            y += lh
        prev = n


# ---------- Fixed 4-Zone Header / Takeaway / Subtitle ----------

def header(d: Any, num: int, title: str, series: str, version_badge: str, chapter_name: str, hue: tuple[int, int, int]) -> None:
    d.line((72, 110, 1848, 110), fill=FAINT, width=2)
    for i, h in enumerate((17, 30, 22)):
        d.rounded_rectangle((73 + 14 * i, 75 - h, 82 + 14 * i, 75), 2, fill=hue)
    label(d, 139, 60, series, 31, hue, True, w=720, zone="head")
    if version_badge:
        label(d, 1847, 60, version_badge, 24, DIM, False, w=740, anchor="rm", zone="head")
    label(d, 74, 158, f"{num:02}  /  {chapter_name}", 26, hue, True, w=1200, zone="head")
    label(d, 72, 221, title, 48, INK, True, w=1730, zone="head")


def takeaway(d: Any, s: str, show: float, hue: tuple[int, int, int]) -> None:
    if not s:
        return
    bar_color = tint(hue, 0.65 + 0.35 * clamp(show))
    d.rounded_rectangle((74, 823, 80, 858), 3, fill=bar_color)
    label(d, 104, 840, s, 30, INK, True, w=1720)


def subtitle(d: Any, s: str, alpha: float = 1.0) -> None:
    d.line((72, CAP_TOP, 1848, CAP_TOP), fill=FAINT, width=2)
    if s and alpha > 0:
        prose(d, 960, CAP_Y, s, 34, 1736, INK, "mm", 2, False, zone="cap", alpha=alpha)
