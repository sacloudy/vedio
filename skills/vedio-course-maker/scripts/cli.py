#!/usr/bin/env python3
"""Unified CLI for the self-contained Vedio Course Maker skill."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from analyze_video import extract_video
from engine.bundle import export_bundle
from engine.qa import run_encoded_qa, run_preflight
from engine.render import prepare_timeline, render_video, write_timeline_artifacts
from engine.studio import build_project
from validate_lesson import validate_lesson


def _default_work(lesson: Path) -> Path:
    return lesson.resolve().parent / "build"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vedio-course-maker",
        description="Self-contained fixed-style technical explainer video & Vedio v2 course bundler.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ext = sub.add_parser("extract-video", help="Extract subtitles/audio, keyframes, and contact sheet from a video")
    ext.add_argument("video", type=Path)
    ext.add_argument("--out", type=Path, required=True)
    ext.add_argument("--subtitle", type=Path, default=None)
    ext.add_argument("--asr", choices=["auto", "none", "whisper-cli", "mlx-whisper", "api"], default="auto")
    ext.add_argument("--interval", type=float, default=25.0)
    ext.add_argument("--max-frames", type=int, default=36)

    pre = sub.add_parser("preflight", help="Validate lesson.json, check text overlap/boundaries, render storyboard")
    pre.add_argument("lesson", type=Path)
    pre.add_argument("--work", type=Path, default=None)
    pre.add_argument("--fps", type=int, default=None)

    vc = sub.add_parser("voice", help="Synthesize TTS tracks (or dry-run with --no-voice) and emit timeline")
    vc.add_argument("lesson", type=Path)
    vc.add_argument("--work", type=Path, default=None)
    vc.add_argument("--no-voice", action="store_true")
    vc.add_argument("--fps", type=int, default=None)

    pil = sub.add_parser("pilot", help="Render a short slice of scenes to verify pacing and visuals")
    pil.add_argument("lesson", type=Path)
    pil.add_argument("--start", type=int, default=0)
    pil.add_argument("--count", type=int, default=2)
    pil.add_argument("--work", type=Path, default=None)
    pil.add_argument("--no-voice", action="store_true")
    pil.add_argument("--jobs", type=int, default=2)
    pil.add_argument("--fps", type=int, default=None)

    ren = sub.add_parser("render", help="Render full 1080p H.264/AAC video with chapters")
    ren.add_argument("lesson", type=Path)
    ren.add_argument("--work", type=Path, default=None)
    ren.add_argument("--no-voice", action="store_true")
    ren.add_argument("--jobs", type=int, default=2)
    ren.add_argument("--fps", type=int, default=None)

    qa = sub.add_parser("qa", help="Verify encoded MP4 streams, chapters, silence, and frame fidelity")
    qa.add_argument("lesson", type=Path)
    qa.add_argument("--work", type=Path, default=None)
    qa.add_argument("--video", type=Path, default=None)
    qa.add_argument("--no-voice", action="store_true")
    qa.add_argument("--fps", type=int, default=None)

    bnd = sub.add_parser("bundle", help="Export Vedio v2 <course-bundle>/ ready for `vedio publish`")
    bnd.add_argument("lesson", type=Path)
    bnd.add_argument("--out", type=Path, required=True)
    bnd.add_argument("--work", type=Path, default=None)
    bnd.add_argument("--fps", type=int, default=None)

    args = parser.parse_args(argv)

    if args.command == "extract-video":
        res = extract_video(
            args.video,
            args.out,
            subtitle_path=args.subtitle,
            asr_mode=args.asr,
            interval=args.interval,
            max_frames=args.max_frames,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    work = (args.work or _default_work(args.lesson)).resolve()

    if args.command == "preflight":
        v = validate_lesson(args.lesson)
        if not v["ok"]:
            print(json.dumps(v, ensure_ascii=False, indent=2))
            return 1
        pf = run_preflight(args.lesson, work, fps_override=args.fps)
        out = {**v, **pf, "ok": v["ok"] and pf["ok"]}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["ok"] else 1

    if args.command == "voice":
        project = build_project(args.lesson, fps_override=args.fps)
        tracks = prepare_timeline(project, work, voice=not args.no_voice)
        write_timeline_artifacts(project, work)
        print(
            json.dumps(
                {
                    "ok": True,
                    "beats": len(tracks),
                    "duration": round(project._total, 3),
                    "voice": not args.no_voice,
                    "work": str(work),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.command == "pilot":
        res = render_video(
            args.lesson,
            work,
            voice=not args.no_voice,
            jobs=args.jobs,
            fps_override=args.fps,
            scene_slice=(args.start, args.count),
        )
        print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))
        return 0

    if args.command == "render":
        res = render_video(
            args.lesson,
            work,
            voice=not args.no_voice,
            jobs=args.jobs,
            fps_override=args.fps,
        )
        print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))
        return 0

    if args.command == "qa":
        res = run_encoded_qa(
            args.lesson,
            work,
            video_path=args.video,
            fps_override=args.fps,
            voice=not args.no_voice,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    if args.command == "bundle":
        res = export_bundle(args.lesson, work, args.out.resolve(), fps_override=args.fps)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
