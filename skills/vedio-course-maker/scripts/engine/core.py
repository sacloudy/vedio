"""Timeline model with audio-driven, integer-frame-locked layout."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable

PRE = 0.0
POST = 0.45
TAIL = 0.45
FADE = 0.35


@dataclass
class Beat:
    say: str
    anim: float = 1.35
    cap: str | None = None
    action: str = ""
    detail: str = ""
    # Populated during layout
    a0: float = 0.0
    v0: float = 0.0
    vlen: float = 0.0
    wav: str = ""
    alen: float = 0.0


@dataclass
class Scene:
    chapter: int
    title: str
    beats: list[Beat]
    draw: Callable[..., None]
    item: dict[str, Any] = field(default_factory=dict)
    v0: float = 0.0
    dur: float = 0.0
    hold_current_beat: bool = True

    def at(self, index: int) -> float:
        return self.beats[index].a0

    @property
    def anim_len(self) -> float:
        return sum(b.anim for b in self.beats)

    def anim_time(self, v: float) -> float:
        """Map scene-local video seconds to beat-frozen animation seconds."""
        for b in self.beats:
            if v < b.v0 + b.vlen:
                mapped = b.a0 + min(max(v - b.v0, 0.0), b.anim)
                end = b.a0 + b.anim
                if self.hold_current_beat and mapped >= end and b.anim > 0:
                    return math.nextafter(end, b.a0)
                return mapped
        return self.anim_len

    def caption(self, v: float) -> tuple[Beat | None, float]:
        for i, b in enumerate(self.beats):
            if v < b.v0 + b.vlen or i == len(self.beats) - 1:
                return b, v - b.v0
        return None, 0.0


@dataclass
class Project:
    name: str
    series: str
    version_badge: str
    chapters: dict[int, str]
    scenes: list[Scene]
    raw: dict[str, Any]
    repo_root: str | None = None
    voice: str = "zh-CN-YunxiNeural"
    rate: str = "+6%"
    pron: dict[str, str] = field(default_factory=dict)
    fps: int = 30
    nav: bool = True
    _total: float = 0.0
    _chapters: list[tuple[int, str, float, float]] = field(default_factory=list)


def locked_layout(project: Project, durations: list[float]) -> tuple[float, list[tuple[int, str, float, float]]]:
    """Align every scene to an integral frame count so video, audio, SRT, and source-map never drift."""
    it = iter(durations)
    frame = 0
    chap_bounds: dict[int, list[float]] = {}
    for sc in project.scenes:
        sc.v0 = frame / project.fps
        a = 0.0
        v = FADE * 0.6
        for b in sc.beats:
            b.alen = float(next(it))
            b.a0 = a
            b.v0 = v
            b.vlen = max(b.anim, PRE + b.alen + POST)
            a += b.anim
            v += b.vlen
        sc.dur = v + TAIL
        if sc.item.get("kind") == "quiz" and len(sc.beats) >= 2:
            sc.beats[0].vlen += 0.85
            sc.beats[1].v0 += 0.85
            sc.dur += 0.85
        frames_in_scene = max(1, math.ceil(sc.dur * project.fps))
        sc.dur = frames_in_scene / project.fps
        frame += frames_in_scene
        entry = chap_bounds.setdefault(sc.chapter, [sc.v0, 0.0])
        entry[1] = frame / project.fps - entry[0]

    total = frame / project.fps
    chapters = [
        (no, project.chapters.get(no, ""), start, dur)
        for no, (start, dur) in sorted(chap_bounds.items(), key=lambda kv: kv[1][0])
    ]
    project._total = total
    project._chapters = chapters
    return total, chapters
