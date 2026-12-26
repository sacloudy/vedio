"""Frame renderer, PNG-cached multiprocessing encoder, audio muxer, and pilot sampler."""
from __future__ import annotations

import array
import concurrent.futures
import io
import json
import math
from multiprocessing import Pool
import os
from pathlib import Path
import subprocess
from typing import Any
import wave

from PIL import Image, ImageDraw

from . import draw as D
from . import navbar, tts
from .core import FADE, PRE, Project, Scene, locked_layout
from .studio import build_project

_FRAME_CACHE: tuple[Any, ...] | None = None


def _enc_args() -> list[str]:
    args = ["-c:v", "libx264", "-preset", os.environ.get("VEDIO_X264_PRESET", "medium"), "-crf", "20", "-pix_fmt", "yuv420p"]
    threads = os.environ.get("VEDIO_FFMPEG_THREADS", "2")
    if threads:
        args += ["-threads", str(threads), "-filter_threads", str(threads)]
    return args


def frame(project: Project, sc: Scene, v: float) -> Image.Image:
    """Render one 1920x1080 RGB frame at scene-local second v."""
    global _FRAME_CACHE
    t = sc.anim_time(v)
    beat, local_v = sc.caption(v)
    alpha = min(D.ap(local_v, 0.0, 0.28), 1.0 - D.ap(local_v, beat.vlen - 0.22, 0.22)) if beat else 0.0
    caption = (beat.cap or beat.say) if beat else ""
    key = (t, caption, round(alpha, 3))

    D.TEXT_LOG.clear()
    if _FRAME_CACHE and _FRAME_CACHE[0] is project and _FRAME_CACHE[1] is sc and _FRAME_CACHE[2] == key:
        body, labels = _FRAME_CACHE[3], _FRAME_CACHE[4]
        D.TEXT_LOG.extend(labels)
    else:
        body = Image.new("RGB", (D.W, D.H), D.BG)
        d = ImageDraw.Draw(body)
        sc.draw(d, t, sc)
        D.subtitle(d, caption, alpha)
        _FRAME_CACHE = (project, sc, key, body, tuple(D.TEXT_LOG))

    img = body.copy()
    d = ImageDraw.Draw(img)
    if project.nav:
        navbar.chapter_relay(d, sc.v0 + v, project._chapters, project._total)
    fade = min(D.ease(v / FADE), D.ease((sc.dur - v) / FADE))
    if fade < 1.0:
        img = Image.blend(Image.new("RGB", img.size, D.BG), img, fade)
    return img


def prepare_timeline(project: Project, workdir: Path, *, voice: bool = True, max_workers: int = 3) -> list[dict[str, Any]]:
    """Synthesize (or estimate) audio durations and lock the integer-frame timeline."""
    workdir.mkdir(parents=True, exist_ok=True)
    voice_dir = workdir / "voice"
    beats = [b for sc in project.scenes for b in sc.beats]
    pron = {**tts.DEFAULT_PRON, **project.pron}
    tracks: list[dict[str, Any]] = []

    if voice:
        def _speak(b):
            phrase = tts.speakable(b.say, pron)
            wav_path, dur = tts.synth(phrase, voice_dir, project.voice, project.rate)
            return b, phrase, wav_path, dur

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
            for b, phrase, wav_path, dur in pool.map(_speak, beats):
                b.wav = wav_path
                b.alen = dur
                tracks.append({"caption": b.say, "spoken": phrase, "wav": Path(wav_path).name, "duration": dur})
    else:
        for b in beats:
            b.wav = ""
            b.alen = tts.estimate_duration(b.say)
            tracks.append({"caption": b.say, "spoken": b.say, "wav": "", "duration": b.alen})

    locked_layout(project, [b.alen for b in beats])
    (workdir / "speech.json").write_text(json.dumps(tracks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return tracks


def get_state(project: Project) -> dict[str, Any]:
    return {
        "total": project._total,
        "chapters": project._chapters,
        "beats": [[(b.wav, b.alen) for b in sc.beats] for sc in project.scenes],
    }


def apply_state(project: Project, state: dict[str, Any]) -> None:
    durs = [alen for sc_beats in state["beats"] for _, alen in sc_beats]
    locked_layout(project, durs)
    for sc, sc_beats in zip(project.scenes, state["beats"]):
        for b, (wav, _) in zip(sc.beats, sc_beats):
            b.wav = wav


def build_audio(project: Project, wav_out: Path) -> None:
    """Assemble full 24 kHz mono PCM narration (or clean silence when --no-voice)."""
    samples = int((project._total + 0.5) * tts.SR)
    buf = array.array("h", bytes(2 * samples))
    for sc in project.scenes:
        for b in sc.beats:
            if not b.wav or not Path(b.wav).is_file():
                continue
            with wave.open(b.wav, "rb") as w:
                seg = array.array("h", w.readframes(w.getnframes()))
            offset = int((sc.v0 + b.v0 + PRE) * tts.SR)
            end = min(samples, offset + len(seg))
            if offset < end:
                buf[offset:end] = seg[: end - offset]
    with wave.open(str(wav_out), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(tts.SR)
        out.writeframes(buf.tobytes())


def _scene_job(args: tuple[str, int, str, dict[str, Any], int | None]) -> int:
    lesson_file, idx, out_path, state, fps_override = args
    project = build_project(Path(lesson_file), fps_override=fps_override)
    apply_state(project, state)
    sc = project.scenes[idx]
    total_frames = round(sc.dur * project.fps)

    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-f", "image2pipe", "-vcodec", "png", "-framerate", str(project.fps),
        "-i", "-",
        *_enc_args(),
        "-r", str(project.fps),
        out_path,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    last_body: Image.Image | None = None
    last_bar: bytes | None = None
    last_png: bytes | None = None

    for k in range(total_frames):
        v = k / project.fps
        img = frame(project, sc, v)
        in_fade = v < FADE or (sc.dur - v) < FADE
        if not in_fade and _FRAME_CACHE is not None:
            body_ref = _FRAME_CACHE[3]
            bar_bytes = img.crop((0, navbar.BAR_Y, img.width, img.height)).tobytes()
            if body_ref is last_body and bar_bytes == last_bar and last_png is not None:
                proc.stdin.write(last_png)
                continue
            buf = io.BytesIO()
            img.save(buf, format="PNG", compress_level=1)
            png_bytes = buf.getvalue()
            last_body, last_bar, last_png = body_ref, bar_bytes, png_bytes
            proc.stdin.write(png_bytes)
        else:
            last_body = last_bar = last_png = None
            img.save(proc.stdin, format="PNG", compress_level=1)

    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"ffmpeg scene {idx} exited with code {rc}")
    return total_frames


def write_timeline_artifacts(project: Project, workdir: Path) -> dict[str, Any]:
    """Write actions.json, chapters.json, chapters.ffmeta, and subtitles.zh.srt."""
    actions: list[dict[str, Any]] = []
    chapters: list[dict[str, Any]] = []
    subs: list[tuple[float, float, str]] = []

    for ch_no, ch in enumerate(project.raw["chapters"], 1):
        start_sec = round(project._chapters[ch_no - 1][2], 6)
        chapters.append({"title": ch["name"], "start": start_sec})

    for k, sc in enumerate(project.scenes):
        code = sc.item.get("code")
        for j, b in enumerate(sc.beats):
            start = round(sc.v0 + b.v0, 6)
            end = round(sc.v0 + b.v0 + b.vlen, 6)
            focus = code["focus"][j] if code else []
            actions.append(
                {
                    "id": f"{k + 1:02}.{j + 1}",
                    "chapter": sc.chapter,
                    "title": sc.title,
                    "kind": sc.item.get("kind", "flow"),
                    "caption": b.cap or b.say,
                    "action": b.action,
                    "detail": b.detail,
                    "start": start,
                    "end": end,
                    "voiceDuration": round(b.alen, 6),
                    "codeMode": code["mode"] if code else None,
                    "codePath": code.get("path") if code and code["mode"] == "real" else None,
                    "focus": focus,
                }
            )
            subs.append((start, min(end, round(start + b.alen + 0.12, 6)), b.cap or b.say))

    def _srt_ts(sec: float) -> str:
        whole, ms = divmod(round(sec * 1000), 1000)
        return f"{whole // 3600:02}:{(whole // 60) % 60:02}:{whole % 60:02},{ms:03}"

    srt_text = "".join(
        f"{idx}\n{_srt_ts(a)} --> {_srt_ts(e)}\n{txt}\n\n"
        for idx, (a, e, txt) in enumerate(subs, 1)
    )

    ffmeta = [";FFMETADATA1", f"title={project.raw['title']}"]
    for i, (_, _, st, du) in enumerate(project._chapters):
        ffmeta.extend(
            [
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={round(st * 1000)}",
                f"END={round((st + du) * 1000)}",
                f"title={chapters[i]['title']}",
            ]
        )

    (workdir / "actions.json").write_text(json.dumps(actions, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (workdir / "chapters.json").write_text(json.dumps(chapters, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (workdir / "subtitles.zh.srt").write_text(srt_text, encoding="utf-8")
    (workdir / "chapters.ffmeta").write_text("\n".join(ffmeta) + "\n", encoding="utf-8")
    return {"actions": actions, "chapters": chapters, "srt": workdir / "subtitles.zh.srt"}


def render_video(
    lesson_path: Path,
    workdir: Path,
    *,
    voice: bool = True,
    jobs: int = 2,
    fps_override: int | None = None,
    scene_slice: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """Render full course (or pilot scene slice) into workdir and mux with AAC audio & chapters."""
    workdir.mkdir(parents=True, exist_ok=True)
    project = build_project(lesson_path, fps_override=fps_override)
    prepare_timeline(project, workdir, voice=voice)
    state = get_state(project)
    write_timeline_artifacts(project, workdir)

    indices = list(range(len(project.scenes)))
    if scene_slice is not None:
        start_i, count = scene_slice
        indices = indices[start_i : start_i + count]
        if not indices:
            raise ValueError(f"Empty pilot slice {scene_slice} for {len(project.scenes)} scenes")

    seg_dir = workdir / ("pilot" if scene_slice else "segments")
    seg_dir.mkdir(parents=True, exist_ok=True)
    job_args = [
        (str(lesson_path.resolve()), i, str(seg_dir / f"seg_{i:03d}.mp4"), state, fps_override)
        for i in indices
    ]

    workers = max(1, min(jobs, len(job_args)))
    if workers == 1:
        for arg in job_args:
            _scene_job(arg)
    else:
        with Pool(workers) as pool:
            pool.map(_scene_job, job_args)

    concat_file = seg_dir / "concat.txt"
    concat_file.write_text("".join(f"file '{arg[2]}'\n" for arg in job_args), encoding="utf-8")

    if scene_slice is not None:
        pilot_wav = seg_dir / "pilot.wav"
        sub = build_project(lesson_path, fps_override=fps_override)
        apply_state(sub, state)
        sub.scenes = [sub.scenes[i] for i in indices]
        # Shift pilot scene v0 to start at 0 for audio assembly
        offset_v0 = sub.scenes[0].v0
        for sc in sub.scenes:
            sc.v0 -= offset_v0
        sub._total = sum(sc.dur for sc in sub.scenes)
        build_audio(sub, pilot_wav)
        out_mp4 = seg_dir / "pilot.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_file),
                "-i", str(pilot_wav),
                "-map", "0:v", "-map", "1:a",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
                "-shortest", "-movflags", "+faststart", str(out_mp4),
            ],
            check=True,
        )
        return {"video": str(out_mp4), "duration": round(sub._total, 3), "scenes": len(indices)}

    full_wav = workdir / "narration.wav"
    build_audio(project, full_wav)
    out_mp4 = workdir / f"{project.name}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-i", str(full_wav),
            "-i", str(workdir / "chapters.ffmeta"),
            "-map", "0:v", "-map", "1:a", "-map_chapters", "2", "-map_metadata", "2",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-shortest", "-movflags", "+faststart", str(out_mp4),
        ],
        check=True,
    )
    return {
        "video": str(out_mp4),
        "duration": round(project._total, 3),
        "fps": project.fps,
        "scenes": len(project.scenes),
        "chapters": len(project._chapters),
    }


def make_contact_sheet(images: list[Image.Image], dest: Path, tile_w: int = 560, cols: int = 3) -> Path:
    tile_h = tile_w * 9 // 16
    rows = max(1, math.ceil(len(images) / cols))
    sheet = Image.new("RGB", (cols * tile_w, rows * tile_h), (14, 16, 22))
    for i, img in enumerate(images):
        resized = img.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        sheet.paste(resized, ((i % cols) * tile_w, (i // cols) * tile_h))
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, quality=92)
    return dest
