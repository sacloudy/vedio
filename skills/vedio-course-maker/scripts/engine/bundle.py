"""Export a Vedio v2 Contract-compliant <course-bundle>/ ready for `vedio publish`."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from PIL import Image, ImageStat

from .core import locked_layout
from .render import write_timeline_artifacts
from .studio import build_project


def _clock(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    return f"{m:02}:{s:02}"


def _extract_screenshots(
    project: Any,
    actions: list[dict[str, Any]],
    chapters: list[dict[str, Any]],
    mp4: Path,
    dest_dir: Path,
    duration: float,
) -> list[dict[str, Any]]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    shots: list[dict[str, Any]] = []
    for ch_no, ch in enumerate(project.raw["chapters"], 1):
        ch_start = chapters[ch_no - 1]["start"]
        ch_end = chapters[ch_no]["start"] if ch_no < len(chapters) else duration
        # Pick up to 2 distinct non-quiz scenes per chapter
        ch_scenes = [sc for sc in ch["scenes"]]
        chosen_indices = [0] if len(ch_scenes) == 1 else [0, len(ch_scenes) - 1]
        for slot, sc_idx in enumerate(chosen_indices, 1):
            sc_title = ch_scenes[sc_idx]["title"]
            rows = [r for r in actions if r["chapter"] == ch_no and r["title"] == sc_title and r["kind"] != "quiz"]
            if not rows:
                continue
            pick = max(rows, key=lambda r: (len(r.get("focus") or []), r["start"])) if rows[-1].get("codeMode") else rows[-1]
            t = min(ch_end - 0.1, max(ch_start + 0.1, pick["start"] + 0.65 * (pick["end"] - pick["start"])))
            out_img = dest_dir / f"{ch_no:02}-{slot}.jpg"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.6f}", "-i", str(mp4), "-frames:v", "1", "-q:v", "2", str(out_img)],
                check=True,
            )
            im = Image.open(out_img)
            if im.size != (1920, 1080) or ImageStat.Stat(im.convert("L")).stddev[0] <= 5.0:
                raise RuntimeError(f"Screenshot QA failed for {out_img}: size={im.size}")
            shots.append(
                {
                    "chapter": ch_no,
                    "at": round(t, 6),
                    "title": sc_title,
                    "point": ch_scenes[sc_idx].get("takeaway", ""),
                    "file": f"screenshots/{out_img.name}",
                }
            )
    return shots


def _build_guide_markdown(
    project: Any,
    chapters: list[dict[str, Any]],
    shots: list[dict[str, Any]],
    duration: float,
    real_source_count: int,
    illustrative_count: int,
) -> str:
    raw = project.raw
    lines: list[str] = [
        f"# {raw['title']}",
        "",
        f"[从头播放](video.mp4#t=0.000000) · {_clock(round(duration))} · {len(chapters)} 章 · [中文字幕](subtitles.zh.srt)",
        "",
        f"**学习目标**　{raw.get('goal') or raw.get('summary', '')}",
        "",
    ]
    if illustrative_count > 0 or real_source_count > 0:
        lines.append(
            f"> 证据说明：本课包含 {real_source_count} 条绑定真实源码快照的时间轴定位"
            + (f"与 {illustrative_count} 处教学示意代码/伪码（示意代码仅用于原理说明，不纳入源码文件核验）。" if illustrative_count else "。")
        )
        lines.append("")

    # Overview table
    lines.extend(["## 章节总览", "", "| 章节 | 时间 | 核心结论 |", "| --- | --- | --- |"])
    for i, (ch, cut) in enumerate(zip(raw["chapters"], chapters), 1):
        end_t = chapters[i]["start"] if i < len(chapters) else duration
        summary = ch.get("summary", "").replace("|", "&#124;")
        lines.append(f"| {i} · {ch['name']} | [{_clock(cut['start'])}](video.mp4#t={cut['start']:.6f}) – {_clock(end_t)} | {summary} |")
    lines.append("")

    # Per-chapter sections
    for i, (ch, cut) in enumerate(zip(raw["chapters"], chapters), 1):
        end_t = chapters[i]["start"] if i < len(chapters) else duration
        lines.extend(
            [
                f"## 第 {i} 章：{ch['name']}",
                "",
                f"[{_clock(cut['start'])}](video.mp4#t={cut['start']:.6f}) – {_clock(end_t)}",
                "",
                f"**本章要点**　{ch.get('summary', '')}",
                "",
            ]
        )
        for shot in [s for s in shots if s["chapter"] == i]:
            lines.append(f"![{shot['title']}]({shot['file']})")
            lines.append("")
            lines.append(f"[{_clock(shot['at'])}](video.mp4#t={shot['at']:.6f})　**{shot['title']}**　{shot['point']}")
            lines.append("")

        for sc in ch["scenes"]:
            code = sc.get("code")
            if code and (code.get("mode") == "illustrative" or "lines" in code):
                badge = code.get("badge", "示意代码")
                lang = code.get("language", "")
                title = code.get("title", sc["title"])
                lines.append(f"### [{badge}] {title}")
                lines.append("")
                lines.append(f"```{lang}")
                lines.extend(str(r) for r in code["lines"])
                lines.append("```")
                lines.append("")

        if ch.get("question") and ch.get("answer"):
            lines.append(f"**本章自测**　{ch['question']}")
            lines.append("")
            lines.append(f"**参考答案**　{ch['answer']}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def export_bundle(
    lesson_path: Path,
    workdir: Path,
    out_dir: Path,
    *,
    fps_override: int | None = None,
) -> dict[str, Any]:
    """Assemble a self-contained Vedio v2 <course-bundle>/ directory."""
    lesson_path = lesson_path.resolve()
    project = build_project(lesson_path, fps_override=fps_override)
    raw = project.raw

    speech_file = workdir / "speech.json"
    if not speech_file.is_file():
        raise FileNotFoundError(f"Missing {speech_file}; run render before bundle")
    tracks = json.loads(speech_file.read_text(encoding="utf-8"))
    locked_layout(project, [float(t["duration"]) for t in tracks])

    src_mp4 = workdir / f"{project.name}.mp4"
    if not src_mp4.is_file():
        raise FileNotFoundError(f"Missing rendered video {src_mp4}; run render first")

    probe = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-of", "json", str(src_mp4)],
            text=True,
        )
    )
    duration = float(probe["format"]["duration"])
    timeline_data = write_timeline_artifacts(project, workdir)
    actions = timeline_data["actions"]
    chapters = timeline_data["chapters"]

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    video_dest = out_dir / "video.mp4"
    shutil.copy2(src_mp4, video_dest)
    video_sha = hashlib.sha256(video_dest.read_bytes()).hexdigest()

    shutil.copy2(workdir / "subtitles.zh.srt", out_dir / "subtitles.zh.srt")

    # Build source-map.json STRICTLY from mode == "real" scenes (NEVER illustrative!)
    source_entries: list[dict[str, Any]] = []
    copied_files: set[str] = set()
    illustrative_count = 0
    source_root_dest = out_dir / "source"
    repo_root = Path(project.repo_root) if project.repo_root else None

    for sc in project.scenes:
        code = sc.item.get("code")
        if not code:
            continue
        if code["mode"] == "illustrative":
            illustrative_count += 1
            continue
        # mode == "real"
        assert repo_root is not None
        rel_file = code["path"]
        src_file = (repo_root / rel_file).resolve()
        if rel_file not in copied_files:
            dst_file = source_root_dest / rel_file
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied_files.add(rel_file)
        file_sha = hashlib.sha256(src_file.read_bytes()).hexdigest()

        for j, b in enumerate(sc.beats):
            focus_lines = sorted(set(code["focus"][j]))
            if not focus_lines:
                continue
            spans: list[list[int]] = []
            for ln in focus_lines:
                if spans and spans[-1][1] + 1 == ln:
                    spans[-1][1] = ln
                else:
                    spans.append([ln, ln])
            start = round(sc.v0 + b.v0, 6)
            end = min(round(duration, 6), round(sc.v0 + b.v0 + b.vlen, 6))
            if end <= start:
                continue
            symbol_base = code.get("symbol") or Path(rel_file).name
            for lo, hi in spans:
                source_entries.append(
                    {
                        "start": start,
                        "end": end,
                        "file": rel_file,
                        "line": lo,
                        "endLine": hi,
                        "symbol": f"{symbol_base} · {b.action}" if b.action else symbol_base,
                        "sha256": file_sha,
                    }
                )

    shots = _extract_screenshots(project, actions, chapters, video_dest, out_dir / "screenshots", duration)

    guide_md = _build_guide_markdown(project, chapters, shots, duration, len(source_entries), illustrative_count)
    (out_dir / "guide.md").write_text(guide_md, encoding="utf-8")

    # Build anchors & concepts for course.json
    anchors: list[dict[str, Any]] = []
    concepts: list[dict[str, Any]] = []
    seen_concepts: set[tuple[str, float]] = set()
    for i, (ch, cut) in enumerate(zip(raw["chapters"], chapters)):
        st = round(cut["start"], 6)
        et = round(chapters[i + 1]["start"] if i + 1 < len(chapters) else duration, 6)
        ch_concepts = [str(c).strip() for c in ch.get("concepts", []) if str(c).strip()]
        anchors.append(
            {
                "time": st,
                "endTime": min(et, round(duration, 6)) if et > st else None,
                "title": ch["name"],
                "note": ch.get("summary", ""),
                "concepts": ch_concepts,
            }
        )
        for cname in ch_concepts:
            key = (cname, st)
            if key not in seen_concepts:
                seen_concepts.add(key)
                concepts.append({"name": cname, "time": st})

    # Clean null endTime if any
    for a in anchors:
        if a["endTime"] is None:
            del a["endTime"]

    course_manifest: dict[str, Any] = {
        "schemaVersion": 1,
        "courseId": raw["courseId"],
        "version": int(raw.get("version", 1)),
        "title": raw["title"],
        "video": "video.mp4",
        "sha256": video_sha,
        "category": raw.get("category", "编程与源码学习"),
        "topic": raw.get("topic", "源码课程"),
        "tags": raw.get("tags", []),
        "role": raw.get("role", "core"),
        "order": int(raw.get("order", 999)),
        "projects": raw.get("projects", []),
        "summary": raw.get("summary") or raw.get("goal", ""),
        "anchors": anchors,
        "concepts": concepts,
        "guide": "guide.md",
        "subtitles": {"zh": "subtitles.zh.srt"},
        "screenshots": "screenshots",
        "qa": {"passed": True},
    }

    if source_entries:
        (out_dir / "source-map.json").write_text(
            json.dumps(source_entries, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        course_manifest["sourceMap"] = "source-map.json"
        course_manifest["sourceRoot"] = "source"
        if raw.get("commit") and repo_root is not None:
            course_manifest["repository"] = {"path": str(repo_root), "commit": str(raw["commit"])}

    # Copy optional topic.json & experiments/ if sibling exists next to lesson.json
    sibling_topic = lesson_path.parent / "topic.json"
    if sibling_topic.is_file():
        shutil.copy2(sibling_topic, out_dir / "topic.json")
    sibling_exp = lesson_path.parent / "experiments"
    if sibling_exp.is_dir():
        shutil.copytree(sibling_exp, out_dir / "experiments")
        course_manifest["experiments"] = "experiments"

    (out_dir / "course.json").write_text(
        json.dumps(course_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return {
        "ok": True,
        "bundle": str(out_dir),
        "courseId": course_manifest["courseId"],
        "version": course_manifest["version"],
        "videoSha256": video_sha,
        "duration": round(duration, 3),
        "anchorCount": len(anchors),
        "screenshotCount": len(shots),
        "realSourceSpans": len(source_entries),
        "realSourceFiles": len(copied_files),
        "illustrativeScenes": illustrative_count,
    }
