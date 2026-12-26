"""Extract subtitles/audio, deduplicated keyframes, and contact sheet from any technical video."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageStat

from engine.draw import F


def _parse_ts(raw: str) -> float:
    clean = raw.strip().replace(",", ".")
    parts = clean.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(clean)


def parse_srt_or_vtt(text: str) -> list[dict[str, Any]]:
    """Parse standard SRT or WebVTT text into [{start, end, text}]."""
    cues: list[dict[str, Any]] = []
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines or lines[0].upper().startswith(("WEBVTT", "NOTE", "STYLE")):
            continue
        ts_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if ts_idx is None:
            continue
        left, _, right = lines[ts_idx].partition("-->")
        right = right.strip().split(" ", 1)[0]
        body = " ".join(re.sub(r"<[^>]+>", "", ln) for ln in lines[ts_idx + 1 :]).strip()
        if not body:
            continue
        try:
            start, end = _parse_ts(left), _parse_ts(right)
        except ValueError:
            continue
        if end > start:
            cues.append({"start": round(start, 3), "end": round(end, 3), "text": body})
    return cues


def _find_sidecar_subtitle(video_path: Path) -> Path | None:
    stem = video_path.stem
    parent = video_path.parent
    for suffix in (".zh.srt", ".zh-CN.srt", ".srt", ".zh.vtt", ".vtt", ".en.srt", ".en.vtt"):
        cand = parent / f"{stem}{suffix}"
        if cand.is_file():
            return cand
    return None


def _try_local_asr(audio_wav: Path, out_dir: Path, asr_mode: str) -> tuple[str, Path | None, str]:
    """Run local offline ASR if requested/available; never silently upload audio in auto mode."""
    if asr_mode == "none":
        return "skipped", None, "ASR skipped (--asr none); use audio.wav directly if needed."

    if asr_mode in ("auto", "whisper-cli"):
        whisper_bin = shutil.which("whisper-cli") or shutil.which("whisper-cpp")
        model = os.environ.get("VEDIO_WHISPER_MODEL", "")
        if whisper_bin and model and Path(model).is_file():
            prefix = out_dir / "asr"
            res = subprocess.run(
                [whisper_bin, "-m", model, "-f", str(audio_wav), "-osrt", "-of", str(prefix)],
                capture_output=True,
                text=True,
            )
            srt = Path(f"{prefix}.srt")
            if res.returncode == 0 and srt.is_file():
                return "whisper-cli", srt, f"Transcribed locally via {whisper_bin}"

    if asr_mode in ("auto", "mlx-whisper"):
        mlx_bin = shutil.which("mlx_whisper")
        if mlx_bin:
            res = subprocess.run(
                [mlx_bin, str(audio_wav), "--output-dir", str(out_dir), "--output-format", "srt"],
                capture_output=True,
                text=True,
            )
            srt = out_dir / f"{audio_wav.stem}.srt"
            if res.returncode == 0 and srt.is_file():
                return "mlx-whisper", srt, f"Transcribed locally via {mlx_bin}"

    if asr_mode == "api":
        return (
            "api_not_configured",
            None,
            "Cloud ASR requires explicit user setup; audio.wav is ready for your configured transcription tool.",
        )

    return (
        "audio_extracted",
        None,
        "No subtitle stream or local offline whisper model found; 16kHz audio.wav extracted for agent/ASR transcription.",
    )


def _format_clock(sec: float) -> str:
    whole = int(sec)
    m, s = divmod(whole, 60)
    h, m = divmod(m, 60)
    return f"{h:02}:{m:02}:{s:02}" if h else f"{m:02}:{s:02}"


def _sample_keyframes(
    video_path: Path,
    duration: float,
    frames_dir: Path,
    *,
    interval: float = 25.0,
    max_frames: int = 36,
) -> list[dict[str, Any]]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    if duration <= 0:
        return []

    # Build deterministic sample timestamps covering start, regular intervals, and near-end
    step = max(2.0, min(interval, duration / max(3, min(max_frames, 8))))
    raw_times: list[float] = []
    t = min(0.8, duration * 0.1)
    while t < duration - 0.15 and len(raw_times) < max_frames * 2:
        raw_times.append(round(t, 2))
        t += step
    if not raw_times:
        raw_times = [round(duration * 0.5, 2)]

    selected: list[dict[str, Any]] = []
    prev_thumb: Image.Image | None = None

    for ts in raw_times:
        if len(selected) >= max_frames:
            break
        out_jpg = frames_dir / f"frame_{int(round(ts)):05d}s.jpg"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-ss", f"{ts:.3f}", "-i", str(video_path),
                "-frames:v", "1", "-q:v", "3", str(out_jpg),
            ],
            check=True,
        )
        if not out_jpg.is_file():
            continue
        im = Image.open(out_jpg).convert("RGB")
        thumb = im.resize((160, 90), Image.Resampling.BILINEAR)
        # Skip near-duplicate frames (keep first frame always)
        if prev_thumb is not None:
            diff = ImageChops.difference(prev_thumb, thumb)
            mad = sum(ImageStat.Stat(diff).mean) / 3.0
            if mad < 2.2:
                out_jpg.unlink(missing_ok=True)
                continue
        prev_thumb = thumb
        selected.append(
            {
                "time": ts,
                "clock": _format_clock(ts),
                "file": f"frames/{out_jpg.name}",
                "width": im.width,
                "height": im.height,
            }
        )
    return selected


def _build_contact_sheet(out_dir: Path, frames: list[dict[str, Any]], cols: int = 4) -> str | None:
    if not frames:
        return None
    tile_w, tile_h = 440, 248
    rows = max(1, math.ceil(len(frames) / cols))
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (12, 12, 15))
    draw = ImageDraw.Draw(sheet)
    font = F(18, bold=True, mono=True)

    for idx, info in enumerate(frames):
        im = Image.open(out_dir / info["file"]).convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        x = (idx % cols) * tile_w
        y = (idx // cols) * tile_h
        sheet.paste(im, (x, y))
        tag = info["clock"]
        tw = int(font.getlength(tag)) + 16
        draw.rounded_rectangle((x + 8, y + 8, x + 8 + tw, y + 34), 6, fill=(12, 12, 15))
        draw.text((x + 16, y + 11), tag, font=font, fill=(230, 201, 120))

    dest = out_dir / "contact-sheet.jpg"
    sheet.save(dest, quality=90)
    return "contact-sheet.jpg"


def extract_video(
    video_path: Path,
    out_dir: Path,
    *,
    subtitle_path: Path | None = None,
    asr_mode: str = "auto",
    interval: float = 25.0,
    max_frames: int = 36,
) -> dict[str, Any]:
    """Analyze a local technical video and materialize transcript/audio, keyframes, and manifest."""
    video_path = video_path.resolve()
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    probe = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-show_chapters", "-of", "json", str(video_path)],
            text=True,
        )
    )
    v_stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None)
    s_streams = [s for s in probe.get("streams", []) if s.get("codec_type") == "subtitle"]
    duration = float(probe.get("format", {}).get("duration") or v_stream.get("duration") or 0.0)

    chapters = [
        {
            "title": (c.get("tags") or {}).get("title", f"Chapter {i + 1}"),
            "start": round(float(c.get("start_time", 0.0)), 3),
            "end": round(float(c.get("end_time", 0.0)), 3),
        }
        for i, c in enumerate(probe.get("chapters", []))
    ]

    # Step 1: Resolve subtitles (explicit > sidecar > embedded > audio extraction + optional local ASR)
    transcript_source = "none"
    transcript_note = ""
    cues: list[dict[str, Any]] = []
    sub_out = out_dir / "subtitles.srt"
    audio_out: Path | None = None

    chosen_sub = subtitle_path.resolve() if subtitle_path else _find_sidecar_subtitle(video_path)
    if chosen_sub and chosen_sub.is_file():
        raw_sub = chosen_sub.read_text(encoding="utf-8", errors="replace")
        cues = parse_srt_or_vtt(raw_sub)
        sub_out.write_text(raw_sub, encoding="utf-8")
        transcript_source = "sidecar"
        transcript_note = f"Loaded {len(cues)} cues from {chosen_sub.name}"
    elif s_streams:
        res = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-map", "0:s:0", str(sub_out)],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and sub_out.is_file():
            cues = parse_srt_or_vtt(sub_out.read_text(encoding="utf-8", errors="replace"))
            transcript_source = "embedded"
            transcript_note = f"Extracted {len(cues)} cues from embedded subtitle stream"

    if not cues and a_stream is not None:
        audio_out = out_dir / "audio.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(audio_out)],
            check=True,
        )
        asr_status, asr_srt, asr_msg = _try_local_asr(audio_out, out_dir, asr_mode)
        transcript_source = asr_status
        transcript_note = asr_msg
        if asr_srt and asr_srt.is_file():
            raw_asr = asr_srt.read_text(encoding="utf-8", errors="replace")
            cues = parse_srt_or_vtt(raw_asr)
            sub_out.write_text(raw_asr, encoding="utf-8")

    (out_dir / "transcript.json").write_text(json.dumps(cues, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Step 2: Sample keyframes + build labeled contact sheet
    frames = _sample_keyframes(video_path, duration, out_dir / "frames", interval=interval, max_frames=max_frames)
    contact_sheet = _build_contact_sheet(out_dir, frames)

    manifest = {
        "ok": True,
        "sourceVideo": str(video_path),
        "duration": round(duration, 3),
        "width": int(v_stream.get("width", 0) or 0),
        "height": int(v_stream.get("height", 0) or 0),
        "videoCodec": v_stream.get("codec_name", ""),
        "hasAudio": a_stream is not None,
        "chapters": chapters,
        "transcript": {
            "source": transcript_source,
            "cueCount": len(cues),
            "file": "transcript.json",
            "subtitleFile": "subtitles.srt" if sub_out.is_file() else "",
            "audioFile": "audio.wav" if (audio_out and audio_out.is_file()) else "",
            "note": transcript_note,
        },
        "keyframes": frames,
        "contactSheet": contact_sheet or "",
    }
    (out_dir / "analysis-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest
