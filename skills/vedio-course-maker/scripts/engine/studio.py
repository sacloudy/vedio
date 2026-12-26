"""Declarative lesson.json compiler for the fixed dark-editorial visual style."""
from __future__ import annotations

from functools import partial
import hashlib
import json
from pathlib import Path
from typing import Any

from .core import Beat, Project, Scene
from .draw import (
    BG,
    DIM,
    FAINT,
    GOLD,
    INK,
    LILAC,
    PANEL,
    SKY,
    TEAL,
    SourceReader,
    ap,
    arrow,
    code_panel,
    compute_code_panels,
    dashed_line,
    header,
    icon,
    label,
    outline,
    packet,
    prose,
    takeaway,
    tint,
    wrap,
    F,
)
from .tts import DEFAULT_PRON

ACCENT_BY_KIND = {
    "teal": TEAL,
    "sky": SKY,
    "lilac": LILAC,
}


def _draw_diagram(d: Any, item: dict[str, Any], step: int, dt: float, hue: tuple[int, int, int]) -> None:
    kind = item.get("kind", "flow")
    beats = item["beats"]
    visuals = item.get("visual") or [b[1] for b in beats]
    count = len(beats)

    if kind in ("compare", "state"):
        start_y = 355 if count == 3 else 415
        gap = 164 if count == 3 else 200
        for i, b in enumerate(beats):
            name, desc = b[1], b[2]
            vis = visuals[i]
            y = start_y + i * gap
            a = ap(dt, 0.02, 0.50) if step == i else (1.0 if i < step else 0.0)
            col = GOLD if step == i else (hue if step > i else FAINT)
            outline(d, (74, y - 66, 1846, y + 66), tint(col, 0.065), tint(col, 0.85 if step == i else 0.38), 14, 2)
            icon(d, 141, y, f"{name} {vis}", col, 0.80)
            label(d, 208, y, name, 32, INK if i <= step else DIM, True, 395)
            d.line((631, y - 32, 631, y + 32), fill=FAINT, width=2)
            if a > 0:
                label(d, 667, y, vis, 29, tint(col, a), True, 395)
                prose(d, 1105, y, desc, 27, 691, INK if step == i else DIM, "lm", 2, False, alpha=a)
        return

    positions = [334, 960, 1586] if count == 3 else [560, 1360]
    card_half = 243 if count == 3 else 280
    for i, b in enumerate(beats):
        name, desc = b[1], b[2]
        vis = visuals[i]
        x = positions[i]
        on = step == i
        if i > 0:
            edge_a = 1.0 if i < step else (ap(dt, 0.02, 0.82) if on else 0.0)
            p0 = (positions[i - 1] + card_half + 2, 481)
            p1 = (x - card_half - 2, 481)
            dashed_line(d, p0, p1, FAINT, 8, 2)
            if edge_a > 0:
                arrow(d, p0, p1, GOLD if on else hue, width=4, prog=edge_a)
                if on:
                    packet(d, [p0, p1], edge_a, GOLD, 8)
        a = ap(dt, 0.16, 0.60) if on else (1.0 if step > i else 0.0)
        col = GOLD if on else (hue if step > i else FAINT)
        outline(
            d,
            (x - card_half, 336, x + card_half, 619),
            tint(col, 0.06),
            tint(col, 0.95 if on else 0.56),
            20,
            3 if on else 2,
        )
        label(d, x - card_half + 34, 375, f"0{i + 1}", 22, col, True, 74, mono=True)
        icon(d, x, 424, f"{name} {vis}", col, 1.10)
        label(d, x, 509, name, 34, INK if i <= step else DIM, True, card_half * 2 - 48, "mm")
        if a > 0:
            label(d, x, 567, vis, 27, tint(col, a), False, card_half * 2 - 56, "mm")
            prose(d, x, 690, desc, 26, card_half * 2 + 8, INK if on else DIM, "mm", 2, False, alpha=a)

    if kind == "loop" and step == count - 1:
        pts = [(positions[-1], 322), (positions[-1], 288), (positions[0], 288), (positions[0], 322)]
        d.line(pts, fill=hue, width=3)
        arrow(d, pts[-2], pts[-1], hue, width=3)
        packet(d, pts, ap(dt, 0.45, 0.85), GOLD, 7)


def _draw_code_scene(d: Any, item: dict[str, Any], step: int, dt: float, hue: tuple[int, int, int]) -> None:
    beats = item["beats"]
    count = len(beats)
    start_y = 366 if count == 3 else 420
    gap = 165 if count == 3 else 210
    for i, b in enumerate(beats):
        title, desc = b[1], b[2]
        y = start_y + i * gap
        on = i == step
        a = ap(dt, 0.0, 0.52) if on else (1.0 if i < step else 0.0)
        col = GOLD if on else (hue if i < step else FAINT)
        if i < count - 1:
            d.line((105, y + 14, 105, y + gap - 19), fill=FAINT, width=2)
        d.ellipse((92, y - 13, 118, y + 13), fill=BG, outline=col, width=3)
        if on:
            d.ellipse((99, y - 6, 111, y + 6), fill=GOLD)
        label(d, 148, y, title, 31, col if i <= step else DIM, True, 470)
        if a > 0:
            prose(d, 148, y + 66, desc, 26, 465, INK if on else DIM, "lm", 2, False, alpha=a)

    code = item["code"]
    mode = code["mode"]
    spans, size = item["_panels"][step]
    focus = set(code["focus"][step])
    code_panel(
        d,
        dt,
        item["_raw_lines"],
        spans,
        focus,
        mode=mode,
        header_title=item["_code_header"],
        badge_text=code.get("badge", "示意代码"),
        rect=(1846 - item["_panel_width"], 274, item["_panel_width"], 516),
        size=size,
    )


def _draw_quiz(d: Any, item: dict[str, Any], step: int, dt: float, hue: tuple[int, int, int]) -> None:
    label(d, 95, 345, "Q", 42, hue, True, 66, mono=True)
    prose(d, 175, 372, item["question"], 42, 1556, INK, "lm", 2, True)
    d.line((93, 507, 1825, 507), fill=FAINT, width=2)
    if step == 0:
        for i in range(3):
            x = 921 + 39 * i
            d.ellipse((x - 5, 648, x + 5, 658), fill=tint(hue, 0.3 + 0.7 * ap(dt, 0.15 + i * 0.25, 0.36)))
        label(d, 960, 743, "先想一想，再核对答案", 27, DIM, False, 1280, "mm")
    else:
        label(d, 95, 590, "A", 42, GOLD, True, 66, mono=True)
        prose(d, 175, 654, item["answer"], 35, 1556, INK, "lm", 4, False, alpha=ap(dt, 0.0, 0.50))


def _paint_scene(
    d: Any,
    t: float,
    sc: Scene,
    *,
    item: dict[str, Any],
    hue: tuple[int, int, int],
    series: str,
    version_badge: str,
    chapter_name: str,
) -> None:
    step = max(i for i in range(len(sc.beats)) if sc.at(i) <= t)
    dt = t - sc.at(step)
    if item.get("kind") == "quiz":
        _draw_quiz(d, item, step, dt, hue)
    else:
        if item.get("code"):
            _draw_code_scene(d, item, step, dt, hue)
        else:
            _draw_diagram(d, item, step, dt, hue)
        takeaway(d, item.get("takeaway", ""), ap(dt, 0.0, 0.45), hue)
    header(d, sc.chapter, sc.title, series, version_badge, chapter_name, hue)


def _prepare_code_item(item: dict[str, Any], reader: SourceReader | None) -> None:
    code = dict(item["code"])
    mode = code.get("mode")
    if not mode:
        mode = "illustrative" if "lines" in code else "real"
    if mode not in ("real", "illustrative"):
        raise ValueError(f"Unsupported code.mode: {mode!r}")
    code["mode"] = mode

    panel_width = 1196
    beats_count = len(item["beats"])
    focus = code.get("focus")
    if not isinstance(focus, list) or len(focus) != beats_count:
        raise ValueError(f"code.focus must have {beats_count} lists to match beats")

    if mode == "real":
        if reader is None:
            raise ValueError("lesson.json must set 'repo' when using code.mode='real'")
        rel_path = code["path"]
        file_path = reader.resolve_safe(rel_path)
        code["sha256"] = hashlib.sha256(file_path.read_bytes()).hexdigest()
        ranges = code["ranges"]
        shown = {n for lo, hi in ranges for n in range(lo, hi + 1)}
        for group in focus:
            if not set(group) <= shown:
                raise ValueError(f"Focus lines {group} outside ranges {ranges} in {rel_path}")
        raw_lines = {n: reader.line(rel_path, n) for n in sorted(shown)}
        header_title = rel_path
        head_rows = len(wrap(header_title, F(20, True), panel_width - 40).splitlines())
        header_h = 48 + 28 * head_rows
    else:
        lines_list = code.get("lines")
        if not isinstance(lines_list, list) or not lines_list:
            raise ValueError("code.lines must be a non-empty list of strings in illustrative mode")
        ranges = [[1, len(lines_list)]]
        code["ranges"] = ranges
        shown = set(range(1, len(lines_list) + 1))
        for group in focus:
            if not set(group) <= shown:
                raise ValueError(f"Illustrative focus lines {group} outside 1..{len(lines_list)}")
        raw_lines = {i + 1: str(line) for i, line in enumerate(lines_list)}
        header_title = code.get("title") or code.get("language") or "核心逻辑示意"
        header_h = 56

    item["code"] = code
    item["_raw_lines"] = raw_lines
    item["_code_header"] = header_title
    item["_panel_width"] = panel_width
    item["_panels"] = compute_code_panels(raw_lines, ranges, focus, header_h, panel_width, panel_height=516)


def resolve_repo_root(lesson_path: Path, raw: dict[str, Any]) -> Path | None:
    repo = raw.get("repo")
    if not repo:
        return None
    p = Path(repo)
    if not p.is_absolute():
        p = (lesson_path.parent / p).resolve()
    return p


def build_project(lesson_path: Path, *, fps_override: int | None = None) -> Project:
    lesson_path = lesson_path.resolve()
    raw = json.loads(lesson_path.read_text(encoding="utf-8"))
    repo_root = resolve_repo_root(lesson_path, raw)
    reader = SourceReader(repo_root) if repo_root else None

    hue = ACCENT_BY_KIND.get(str(raw.get("accent", "teal")).lower(), TEAL)
    series = raw.get("series") or raw.get("topic") or raw["title"]
    ver_parts = [p for p in [raw.get("versionLabel", ""), (raw.get("commit") or "")[:8]] if p]
    version_badge = "  /  ".join(ver_parts)
    fps = int(fps_override or raw.get("fps", 30))

    pron = dict(DEFAULT_PRON)
    if isinstance(raw.get("pron"), dict):
        pron.update(raw["pron"])
    pron_file = lesson_path.parent / "pron.json"
    if pron_file.is_file():
        pron.update(json.loads(pron_file.read_text(encoding="utf-8")))

    scenes: list[Scene] = []
    chapters_nav: dict[int, str] = {}

    for ch_no, ch in enumerate(raw["chapters"], 1):
        chapters_nav[ch_no] = ch.get("nav") or ch["name"][:4]
        chapter_items = [dict(sc) for sc in ch["scenes"]]
        if ch.get("question") and ch.get("answer"):
            chapter_items.append(
                {
                    "kind": "quiz",
                    "title": "本章自测",
                    "question": ch["question"],
                    "answer": ch["answer"],
                    "beats": [
                        [ch["question"], "问题", ""],
                        [ch["answer"], "解答", ""],
                    ],
                }
            )

        for item in chapter_items:
            if item.get("code"):
                _prepare_code_item(item, reader)
            beats_raw = item["beats"]
            anim_dur = 1.35 if item.get("kind") in ("flow", "loop") else 0.85
            beats: list[Beat] = []
            for row in beats_raw:
                say = str(row[0])
                action = str(row[1]) if len(row) > 1 else ""
                detail = str(row[2]) if len(row) > 2 else ""
                cap = str(row[3]) if len(row) > 3 and row[3] else None
                beats.append(Beat(say=say, anim=anim_dur, cap=cap, action=action, detail=detail))
            sc = Scene(
                chapter=ch_no,
                title=item["title"],
                beats=beats,
                draw=partial(
                    _paint_scene,
                    item=item,
                    hue=hue,
                    series=series,
                    version_badge=version_badge,
                    chapter_name=ch["name"],
                ),
                item=item,
                hold_current_beat=True,
            )
            scenes.append(sc)

    return Project(
        name=raw["courseId"],
        series=series,
        version_badge=version_badge,
        chapters=chapters_nav,
        scenes=scenes,
        raw=raw,
        repo_root=str(repo_root) if repo_root else None,
        voice=raw.get("voice", "zh-CN-YunxiNeural"),
        rate=raw.get("rate", "+6%"),
        pron=pron,
        fps=fps,
        nav=True,
    )
