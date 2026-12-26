"""TTS synthesis (edge-tts with SHA-1 cache + pronunciation rules) and silent fallback."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import wave

SR = 24000

DEFAULT_PRON: dict[str, str] = {
    "——": "，",
    "—": "，",
    "→": "，再到，",
    "≥": "大于等于",
    "≤": "小于等于",
    "#": "",
    "“": "",
    "”": "",
    "`": "",
    "回调": "回掉",
    "一行代码": "一航代码",
    "第一行": "第一航",
    "第二行": "第二航",
    "第三行": "第三航",
    "下一行": "下一航",
    "每一行": "每一航",
    "这行代码": "这航代码",
    "一行记录": "一航记录",
    "JSON": "Jason",
    "API": "A P I",
    "CLI": "C L I",
    "SQL": "S Q L",
    "SQLite": "S Q Lite",
    "SDK": "S D K",
    "HTTP": "H T T P",
    "SSE": "S S E",
    "URI": "U R I",
    "UUID": "U U I D",
    "WAL": "W A L",
    "CRC32": "C R C 32",
    "WebSocket": "Web Socket",
    "ID": "I D",
}


def speakable(text_in: str, pron: dict[str, str]) -> str:
    out = text_in
    for src, dst in sorted(pron.items(), key=lambda kv: -len(kv[0])):
        out = out.replace(src, dst)
    return out


def _edge_tts_cmd() -> list[str]:
    override = os.environ.get("VEDIO_EDGE_TTS")
    if override:
        return [override]
    sibling = Path(sys.executable).parent / "edge-tts"
    if sibling.is_file():
        return [str(sibling)]
    found = shutil.which("edge-tts")
    if found:
        return [found]
    return [sys.executable, "-m", "edge_tts"]


def estimate_duration(text_in: str) -> float:
    """Offline fallback duration estimate (~4.5 CJK chars/sec, min 1.2s)."""
    return max(1.2, round(len(text_in) * 0.21, 3))


def synth(
    text_in: str,
    cache_dir: Path,
    voice: str,
    rate: str,
    retries: int = 4,
) -> tuple[str, float]:
    """Synthesize a single beat into a cached 24 kHz mono PCM WAV."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(f"{voice}|{rate}|{text_in}".encode("utf-8")).hexdigest()[:16]
    mp3 = cache_dir / f"{digest}.mp3"
    wav = cache_dir / f"{digest}.wav"
    if not wav.is_file():
        cmd = _edge_tts_cmd() + [
            "--voice", voice,
            f"--rate={rate}",
            "--text", text_in,
            "--write-media", str(mp3),
        ]
        last_err = ""
        for attempt in range(retries):
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and mp3.is_file() and mp3.stat().st_size > 0:
                break
            last_err = (res.stderr or res.stdout)[-300:]
            time.sleep(1.5 * (attempt + 1))
        else:
            raise RuntimeError(f"edge-tts failed for {text_in[:30]!r}: {last_err}")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(mp3), "-ac", "1", "-ar", str(SR), str(wav)],
            check=True,
        )
    with wave.open(str(wav), "rb") as fh:
        dur = fh.getnframes() / SR
    return str(wav), dur
