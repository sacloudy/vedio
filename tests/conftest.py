"""Shared test helpers for Vedio v2 backend tests (never touches ~/Movies/视频库)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess

from backend import ingest


def make_mp4(path: Path, *, color: str = "blue", duration: float = 2.0) -> Path:
    """Generate a tiny real H.264 MP4 via ffmpeg."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=160x90:d={duration}",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=44100:cl=mono:d={duration}",
            "-shortest",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    return path


def make_course_bundle(
    folder: Path,
    *,
    course_id: str = "mini-wal-zh",
    version: int = 1,
    title: str = "Mini WAL 存储引擎",
    video_bytes: bytes | None = None,
    real_video_color: str | None = None,
    code_text: str = "def append_wal(entry):\n    return write_record(entry)\n\ndef replay_wal():\n    return True\n",
    repo_root: Path | None = None,
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    video_path = folder / "video.mp4"
    if real_video_color:
        make_mp4(video_path, color=real_video_color, duration=2.0)
    else:
        video_path.write_bytes(video_bytes or f"course-{course_id}-v{version}".encode())

    src_dir = folder / "source"
    src_dir.mkdir(exist_ok=True)
    code_file = src_dir / "engine.py"
    code_file.write_text(code_text, encoding="utf-8")
    code_sha = hashlib.sha256(code_file.read_bytes()).hexdigest()

    if repo_root is not None:
        repo_root.mkdir(parents=True, exist_ok=True)
        (repo_root / "engine.py").write_text(code_text, encoding="utf-8")

    (folder / "zh.srt").write_text(
        "1\n00:00:00,200 --> 00:00:01,200\n顺序追加预写日志实现安全重放\n",
        encoding="utf-8",
    )
    (folder / "en.srt").write_text(
        "1\n00:00:00,200 --> 00:00:01,200\nAppend write-ahead log for durable recovery\n",
        encoding="utf-8",
    )
    (folder / "guide.md").write_text(
        "# Mini WAL 讲义\n\n"
        "[回看写入](video.mp4#t=0.5)\n\n"
        "核心机制：预写日志保证崩溃恢复后状态一致。\n\n"
        "![架构图](screenshots/diagram.png)\n",
        encoding="utf-8",
    )
    (folder / "screenshots").mkdir(exist_ok=True)
    (folder / "screenshots" / "diagram.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")

    (folder / "source-map.json").write_text(
        json.dumps(
            [
                {
                    "start": 0.4,
                    "end": 1.6,
                    "file": "engine.py",
                    "line": 2,
                    "endLine": 4,
                    "symbol": "append_wal",
                    "sha256": code_sha,
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    manifest = {
        "schemaVersion": 1,
        "courseId": course_id,
        "version": version,
        "title": title,
        "video": "video.mp4",
        "sha256": ingest.digest(video_path),
        "kind": "course",
        "category": "编程与源码学习",
        "topic": "存储引擎",
        "tags": ["WAL", "Storage"],
        "role": "core",
        "order": 1,
        "projects": ["MiniWAL"],
        "summary": "解析预写日志与崩溃恢复的核心路径。",
        "anchors": [
            {"time": 0.0, "title": "写入路径", "note": "顺序追加日志", "concepts": ["WAL"]},
            {"time": 1.0, "title": "恢复路径", "note": "重放检查点", "concepts": ["故障恢复"]},
        ],
        "concepts": [{"name": "安全重放", "time": 1.2}],
        "guide": "guide.md",
        "subtitles": {"zh": "zh.srt", "en": "en.srt"},
        "sourceMap": "source-map.json",
        "sourceRoot": "source",
        "screenshots": "screenshots",
        "qa": {"passed": True},
    }
    if repo_root is not None:
        manifest["repository"] = {"path": str(repo_root), "commit": "a1b2c3d4"}
    (folder / "course.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return folder


def mock_media_tools(monkeypatch, *, duration: float = 10.0) -> None:
    """Mock ffprobe/cover_and_check/embedded subtitles for fast unit tests."""
    monkeypatch.setattr(
        ingest,
        "probe",
        lambda path: {
            "duration": duration,
            "width": 1280,
            "height": 720,
            "codec": "h264",
            "audio": True,
            "anchors": [{"time": 0.0, "title": "开场", "note": "", "concepts": []}],
        },
    )

    def fake_cover(path: Path, dur: float, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")

    monkeypatch.setattr(ingest, "cover_and_check", fake_cover)
    monkeypatch.setattr(ingest, "frame", lambda path, t, w: b"\xff\xd8\xff\xe0fakejpeg")
    import backend.publish as pub_mod

    monkeypatch.setattr(pub_mod, "extract_embedded_subtitles", lambda *a, **kw: ([], []))
