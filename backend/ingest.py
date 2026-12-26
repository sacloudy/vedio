"""Safe local media ingestion: SHA-256 verification, APFS CoW cloning, probing, and 4-point cover extraction."""
from __future__ import annotations

import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata

from .config import MOVIES, SF_DATALESS, atomic_write_bytes


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_filename(title: str, suffix: str) -> str:
    """Sanitize a display title into a safe flat filename without source-specific heuristics."""
    text = re.sub(r'[/\\:*?"<>|\x00-\x1f]', "·", unicodedata.normalize("NFC", title))
    text = text.strip(" .").encode("utf-8")[:215].decode("utf-8", errors="ignore").strip(" .")
    if not text or not re.fullmatch(r"\.[a-zA-Z0-9]{2,8}", suffix):
        raise ValueError("无效的视频文件名")
    return text + suffix.lower()


def snapshot(path: Path) -> tuple[int, int, int, int]:
    """Validate that path is a local regular file (no symlinks, no macOS iCloud dataless placeholders)."""
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or (getattr(st, "st_flags", 0) & SF_DATALESS):
        raise ValueError(f"拒绝处理非本地普通文件 {path}")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def probe(path: Path) -> dict:
    """Probe local video metadata and convert embedded chapters directly into Anchor dicts."""
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-show_chapters",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        timeout=45,
    )
    data = json.loads(raw)
    video = next(
        (
            s
            for s in data.get("streams", [])
            if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")
            and s.get("width")
        ),
        None,
    )
    if video is None:
        raise ValueError(f"无有效视频轨 {path}")
    duration = float(data.get("format", {}).get("duration") or video.get("duration", 0))
    if not 0 < duration < 3600 * 24 * 14:
        raise ValueError(f"时长异常 {path}")
    anchors = []
    last_time = -1.0
    for idx, ch in enumerate(data.get("chapters", []), start=1):
        start = round(float(ch.get("start_time", 0)), 3)
        if start < 0 or start >= duration or start <= last_time:
            continue
        title = (ch.get("tags", {}).get("title") or f"第 {idx} 章").strip().replace("\r", " ").replace("\n", " ")[:500]
        if not title:
            title = f"第 {idx} 章"
        anchors.append({"time": start, "title": title, "note": "", "concepts": []})
        last_time = start
    return {
        "duration": duration,
        "width": int(video["width"]),
        "height": int(video["height"]),
        "codec": str(video.get("codec_name") or ""),
        "audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
        "anchors": anchors,
    }


def frame(path: Path, t: float, width: int) -> bytes:
    return subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-threads",
            "2",
            "-ss",
            str(max(0.0, t)),
            "-protocol_whitelist",
            "file",
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-an",
            "-vf",
            f"scale={width}:-2",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "-q:v",
            "3",
            "-",
        ],
        timeout=35,
    )


def cover_and_check(path: Path, duration: float, cover: Path) -> None:
    """Decode frames at 4 timestamps (both ends + 24% + 68%) and select the highest-contrast frame."""
    from PIL import Image, ImageStat

    candidates: list[tuple[float, bytes]] = []
    for t in (
        min(1.25, duration / 5.0),
        duration * 0.24,
        duration * 0.68,
        max(duration * 0.7, duration - 1.25),
    ):
        jpg = frame(path, t, 768)
        if not jpg:
            raise ValueError(f"无法解码 {path} @ {t:.2f}s")
        with Image.open(BytesIO(jpg)) as im:
            im.load()
            stats = ImageStat.Stat(im.resize((120, 68)).convert("L"))
            candidates.append((stats.stddev[0], jpg))
    atomic_write_bytes(cover, max(candidates, key=lambda pair: pair[0])[1])


def independent_copy(source: Path, target: Path, expected_sha: str) -> None:
    """Clone (APFS cp -c -p on macOS) or copy into an isolated temp dir, verify digest, and link exclusively."""
    if source.suffix.lower() not in MOVIES and target.suffix.lower() in MOVIES:
        raise ValueError(f"不支持的视频格式 {source.suffix}")
    before = snapshot(source)
    if digest(source) != expected_sha:
        raise ValueError(f"源文件已发生变化 {source}")
    if target.exists() or target.is_symlink():
        snapshot(target)
        if target.samefile(source) or digest(target) != expected_sha:
            raise FileExistsError(f"目标路径冲突 {target}")
        return
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".import-") as folder:
        tmp = Path(folder) / "data"
        if sys.platform == "darwin":
            subprocess.run(["/bin/cp", "-c", "-p", str(source), str(tmp)], check=True)
        else:
            shutil.copy2(source, tmp)
        if before != snapshot(source) or digest(tmp) != expected_sha or tmp.samefile(source):
            raise ValueError(f"副本校验未通过 {source}")
        tmp.chmod(0o600)
        os.link(tmp, target)
