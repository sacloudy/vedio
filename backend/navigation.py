"""One-shot inbox request queue for 'vedio open <id>' -> desktop window navigation."""
from __future__ import annotations

from pathlib import Path
import re
import time
from uuid import uuid4

from .config import ID_RE

_REQ_RE = re.compile(r"^open-(\d{19})-[0-9a-f]{32}-([0-9a-f]{16})\.request$")
_TTL_NS = 120_000_000_000


def inbox(root: Path) -> Path:
    path = root / "inbox"
    if path.is_symlink():
        raise ValueError("不接受软链接目录")
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def enqueue(root: Path, vid: str) -> Path:
    if not ID_RE.fullmatch(vid):
        raise ValueError("无效的视频编号")
    path = inbox(root) / f"open-{time.time_ns()}-{uuid4().hex}-{vid}.request"
    path.touch(mode=0o600, exist_ok=False)
    return path


def take_latest(library) -> str | None:
    """Consume all valid inbox requests and return the newest indexed video ID within 120s TTL."""
    latest: str | None = None
    now = time.time_ns()
    for path in sorted(inbox(library.root).glob("open-*.request")):
        match = _REQ_RE.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file() or path.stat().st_size != 0:
            continue
        path.unlink(missing_ok=True)
        if 0 <= now - int(match[1]) < _TTL_NS:
            latest = match[2]
    if latest and library.asset(latest, "stream"):
        return latest
    return None
