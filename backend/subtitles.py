"""Generic SRT/WebVTT subtitle parsing and embedded track extraction."""
from __future__ import annotations

import html
import json
import math
from pathlib import Path
import re
import subprocess

from .config import MAX_CAPTION_BYTES, inside

_TIME = r"(?:(?:\d+):)?\d{1,2}:\d{2}(?:[.,]\d+)?"
_TIMING = re.compile(rf"^\s*({_TIME})\s*-->\s*({_TIME})(?:\s+.*)?$")
_LANG_PREFERENCE = (".zh", ".zh-CN", ".中文", "", ".en", ".English")
_TEXT_SUB_CODECS = {"mov_text", "subrip", "webvtt", "ass", "ssa"}


def _to_seconds(value: str) -> float:
    total = 0.0
    for field in value.replace(",", ".").split(":"):
        total = total * 60.0 + float(field)
    return total


def parse_subtitles(text: str) -> list[dict]:
    """Parse UTF-8 SRT or WebVTT cues while preserving code angle brackets like Promise<T>."""
    cues: list[dict] = []
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n[ \t]*\n+", text.strip()):
        lines = block.strip().splitlines()
        if not lines or lines[0].startswith(("WEBVTT", "NOTE ", "STYLE", "REGION")):
            continue
        for i, line in enumerate(lines[:2]):
            match = _TIMING.match(line)
            if not match:
                continue
            start, end = map(_to_seconds, match.groups())
            body = "\n".join(lines[i + 1 :]).strip()
            body = html.unescape(
                re.sub(r"</?(?:i|b|u|ruby|rt|c|v|lang|font)(?:[ .][^>]*)?>|<\d[\d:.]+>", "", body)
            ).strip()
            if body and math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
                cues.append({"start": round(start, 3), "end": round(end, 3), "text": body})
            break
    return sorted(cues, key=lambda c: c["start"])


def align_cues(rows: list[dict], duration: float) -> list[dict]:
    """Clamp cue end times to video duration and discard out-of-range cues."""
    if duration <= 0:
        return []
    result = []
    for row in rows:
        end = min(float(row["end"]), duration)
        start = float(row["start"])
        if 0 <= start < end:
            result.append({**row, "start": round(start, 3), "end": round(end, 3)})
    return sorted(result, key=lambda r: r["start"])


def find_sidecar_caption(directory: Path, stem: str, *, root: Path | None = None, names: set[str] | None = None) -> Path | None:
    """Locate a matching sidecar SRT/VTT caption next to a video file."""
    for lang in _LANG_PREFERENCE:
        for ext in (".srt", ".vtt"):
            filename = stem + lang + ext
            if names is not None and filename not in names:
                continue
            if root is not None:
                candidate = inside(root, "videos/" + filename, {"videos"})
            else:
                path = directory / filename
                candidate = path if path.is_file() and not path.is_symlink() else None
            if candidate and candidate.stat().st_size <= MAX_CAPTION_BYTES:
                return candidate
    return None


def extract_embedded_subtitles(video_path: Path, root: Path, vid: str) -> tuple[list[dict], list[dict]]:
    """Extract embedded text subtitle tracks via ffprobe + ffmpeg without network access."""
    probe_out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-select_streams",
            "s",
            "-show_entries",
            "stream=codec_name:stream_tags=language",
            "-of",
            "json",
            str(video_path),
        ],
        timeout=30,
    )
    streams = json.loads(probe_out).get("streams", [])
    primary: list[dict] = []
    resources: list[dict] = []
    for idx, stream in enumerate(streams):
        if stream.get("codec_name") not in _TEXT_SUB_CODECS:
            continue
        text = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-protocol_whitelist",
                "file",
                "-i",
                str(video_path),
                "-map",
                f"0:s:{idx}",
                "-f",
                "srt",
                "-",
            ],
            timeout=60,
        ).decode("utf-8", errors="replace")
        cues = parse_subtitles(text)
        if not cues:
            continue
        if not primary:
            primary = cues
        dest = root / "subtitles" / vid / f"embedded-{idx + 1}.srt"
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        resources.append({"name": dest.name, "file": dest.relative_to(root).as_posix()})
    return primary, resources
