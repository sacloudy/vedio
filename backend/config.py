"""Configuration, path safety, and atomic persistence primitives."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any
import unicodedata

APP_NAME = "Vedio"
APP_VERSION = "2.0.0"

OTHER_CATEGORY = "其它视频"
CODE_CATEGORY = "编程与源码学习"
DEFAULT_TOPIC = "待分类"

MOVIES = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".mpg", ".mpeg", ".ogv"}
PICTURES = {".jpeg", ".jpg", ".png", ".webp", ".avif", ".gif"}
RESOURCES = {"guides", "subtitles", "screenshots", "source-maps"}
TEXT_RESOURCES = {".md", ".markdown", ".txt", ".srt", ".vtt", ".json", ".py", ".ts", ".tsx", ".js", ".rs", ".go"}
SOURCE_TYPES = set(
    (
        ".py .ts .tsx .js .jsx .mjs .cjs .go .rs .java .kt .kts .swift .c .h "
        ".hpp .cc .cpp .cs .scala .sql .rb .php .sh .vue .svelte .lua .proto "
        ".ex .erl .dart .md .mdx .css .html .toml .yaml .yml .json"
    ).split()
)

ID_RE = re.compile(r"^[a-f0-9]{16}$")
SHA_RE = re.compile(r"^[a-f0-9]{64}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
COURSE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
SINGLE_LINE_RE = re.compile(r"^[^\x00\r\n]+$")
TIMESTAMP_RE = re.compile(r"\[((?:\d{1,3}:)?[0-5]?\d:[0-5]\d)\]")
MD_TIME_RE = re.compile(r"#t=(\d+(?:\.\d+)?)")

MAX_TEXT_BYTES = 12 * 1024 * 1024
MAX_TOPICS_BYTES = 8 * 1024 * 1024
MAX_SOURCE_BYTES = 20 * 1024 * 1024
MAX_CAPTION_BYTES = 10 * 1024 * 1024
MAX_BUNDLE_FILES = 1000
MAX_BUNDLE_FILE_BYTES = 16 * 1024 * 1024
MAX_BUNDLE_TOTAL_BYTES = 200 * 1024 * 1024
SF_DATALESS = 0x40000000


def now_stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def default_root() -> Path:
    return Path(os.environ.get("VEDIO_HOME", Path.home() / "Movies/视频库")).expanduser()


def source_roots() -> list[Path]:
    """Optional user-configured external repository roots via VEDIO_SOURCE_ROOTS.

    No personal directories are hardcoded. Self-contained snapshots inside
    `<VEDIO_HOME>/source-maps/<id>/snapshot/` are always verified independently.
    """
    raw = os.environ.get("VEDIO_SOURCE_ROOTS", "").strip()
    if not raw:
        return []
    roots: list[Path] = []
    for entry in raw.split(os.pathsep):
        entry = entry.strip()
        if not entry:
            continue
        candidate = Path(entry).expanduser()
        try:
            if candidate.is_dir() and not candidate.is_symlink():
                roots.append(candidate.resolve(strict=True))
        except OSError:
            continue
    return roots


def file_stamp(path: Path) -> str:
    st = path.stat()
    return f"{st.st_dev}:{st.st_ino}:{st.st_size}:{st.st_mtime_ns}:{st.st_ctime_ns}"


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def compact_json(record: Any) -> str:
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def pretty_json(record: Any) -> str:
    return json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write atomically via temp file + fsync + os.replace."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix="." + path.name + ".", delete=False) as handle:
        tmp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def atomic_write_json(path: Path, data: Any, *, indent: bool = True) -> None:
    payload = pretty_json(data) if indent else compact_json(data)
    atomic_write_bytes(path, payload.encode("utf-8"))


def is_plain_path(path: Path) -> bool:
    """Reject symlinks in the file or any ancestor (normalizing macOS /tmp and /var aliases)."""
    try:
        absolute = Path(os.path.abspath(path))
        if absolute.anchor == "/" and absolute.parts[1:2] in (("tmp",), ("var",)):
            alias = Path("/") / absolute.parts[1]
            if alias.is_symlink() and alias.resolve() == Path("/private") / alias.name:
                absolute = Path("/private") / absolute.relative_to("/")
        return absolute == path.resolve()
    except (OSError, ValueError, RuntimeError):
        return False


def is_safe_relative(rel: str) -> bool:
    return (
        isinstance(rel, str)
        and 0 < len(rel) < 600
        and "\x00" not in rel
        and "\\" not in rel
        and not Path(rel).is_absolute()
        and all(part not in ("", ".", "..") and not part.startswith(".") for part in Path(rel).parts)
    )


def inside(root: Path, relative: str, buckets: set[str]) -> Path | None:
    """Resolve a library-internal regular file strictly inside allowed buckets without symlinks."""
    if not relative or "\x00" in relative or "\\" in relative:
        return None
    parts = Path(relative).parts
    if len(parts) < 2 or parts[0] not in buckets or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return None
    resolved_root = root.resolve()
    path = resolved_root
    try:
        for part in parts:
            path = path / part
            if path.is_symlink():
                return None
        if (
            path.is_file()
            and path.resolve(strict=True).is_relative_to(resolved_root)
            and not (getattr(path.stat(), "st_flags", 0) & SF_DATALESS)
        ):
            return path
    except (OSError, RuntimeError):
        pass
    return None


def slugify(text: str, *, fallback_seed: str = "") -> str:
    """Generate a stable lowercase slug matching ^[a-z0-9][a-z0-9_-]{0,79}$."""
    ascii_part = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", ascii_part).strip("-_")
    if cleaned and cleaned[0].isalnum():
        return cleaned[:72]
    digest = hashlib.sha256((fallback_seed or text).encode("utf-8")).hexdigest()[:12]
    return f"topic-{digest}"


def parse_clock(text: str) -> float | None:
    """Parse MM:SS or H:MM:SS into seconds."""
    parts = text.split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        total = 0.0
        for part in parts:
            total = total * 60.0 + float(part)
        return total
    except ValueError:
        return None
