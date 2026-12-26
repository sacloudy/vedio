"""Validate declarative lesson.json against fixed-style rules and source boundaries."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from engine.studio import build_project

COURSE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
VALID_KINDS = {"flow", "loop", "compare", "state", "code"}


def validate_lesson(lesson_path: Path) -> dict[str, Any]:
    lesson_path = lesson_path.resolve()
    raw = json.loads(lesson_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    warnings: list[str] = []

    course_id = str(raw.get("courseId", ""))
    if not COURSE_ID_RE.fullmatch(course_id):
        errors.append(f"Invalid courseId {course_id!r}: must match ^[a-z0-9][a-z0-9_-]{{0,79}}$")

    for req in ("title", "chapters"):
        if not raw.get(req):
            errors.append(f"Missing required root field: {req}")

    chapters = raw.get("chapters") or []
    real_scenes = 0
    illustrative_scenes = 0
    total_scenes = 0
    total_beats = 0

    for ci, ch in enumerate(chapters, 1):
        if not ch.get("name"):
            errors.append(f"Chapter {ci} missing name")
        scenes = ch.get("scenes") or []
        if not scenes:
            errors.append(f"Chapter {ci} has no scenes")
        for si, sc in enumerate(scenes, 1):
            total_scenes += 1
            kind = sc.get("kind", "flow")
            if kind not in VALID_KINDS:
                errors.append(f"Ch{ci}.S{si}: invalid kind {kind!r} (expected one of {sorted(VALID_KINDS)})")
            beats = sc.get("beats") or []
            if not (2 <= len(beats) <= 3):
                errors.append(f"Ch{ci}.S{si}: beats must have 2 or 3 items (got {len(beats)})")
            for bi, b in enumerate(beats, 1):
                total_beats += 1
                if not isinstance(b, list) or len(b) < 3:
                    errors.append(f"Ch{ci}.S{si}.B{bi}: beat must be [say, action, detail]")
                    continue
                if len(str(b[0]).strip()) < 4:
                    warnings.append(f"Ch{ci}.S{si}.B{bi}: very short narration {b[0]!r}")
                if len(str(b[1])) > 16:
                    warnings.append(f"Ch{ci}.S{si}.B{bi}: action title >16 chars may shrink font: {b[1]!r}")
            if not sc.get("takeaway"):
                warnings.append(f"Ch{ci}.S{si}: takeaway is empty")
            code = sc.get("code")
            if code:
                mode = code.get("mode") or ("illustrative" if "lines" in code else "real")
                if mode == "real":
                    real_scenes += 1
                    if not code.get("path") or not code.get("ranges"):
                        errors.append(f"Ch{ci}.S{si}: real code scene requires path and ranges")
                elif mode == "illustrative":
                    illustrative_scenes += 1
                    lines = code.get("lines") or []
                    if not lines:
                        errors.append(f"Ch{ci}.S{si}: illustrative code scene requires non-empty lines")
                    elif len(lines) > 16:
                        warnings.append(f"Ch{ci}.S{si}: illustrative code has {len(lines)} lines (>16 may clip or shrink)")
                else:
                    errors.append(f"Ch{ci}.S{si}: invalid code.mode {mode!r}")
            else:
                visual = sc.get("visual")
                if visual is not None and len(visual) != len(beats):
                    errors.append(f"Ch{ci}.S{si}: visual length ({len(visual)}) != beats length ({len(beats)})")

    if not errors:
        try:
            build_project(lesson_path)
        except Exception as exc:
            errors.append(f"Compile/layout check failed: {exc}")

    return {
        "ok": len(errors) == 0,
        "courseId": course_id,
        "chapters": len(chapters),
        "scenes": total_scenes,
        "beats": total_beats,
        "realCodeScenes": real_scenes,
        "illustrativeCodeScenes": illustrative_scenes,
        "errors": errors,
        "warnings": warnings,
    }
