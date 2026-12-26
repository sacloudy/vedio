"""Pure-Pillow preflight layout QA and post-encode ffprobe/frame verification (zero numpy)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
from typing import Any

from PIL import Image, ImageChops, ImageStat

from . import draw as D
from .core import Project
from .render import frame, make_contact_sheet, prepare_timeline
from .studio import build_project


def _boxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], margin: float = 2.0) -> bool:
    return not (a[2] <= b[0] + margin or b[2] <= a[0] + margin or a[3] <= b[1] + margin or b[3] <= a[1] + margin)


def _inside(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] >= b[0] and a[1] >= b[1] and a[2] <= b[2] and a[3] <= b[3]


def check_overlap(project: Project) -> list[str]:
    issues: list[str] = []
    for i, sc in enumerate(project.scenes):
        for j, b in enumerate(sc.beats):
            samples = {max(0.0, b.v0 + min(b.anim, b.vlen) - 0.05)}
            if sc.hold_current_beat:
                samples.add(max(0.0, b.v0 + b.vlen - 0.05))
            for v in sorted(samples):
                D.TEXT_LOG.clear()
                frame(project, sc, v)
                logged = list(D.TEXT_LOG)
                for k, (bb, s, zone) in enumerate(logged):
                    if bb[0] < 0 or bb[1] < 0 or bb[2] > D.W or bb[3] > D.H:
                        issues.append(f"scene {i} beat {j}: out-of-bounds {s[:24]!r} {bb}")
                    if zone == "body" and bb[3] > D.CAP_TOP:
                        issues.append(f"scene {i} beat {j}: body collides with caption area {s[:24]!r}")
                    for bb2, s2, _ in logged[k + 1 :]:
                        if _boxes_overlap(bb, bb2) and not (_inside(bb, bb2) or _inside(bb2, bb)):
                            issues.append(f"scene {i} beat {j}: overlap {s[:18]!r} x {s2[:18]!r}")
    return issues


def check_beat_boundaries(project: Project) -> list[str]:
    issues: list[str] = []
    for i, sc in enumerate(project.scenes):
        if not sc.hold_current_beat:
            continue
        for j, b in enumerate(sc.beats):
            pts = {max(0.0, b.v0 + min(b.anim, b.vlen) - 0.01), max(0.0, b.v0 + b.vlen - 1e-6)}
            if b.vlen > b.anim + 0.1:
                pts.add(b.v0 + b.anim + 0.05)
            for v in pts:
                t = sc.anim_time(v)
                actual = max(k for k in range(len(sc.beats)) if t >= sc.at(k))
                if actual != j:
                    issues.append(f"scene {i} beat {j}: drifted to beat {actual} while holding")
            if j + 1 < len(sc.beats):
                v_next = sc.beats[j + 1].v0 + 1e-6
                if sc.anim_time(v_next) < sc.at(j + 1):
                    issues.append(f"scene {i} beat {j + 1}: did not advance at beat boundary")
    return issues


def run_preflight(lesson_path: Path, workdir: Path, *, fps_override: int | None = None) -> dict[str, Any]:
    """Render storyboard contact sheets and run layout overlap + beat boundary checks without TTS."""
    project = build_project(lesson_path, fps_override=fps_override)
    prepare_timeline(project, workdir, voice=False)

    stills: list[Image.Image] = []
    for sc in project.scenes:
        peak_v = sc.beats[-1].v0 + min(sc.beats[-1].vlen - 0.12, max(0.3, sc.beats[-1].anim * 0.9))
        stills.append(frame(project, sc, max(0.0, peak_v)))

    boards: list[str] = []
    for page_idx in range(0, len(stills), 9):
        dest = workdir / f"board-{page_idx // 9}.jpg"
        make_contact_sheet(stills[page_idx : page_idx + 9], dest, tile_w=560, cols=3)
        boards.append(str(dest))

    overlap_issues = check_overlap(project)
    boundary_issues = check_beat_boundaries(project)
    issues = overlap_issues + boundary_issues
    report = {
        "ok": len(issues) == 0,
        "scenes": len(project.scenes),
        "beats": sum(len(sc.beats) for sc in project.scenes),
        "estimatedDuration": round(project._total, 2),
        "boards": boards,
        "issues": issues,
    }
    (workdir / "preflight.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def run_encoded_qa(
    lesson_path: Path,
    workdir: Path,
    video_path: Path | None = None,
    *,
    fps_override: int | None = None,
    voice: bool = True,
) -> dict[str, Any]:
    """Verify encoded MP4 streams, chapters, silence, and pure-Pillow frame fidelity."""
    project = build_project(lesson_path, fps_override=fps_override)
    speech_file = workdir / "speech.json"
    if speech_file.is_file():
        tracks = json.loads(speech_file.read_text(encoding="utf-8"))
        durs = [float(t["duration"]) for t in tracks]
        from .core import locked_layout
        locked_layout(project, durs)
    else:
        prepare_timeline(project, workdir, voice=voice)

    mp4 = video_path or (workdir / f"{project.name}.mp4")
    if not mp4.is_file():
        raise FileNotFoundError(f"Encoded video not found: {mp4}")

    probe = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_chapters", "-show_streams", "-show_format", "-of", "json", str(mp4)],
            text=True,
        )
    )
    v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")

    issues: list[str] = []
    if (v_stream["codec_name"], int(v_stream["width"]), int(v_stream["height"])) != ("h264", D.W, D.H):
        issues.append(f"unexpected video stream: {v_stream['codec_name']} {v_stream['width']}x{v_stream['height']}")
    if a_stream["codec_name"] != "aac":
        issues.append(f"unexpected audio codec: {a_stream['codec_name']}")
    v_dur = float(v_stream.get("duration") or probe["format"]["duration"])
    a_dur = float(a_stream.get("duration") or v_dur)
    if abs(v_dur - a_dur) > 0.35:
        issues.append(f"A/V duration drift {abs(v_dur - a_dur):.3f}s")

    ch_probe = probe.get("chapters", [])
    if len(ch_probe) != len(project._chapters):
        issues.append(f"chapter count mismatch: encoded={len(ch_probe)} expected={len(project._chapters)}")
    else:
        for (_, _, expected_st, _), row, ch_raw in zip(project._chapters, ch_probe, project.raw["chapters"]):
            if row.get("tags", {}).get("title") != ch_raw["name"]:
                issues.append(f"chapter title mismatch: {row.get('tags', {}).get('title')!r} != {ch_raw['name']!r}")
            if abs(float(row["start_time"]) - expected_st) > 0.05:
                issues.append(f"chapter start drift: {row['start_time']} vs {expected_st:.3f}")

    # Pure-Pillow spot check: sample one stable frame per scene and compare MAE vs reference render
    frame_checks: list[dict[str, Any]] = []
    for idx, sc in enumerate(project.scenes):
        b = sc.beats[-1]
        sample_v = min(sc.dur - 0.15, b.v0 + min(b.vlen * 0.6, max(0.35, b.anim * 0.8)))
        sample_v = max(0.2, sample_v)
        n_frame = max(0, min(round((sc.v0 + sample_v) * project.fps), round(project._total * project.fps) - 1))
        raw_bytes = subprocess.check_output(
            [
                "ffmpeg", "-v", "error", "-i", str(mp4), "-an",
                "-vf", f"select=eq(n\\,{n_frame}),scale=640:360:flags=area,format=rgb24",
                "-frames:v", "1", "-f", "rawvideo", "-",
            ]
        )
        if len(raw_bytes) != 640 * 360 * 3:
            issues.append(f"failed to decode frame {n_frame} for scene {idx}")
            continue
        got = Image.frombytes("RGB", (640, 360), raw_bytes)
        ref = frame(project, sc, n_frame / project.fps - sc.v0).resize((640, 360), Image.Resampling.BOX)
        diff = ImageChops.difference(got, ref)
        mae = sum(ImageStat.Stat(diff).mean) / 3.0
        frame_checks.append({"scene": idx, "frame": n_frame, "mae": round(mae, 3)})
        if mae >= 6.0:
            issues.append(f"scene {idx} frame {n_frame} MAE too high: {mae:.2f}")

    sil = subprocess.run(
        ["ffmpeg", "-v", "info", "-i", str(mp4), "-af", "silencedetect=n=-40dB:d=2.5", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    silence_hits = [ln.split("]")[-1].strip() for ln in sil.stderr.splitlines() if "silence_end" in ln]

    report = {
        "ok": len(issues) == 0,
        "movie": mp4.name,
        "sha256": hashlib.sha256(mp4.read_bytes()).hexdigest(),
        "duration": round(v_dur, 6),
        "width": int(v_stream["width"]),
        "height": int(v_stream["height"]),
        "fps": project.fps,
        "chapters": len(ch_probe),
        "maxMae": max((c["mae"] for c in frame_checks), default=0.0),
        "frameChecks": frame_checks,
        "silenceWarnings": silence_hits if voice else [],
        "issues": issues,
    }
    (workdir / "encoded-qa.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report
