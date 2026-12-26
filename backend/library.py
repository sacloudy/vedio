"""Two-layer library engine: portable Layer 1 disk records + Layer 2 SQLite state & unified FTS5 index."""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import threading

from . import ingest
from .config import (
    DEFAULT_TOPIC,
    ID_RE,
    MAX_SOURCE_BYTES,
    MAX_TOPICS_BYTES,
    MD_TIME_RE,
    MOVIES,
    OTHER_CATEGORY,
    PICTURES,
    RESOURCES,
    SHA_RE,
    SOURCE_TYPES,
    TIMESTAMP_RE,
    atomic_write_bytes,
    atomic_write_json,
    compact_json,
    file_stamp,
    inside,
    is_plain_path,
    normalize_text,
    now_stamp,
    parse_clock,
    slugify,
    source_roots,
)
from .models import (
    Anchor,
    AnchorsPut,
    MetaPatch,
    Resource,
    StatePatch,
    TopicCreate,
    TopicPatch,
    TopicRecord,
    TopicsFile,
    VedioError,
    VideoRecord,
)
from .subtitles import align_cues, find_sidecar_caption, parse_subtitles

LOG = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY,
  summary TEXT NOT NULL,
  details TEXT NOT NULL,
  meta_stamp TEXT NOT NULL,
  media_stamp TEXT NOT NULL,
  guide_stamp TEXT NOT NULL DEFAULT '',
  available INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS state (
  id TEXT PRIMARY KEY,
  progress REAL NOT NULL DEFAULT 0,
  favorite INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '',
  last_played TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS versions (
  previous TEXT PRIMARY KEY,
  following TEXT NOT NULL UNIQUE,
  entry_id TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  undo TEXT,
  CHECK (previous <> following)
);
CREATE TABLE IF NOT EXISTS archives (
  id TEXT PRIMARY KEY,
  summary TEXT NOT NULL,
  details TEXT NOT NULL,
  media_stamp TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS study_media AS
  SELECT id, summary, details, media_stamp, available, 0 AS archived FROM videos
  UNION ALL
  SELECT id, summary, details, media_stamp, 1 AS available, 1 AS archived FROM archives a
  WHERE NOT EXISTS (SELECT 1 FROM videos v WHERE v.id = a.id);
CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(
  id UNINDEXED,
  kind UNINDEXED,
  start UNINDEXED,
  label UNINDEXED,
  body,
  tokenize='trigram'
);
"""

_SELECT_MEDIA = """
SELECT v.id, v.summary, v.media_stamp, v.available, v.archived,
       COALESCE(s.progress, 0) AS progress,
       COALESCE(s.favorite, 0) AS favorite,
       COALESCE(s.last_played, '') AS last_played,
       COALESCE(s.notes, '') AS notes
FROM study_media v
LEFT JOIN state s USING (id)
"""

VALID_SEARCH_KINDS = {"video", "anchor", "guide", "note", "subtitle", "source"}


def _entry_id(record: dict) -> str:
    return f"course:{record['courseId']}" if record.get("courseId") else f"video:{record['id']}"


def _extract_time_from_text(text: str, duration: float) -> float:
    m_hash = MD_TIME_RE.search(text)
    if m_hash:
        val = float(m_hash.group(1))
        if 0 <= val < max(duration, 1e-6):
            return round(val, 3)
    m_clock = TIMESTAMP_RE.search(text)
    if m_clock:
        val = parse_clock(m_clock.group(1))
        if val is not None and 0 <= val < max(duration, 1e-6):
            return round(val, 3)
    return 0.0


def _guide_chunks(text: str, duration: float) -> list[tuple[float, str, str]]:
    """Split Markdown guide into searchable chunks while extracting first timestamp per chunk."""
    chunks: list[tuple[float, str, str]] = []
    heading = ""
    for raw_block in re.split(r"\n[ \t]*\n+", text.replace("\r\n", "\n").strip()):
        block = raw_block.strip()
        if not block:
            continue
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        if len(lines) == 1 and lines[0].startswith("#"):
            heading = lines[0].lstrip("#").strip()
            chunks.append((_extract_time_from_text(heading, duration), heading[:240], normalize_text(heading)))
            continue
        if lines[0].startswith("#"):
            heading = lines[0].lstrip("#").strip()
        plain = " ".join(lines)
        start = _extract_time_from_text(plain, duration)
        label = (f"{heading} · {plain}" if heading and not plain.startswith("#") else plain)[:240]
        chunks.append((start, label, normalize_text(plain)))
    return chunks


def _note_rows(vid: str, notes: str, duration: float) -> list[tuple[str, str, float, str, str]]:
    rows: list[tuple[str, str, float, str, str]] = []
    for raw_line in notes.replace("\r\n", "\n").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        start = _extract_time_from_text(line, duration)
        rows.append((vid, "note", start, line[:240], normalize_text(line)))
    return rows


def _video_lookup_row(record: VideoRecord) -> tuple[str, str, float, str, str]:
    parts = [record.title, record.category, record.topic, *record.tags, *record.projects]
    label = " · ".join(dict.fromkeys(p for p in parts if p))
    body_parts = [label]
    if record.summary:
        body_parts.append(record.summary)
    if Path(record.file).stem == record.title:
        body_parts.append(Path(record.file).name)
    return record.id, "video", 0.0, label[:240], normalize_text(" ".join(body_parts))


def _anchor_lookup_rows(record: VideoRecord) -> list[tuple[str, str, float, str, str]]:
    rows: list[tuple[str, str, float, str, str]] = []
    seen_concepts: set[tuple[str, float]] = set()
    for anchor in record.anchors:
        label = f"{anchor.title} — {anchor.note}" if anchor.note else anchor.title
        body = " ".join([anchor.title, anchor.note, *anchor.concepts]).strip()
        rows.append((record.id, "anchor", anchor.time, label[:240], normalize_text(body)))
        for c in anchor.concepts:
            seen_concepts.add((c, anchor.time))
    for concept in record.concepts:
        if (concept.name, concept.time) not in seen_concepts:
            rows.append((record.id, "anchor", concept.time, concept.name, normalize_text(concept.name)))
    return rows


def _subtitle_lookup_rows(record: VideoRecord) -> list[tuple[str, str, float, str, str]]:
    rows: list[tuple[str, str, float, str, str]] = []
    for track in (record.cues, record.extraCues):
        for cue in track:
            rows.append((record.id, "subtitle", cue.start, cue.text[:240], normalize_text(cue.text)))
    return rows


def _source_lookup_rows(record: VideoRecord) -> list[tuple[str, str, float, str, str]]:
    rows: list[tuple[str, str, float, str, str]] = []
    for src in record.sources:
        label = f"{src.symbol}  {src.path}:{src.line}".strip()
        rows.append((record.id, "source", src.start, label[:240], normalize_text(label + " " + src.snippet)))
    return rows


def _make_cover(path: Path, dest: Path, duration: float) -> None:
    try:
        data = ingest.frame(path, min(duration * 0.18, 25.0), 640)
        if data:
            atomic_write_bytes(dest, data)
    except (OSError, subprocess.SubprocessError):
        LOG.warning("封面生成失败 %s", path.name)


def _attach_sidecar_caption(root: Path, caption: Path, raw: dict) -> bool:
    if raw.get("cues") and not raw.get("autoCaption"):
        return False
    stamp = file_stamp(caption)
    if stamp == raw.get("autoCaption"):
        return False
    data = caption.read_bytes()
    cues = align_cues(parse_subtitles(data.decode("utf-8-sig", errors="replace")), raw["duration"])
    if not cues or file_stamp(caption) != stamp:
        return False
    dest = root / "subtitles" / f"{raw['id']}{caption.suffix.lower()}"
    atomic_write_bytes(dest, data)
    owned = {f"subtitles/{raw['id']}{ext}" for ext in (".srt", ".vtt")}
    resources = [r for r in raw.get("resources", []) if r["file"] not in owned]
    resources.append({"name": "字幕", "file": f"subtitles/{dest.name}"})
    raw.update(cues=cues, resources=resources, autoCaption=stamp)
    return True


def _record_split(record: VideoRecord) -> tuple[str, str]:
    dumped = record.model_dump(exclude={"extraCues"})
    details = {key: dumped.pop(key) for key in ("anchors", "concepts", "cues", "sources", "resources")}
    dumped.update(
        anchorCount=len(record.anchors),
        cueCount=len(record.cues),
        sourceCount=len(record.sources),
        hasGuide=bool(record.guide),
    )
    return compact_json(dumped), compact_json(details)


class Library:
    """Manages a Vedio v2 library directory and its SQLite index."""

    def __init__(self, root: Path):
        if root.expanduser().is_symlink():
            raise ValueError("库根目录不能是软链接")
        self.root = root.expanduser().resolve()
        self.lock = threading.Lock()
        self._file_hashes: dict[str, str] = {}
        self._duplicates: list[list[str]] = []
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        for folder in ("videos", "metadata", "database", "covers", "subtitles", "guides", "screenshots", "source-maps"):
            path = self.root / folder
            if path.is_symlink():
                raise ValueError(f"库目录不能是软链接 {folder}")
            path.mkdir(mode=0o700, exist_ok=True)
        self.db = self.root / "database" / "library.sqlite3"
        if self.db.is_symlink():
            raise ValueError("索引数据库不能是软链接")
        with self.connect() as db:
            self.db.chmod(0o600)
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=20)
        try:
            db.row_factory = sqlite3.Row
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def media_lock(self, *, exclusive: bool = False):
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
        fd = os.open(self.db.parent / ".publish.lock", flags, 0o600)
        with os.fdopen(fd, "r+") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            yield

    # --- Indexing helpers ---

    def _guide_file_and_stamp(self, record: VideoRecord) -> tuple[Path | None, str]:
        if not record.guide:
            return None, ""
        path = inside(self.root, record.guide, {"guides"})
        if not path:
            return None, ""
        try:
            return path, file_stamp(path)
        except OSError:
            return None, ""

    def reindex_video_rows(self, db: sqlite3.Connection, record: VideoRecord) -> str:
        """Rebuild all 6 FTS5 lookup kinds for a single video."""
        guide_path, g_stamp = self._guide_file_and_stamp(record)
        db.execute("DELETE FROM lookup WHERE id=?", (record.id,))
        rows: list[tuple[str, str, float, str, str]] = [_video_lookup_row(record)]
        rows.extend(_anchor_lookup_rows(record))
        rows.extend(_subtitle_lookup_rows(record))
        rows.extend(_source_lookup_rows(record))
        if guide_path:
            try:
                text = guide_path.read_text(encoding="utf-8", errors="replace")
                for start, label, body in _guide_chunks(text, record.duration):
                    rows.append((record.id, "guide", start, label, body))
            except OSError:
                pass
        note_row = db.execute("SELECT notes FROM state WHERE id=?", (record.id,)).fetchone()
        if note_row and note_row["notes"]:
            rows.extend(_note_rows(record.id, note_row["notes"], record.duration))
        db.executemany("INSERT INTO lookup VALUES (?,?,?,?,?)", rows)
        return g_stamp

    def index_record(self, db: sqlite3.Connection, record: VideoRecord, meta_stamp: str, media_stamp: str) -> None:
        summary_json, details_json = _record_split(record)
        g_stamp = self.reindex_video_rows(db, record)
        db.execute(
            "INSERT OR REPLACE INTO videos VALUES (?,?,?,?,?,?,1)",
            (record.id, summary_json, details_json, meta_stamp, media_stamp, g_stamp),
        )

    def archive_record(self, db: sqlite3.Connection, raw: dict, archived_path: Path) -> None:
        record = VideoRecord.model_validate({**raw, "file": archived_path.relative_to(self.root).as_posix(), "role": "archive"})
        summary_json, details_json = _record_split(record)
        db.execute(
            "INSERT OR REPLACE INTO archives VALUES (?,?,?,?)",
            (record.id, summary_json, details_json, file_stamp(archived_path)),
        )

    def _discover(self, path: Path, sha: str) -> dict:
        vid = sha[:16]
        info = ingest.probe(path)
        cover = self.root / "covers" / f"{vid}.jpg"
        _make_cover(path, cover, info["duration"])
        return {
            "schemaVersion": 2,
            "id": vid,
            "sha256": sha,
            "file": f"videos/{path.name}",
            "title": path.stem,
            "kind": "raw",
            "category": OTHER_CATEGORY,
            "topic": DEFAULT_TOPIC,
            "tags": [],
            "role": "core",
            "order": 999,
            "projects": [],
            "summary": "",
            "duration": info["duration"],
            "size": path.stat().st_size,
            "width": info["width"],
            "height": info["height"],
            "codec": info["codec"],
            "audio": info["audio"],
            "created": now_stamp(),
            "original": "",
            "cover": f"covers/{cover.name}" if cover.is_file() else "",
            "anchors": info["anchors"],
            "concepts": [],
            "cues": [],
            "extraCues": [],
            "sources": [],
            "guide": "",
            "resources": [],
            "courseId": "",
            "version": 0,
            "managedByVedio": False,
        }

    # --- Incremental Scan ---

    def scan(self) -> dict:
        from .retire import reconcile_archives

        with self.lock, self.media_lock(), self.connect() as db:
            archived = reconcile_archives(self, db)
            known = {
                row["id"]: row
                for row in db.execute("SELECT id, summary, meta_stamp, media_stamp, guide_stamp, available FROM videos")
            }
            by_stamp = {row["media_stamp"]: row for row in known.values()}
            active: set[str] = set()
            pending: list[tuple[VideoRecord, str, str]] = []
            hashes: dict[str, str] = {}
            members: dict[str, list[str]] = {}
            updated = 0

            listing = sorted((self.root / "videos").iterdir())
            names = {p.name for p in listing}
            for path in listing:
                if path.suffix.lower() not in MOVIES or path.name.startswith("."):
                    continue
                if not inside(self.root, f"videos/{path.name}", {"videos"}):
                    continue
                try:
                    m_stamp = file_stamp(path)
                    caption = find_sidecar_caption(self.root / "videos", path.stem, root=self.root, names=names)
                    prev = by_stamp.get(m_stamp)
                    if prev:
                        vid = prev["id"]
                        meta_path = self.root / "metadata" / f"{vid}.json"
                        prev_summary = json.loads(prev["summary"])
                        guide_rel = prev_summary.get("guide", "")
                        guide_file = inside(self.root, guide_rel, {"guides"}) if guide_rel else None
                        g_stamp = file_stamp(guide_file) if guide_file else ""
                        if (
                            not caption
                            and not meta_path.is_symlink()
                            and meta_path.is_file()
                            and file_stamp(meta_path) == prev["meta_stamp"]
                            and g_stamp == prev["guide_stamp"]
                            and prev_summary["file"] == f"videos/{path.name}"
                        ):
                            members.setdefault(prev_summary["sha256"], []).append(path.name)
                            active.add(vid)
                            continue
                    sha = (
                        json.loads(prev["summary"])["sha256"]
                        if prev
                        else self._file_hashes.get(m_stamp) or ingest.digest(path)
                    )
                    hashes[m_stamp] = sha
                    members.setdefault(sha, []).append(path.name)
                    vid = sha[:16]
                    if vid in active or vid in archived:
                        continue
                    meta_path = self.root / "metadata" / f"{vid}.json"
                    if meta_path.is_symlink():
                        continue
                    changed = not meta_path.is_file()
                    if not changed:
                        raw = json.loads(meta_path.read_bytes())
                        record = VideoRecord.model_validate(raw)
                        if record.id != vid or record.sha256 != sha:
                            raise ValueError("元数据与视频摘要不匹配")
                        if record.archivedTrash:
                            continue
                        if record.trashRecord:
                            raw["trashRecord"] = ""
                            raw["archivedTrash"] = False
                            changed = True
                        if record.file != f"videos/{path.name}":
                            old_movie = inside(self.root, record.file, {"videos"})
                            if old_movie and old_movie.name in names:
                                known_old = by_stamp.get(file_stamp(old_movie))
                                if (known_old and known_old["id"] == vid) or ingest.digest(old_movie) == sha:
                                    continue
                            raw["file"] = f"videos/{path.name}"
                            changed = True
                    else:
                        raw = self._discover(path, sha)
                    if caption and _attach_sidecar_caption(self.root, caption, raw):
                        changed = True
                    if file_stamp(path) != m_stamp:
                        continue
                    if changed:
                        atomic_write_json(meta_path, raw)
                    record = VideoRecord.model_validate(raw)
                    record.size = path.stat().st_size
                    guide_file, g_stamp = self._guide_file_and_stamp(record)
                    if (
                        not changed
                        and prev
                        and file_stamp(meta_path) == prev["meta_stamp"]
                        and g_stamp == prev["guide_stamp"]
                    ):
                        active.add(vid)
                        continue
                    pending.append((record, file_stamp(meta_path), m_stamp))
                    if vid in known:
                        updated += 1
                    active.add(vid)
                except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
                    LOG.warning("本轮跳过 %s (%s)", path.name, type(exc).__name__)

            for record, meta_st, media_st in pending:
                self.index_record(db, record, meta_st, media_st)

            self._file_hashes = hashes
            self._duplicates = [grp for sha, grp in members.items() if sha[:16] in active and len(grp) > 1]

            for vid, row in known.items():
                if vid not in active and row["available"]:
                    meta_path = inside(self.root, f"metadata/{vid}.json", {"metadata"})
                    if meta_path:
                        try:
                            raw = json.loads(meta_path.read_bytes())
                        except (OSError, ValueError):
                            raw = None
                        if isinstance(raw, dict) and raw.get("trashRecord") and raw.get("id") == vid:
                            db.execute("DELETE FROM lookup WHERE id=?", (vid,))
                            db.execute("DELETE FROM videos WHERE id=?", (vid,))
                            continue
                if bool(row["available"]) != (vid in active):
                    db.execute("UPDATE videos SET available=? WHERE id=?", (int(vid in active), vid))

            total = db.execute("SELECT count(*) FROM videos").fetchone()[0]
            return {"added": len(active - known.keys()), "updated": updated, "total": total}

    # --- Read views ---

    def _movie_path(self, view: dict, archived: bool) -> Path | None:
        if not archived:
            return inside(self.root, view["file"], {"videos"})
        path = Path(view["file"])
        expected = ("courses", view.get("courseId", ""), "history", f"v{view.get('version', 0)}")
        if path.parent.parts != expected or path.suffix.lower() not in MOVIES:
            return None
        return inside(self.root, view["file"], {"courses"})

    def _version_maps(self, db: sqlite3.Connection) -> tuple[dict[str, dict], dict[str, dict]]:
        by_prev: dict[str, dict] = {}
        by_next: dict[str, dict] = {}
        for row in db.execute(
            "SELECT previous, following, entry_id, description, undo IS NULL AS managed FROM versions"
        ):
            item = dict(row)
            by_prev[item["previous"]] = item
            by_next[item["following"]] = item
        return by_prev, by_next

    def _format_summary(
        self,
        row: sqlite3.Row,
        by_prev: dict[str, dict],
        by_next: dict[str, dict],
        present_ids: set[str],
    ) -> dict:
        view = json.loads(row["summary"])
        view.pop("sha256", None)
        vid = row["id"]
        archived = bool(row["archived"])
        path = self._movie_path(view, archived)
        try:
            available = bool(row["available"] and path and row["media_stamp"] == file_stamp(path))
        except OSError:
            available = False
        cover_path = inside(self.root, view.get("cover", ""), {"covers"})
        guide_path = inside(self.root, view.get("guide", ""), {"guides"}) if view.get("guide") else None

        entry_id = _entry_id(view)
        prev_link = by_next.get(vid)
        next_link = by_prev.get(vid)
        previous_id = ""
        next_id = ""
        version_change = ""
        version_managed = False
        if prev_link:
            entry_id = prev_link["entry_id"]
            if prev_link["previous"] in present_ids:
                previous_id = prev_link["previous"]
                version_change = prev_link["description"]
                version_managed = bool(prev_link["managed"])
        if next_link:
            entry_id = next_link["entry_id"]
            if next_link["following"] in present_ids:
                next_id = next_link["following"]

        view.update(
            available=available,
            archived=archived,
            cover=f"/api/videos/{vid}/cover" if cover_path and cover_path.suffix.lower() in PICTURES else "",
            hasGuide=bool(guide_path),
            hasNote=bool((row["notes"] or "").strip()),
            progress=row["progress"],
            favorite=bool(row["favorite"]),
            lastPlayed=row["last_played"],
            entryId=entry_id,
            previousId=previous_id,
            nextId=next_id,
            versionChange=version_change,
            versionManaged=version_managed,
        )
        return view

    def videos(self, *, include_archived: bool = False) -> list[dict]:
        with self.connect() as db:
            all_rows = db.execute(_SELECT_MEDIA).fetchall()
            present_ids = {r["id"] for r in all_rows}
            by_prev, by_next = self._version_maps(db)
            items = [
                self._format_summary(row, by_prev, by_next, present_ids)
                for row in all_rows
                if include_archived or not row["archived"]
            ]
        return sorted(items, key=lambda r: r["created"], reverse=True)

    def _version_chain(self, db: sqlite3.Connection, vid: str) -> list[dict]:
        by_prev, by_next = self._version_maps(db)
        head = vid
        seen = {head}
        while head in by_next and by_next[head]["previous"] not in seen:
            head = by_next[head]["previous"]
            seen.add(head)
        chain_ids = [head]
        curr = head
        while curr in by_prev and by_prev[curr]["following"] not in chain_ids:
            curr = by_prev[curr]["following"]
            chain_ids.append(curr)
        placeholders = ",".join("?" for _ in chain_ids)
        rows = {
            r["id"]: r
            for r in db.execute(f"SELECT id, summary, archived FROM study_media WHERE id IN ({placeholders})", chain_ids)
        }
        chain = []
        for idx, cid in enumerate(chain_ids):
            if cid not in rows:
                continue
            summary = json.loads(rows[cid]["summary"])
            incoming = by_next.get(cid)
            chain.append(
                {
                    "id": cid,
                    "title": summary["title"],
                    "version": summary.get("version") or (idx + 1),
                    "change": incoming["description"] if incoming else "",
                    "archived": bool(rows[cid]["archived"]) or cid in by_prev,
                    "managed": bool(incoming["managed"]) if incoming else bool(summary.get("managedByVedio")),
                    "current": cid == vid,
                }
            )
        return chain

    def _verify_source(self, source: dict) -> tuple[bool, str]:
        """Verify library-internal snapshot first, then optional VEDIO_SOURCE_ROOTS external path."""
        sha = source.get("sha256", "")
        if not SHA_RE.fullmatch(sha):
            return False, ""

        def check_external(ext_str: str) -> str:
            if not ext_str or any(c in ext_str for c in "\0?#\r\n"):
                return ""
            ext_path = Path(ext_str)
            if not ext_path.is_absolute() or ext_path.suffix.lower() not in SOURCE_TYPES:
                return ""
            allowed_roots = source_roots()
            if not any(
                ext_path.is_relative_to(base) and not any(p.startswith(".") for p in ext_path.relative_to(base).parts)
                for base in allowed_roots
            ):
                return ""
            try:
                if (
                    ext_path.resolve(strict=True) == ext_path
                    and ext_path.is_file()
                    and ext_path.stat().st_size < MAX_SOURCE_BYTES
                    and ingest.digest(ext_path) == sha
                ):
                    return str(ext_path)
            except (OSError, RuntimeError):
                return ""
            return ""

        raw_path = source.get("path", "")
        snap = inside(self.root, raw_path, {"source-maps"})
        if snap and snap.suffix.lower() in SOURCE_TYPES:
            try:
                if snap.stat().st_size < MAX_SOURCE_BYTES and ingest.digest(snap) == sha:
                    ext_target = check_external(source.get("externalPath", ""))
                    return True, ext_target or str(snap)
            except OSError:
                return False, ""

        ext_only = check_external(raw_path)
        if ext_only:
            return True, ext_only
        return False, ""

    def video(self, vid: str) -> dict | None:
        if not ID_RE.fullmatch(vid):
            return None
        with self.connect() as db:
            row = db.execute(
                "SELECT v.id, v.summary, v.details, v.media_stamp, v.available, v.archived, "
                "COALESCE(s.progress, 0) AS progress, COALESCE(s.favorite, 0) AS favorite, "
                "COALESCE(s.last_played, '') AS last_played, COALESCE(s.notes, '') AS notes "
                "FROM study_media v LEFT JOIN state s USING (id) WHERE v.id=?",
                (vid,),
            ).fetchone()
            if row is None:
                return None
            present_ids = {r[0] for r in db.execute("SELECT id FROM study_media")}
            by_prev, by_next = self._version_maps(db)
            data = self._format_summary(row, by_prev, by_next, present_ids)
            details = json.loads(row["details"])
            versions = self._version_chain(db, vid)
        data.update(details, notes=row["notes"], versions=versions)
        verified_cache: dict[tuple[str, str, str], tuple[bool, str]] = {}
        for src in data["sources"]:
            key = (src.get("path", ""), src.get("externalPath", ""), src.get("sha256", ""))
            if key not in verified_cache:
                verified_cache[key] = self._verify_source(src)
            ok, target = verified_cache[key]
            src["verified"] = ok
            src["cursorTarget"] = target
        for idx, resource in enumerate(data["resources"]):
            resource["url"] = f"/api/videos/{vid}/resources/{idx}"
        return data

    def asset(self, vid: str, kind: str, index: int = 0) -> Path | None:
        if not ID_RE.fullmatch(vid):
            return None
        with self.connect() as db:
            row = db.execute(
                "SELECT summary, details, media_stamp, available, archived FROM study_media WHERE id=?",
                (vid,),
            ).fetchone()
        if not row:
            return None
        summary = json.loads(row["summary"])
        if kind == "cover":
            path = inside(self.root, summary.get("cover", ""), {"covers"})
            return path if path and path.suffix.lower() in PICTURES else None
        if kind == "stream" and row["available"]:
            path = self._movie_path(summary, bool(row["archived"]))
            try:
                if path and path.suffix.lower() in MOVIES and file_stamp(path) == row["media_stamp"]:
                    return path
            except OSError:
                return None
        if kind == "resource":
            resources = json.loads(row["details"]).get("resources", [])
            if 0 <= index < len(resources):
                return inside(self.root, resources[index]["file"], RESOURCES)
        return None

    def guide_image(self, vid: str, index: int, filename: str) -> Path | None:
        if not ID_RE.fullmatch(vid) or Path(filename).name != filename or Path(filename).suffix.lower() not in PICTURES:
            return None
        guide = self.asset(vid, "resource", index)
        if not guide or guide.suffix.lower() not in {".md", ".markdown"}:
            return None
        return inside(self.root, f"screenshots/{vid}/{filename}", {"screenshots"})

    # --- Direct Layer 1 & Layer 2 mutations ---

    def _load_active_record(self, vid: str) -> tuple[Path, VideoRecord]:
        if not ID_RE.fullmatch(vid):
            raise VedioError("无效的视频编号", 422)
        meta_path = inside(self.root, f"metadata/{vid}.json", {"metadata"})
        if not meta_path:
            raise VedioError("视频未收录或已归档", 404)
        raw = json.loads(meta_path.read_bytes())
        record = VideoRecord.model_validate(raw)
        if record.trashRecord:
            raise VedioError("视频已移入废纸篓", 404)
        return meta_path, record

    def _summary_for_id(self, db: sqlite3.Connection, vid: str) -> dict | None:
        row = db.execute(_SELECT_MEDIA + " WHERE v.id=?", (vid,)).fetchone()
        if not row:
            return None
        present_ids = {r[0] for r in db.execute("SELECT id FROM study_media")}
        by_prev, by_next = self._version_maps(db)
        return self._format_summary(row, by_prev, by_next, present_ids)

    def update_state(self, vid: str, patch: StatePatch) -> dict:
        changes = patch.model_dump(exclude_unset=True)
        if not changes or any(v is None for v in changes.values()):
            raise VedioError("缺少有效的进度、收藏或笔记", 422)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT summary FROM study_media WHERE id=?", (vid,)).fetchone()
            if not row:
                raise VedioError("视频未收录", 404)
            duration = json.loads(row["summary"])["duration"]
            db.execute("INSERT OR IGNORE INTO state (id) VALUES (?)", (vid,))
            if "progress" in changes:
                db.execute(
                    "UPDATE state SET progress=?, last_played=? WHERE id=?",
                    (min(duration, float(changes["progress"])), now_stamp(), vid),
                )
            if "favorite" in changes:
                db.execute("UPDATE state SET favorite=? WHERE id=?", (int(bool(changes["favorite"])), vid))
            if "notes" in changes:
                notes_text = changes["notes"]
                db.execute("UPDATE state SET notes=? WHERE id=?", (notes_text, vid))
                db.execute("DELETE FROM lookup WHERE id=? AND kind='note'", (vid,))
                note_rows = _note_rows(vid, notes_text, duration)
                if note_rows:
                    db.executemany("INSERT INTO lookup VALUES (?,?,?,?,?)", note_rows)
            result = self._summary_for_id(db, vid)
        assert result is not None
        return result

    def update_meta(self, vid: str, patch: MetaPatch) -> dict:
        changes = patch.model_dump(exclude_unset=True)
        if not changes or any(v is None for v in changes.values()):
            raise VedioError("请至少提供一个有效的元数据字段", 422)
        with self.lock, self.media_lock(exclusive=True), self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM archives WHERE id=?", (vid,)).fetchone():
                raise VedioError("历史归档版本不支持修改元数据", 409)
            meta_path, record = self._load_active_record(vid)
            if (
                changes.get("role", "archive") != "archive"
                and db.execute("SELECT 1 FROM versions WHERE previous=?", (vid,)).fetchone()
            ):
                raise VedioError("已有新版关联，请先撤销关联再修改旧版角色", 409)
            merged = {**record.model_dump(), **changes}
            updated = VideoRecord.model_validate(merged)
            atomic_write_json(meta_path, updated.model_dump())
            media_path = inside(self.root, updated.file, {"videos"})
            m_stamp = file_stamp(media_path) if media_path else ""
            summary_json, details_json = _record_split(updated)
            db.execute(
                "UPDATE videos SET summary=?, details=?, meta_stamp=? WHERE id=?",
                (summary_json, details_json, file_stamp(meta_path), vid),
            )
            db.execute("DELETE FROM lookup WHERE id=? AND kind='video'", (vid,))
            db.execute("INSERT INTO lookup VALUES (?,?,?,?,?)", _video_lookup_row(updated))
            if not media_path and m_stamp == "":
                db.execute("UPDATE videos SET available=0 WHERE id=?", (vid,))
            result = self._summary_for_id(db, vid)
        assert result is not None
        return result

    def put_anchors(self, vid: str, payload: AnchorsPut) -> list[dict]:
        anchors = payload.anchors
        with self.lock, self.media_lock(exclusive=True), self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM archives WHERE id=?", (vid,)).fetchone():
                raise VedioError("历史归档版本不支持修改锚点", 409)
            meta_path, record = self._load_active_record(vid)
            last_t = -1.0
            for anchor in anchors:
                if anchor.time <= last_t or anchor.time >= record.duration:
                    raise VedioError("锚点时间必须严格递增且小于视频时长", 422)
                if anchor.endTime is not None and anchor.endTime > record.duration + 0.05:
                    raise VedioError("锚点 endTime 不能超出视频时长", 422)
                last_t = anchor.time
            updated = VideoRecord.model_validate({**record.model_dump(), "anchors": [a.model_dump() for a in anchors]})
            atomic_write_json(meta_path, updated.model_dump())
            summary_json, details_json = _record_split(updated)
            db.execute(
                "UPDATE videos SET summary=?, details=?, meta_stamp=? WHERE id=?",
                (summary_json, details_json, file_stamp(meta_path), vid),
            )
            db.execute("DELETE FROM lookup WHERE id=? AND kind='anchor'", (vid,))
            rows = _anchor_lookup_rows(updated)
            if rows:
                db.executemany("INSERT INTO lookup VALUES (?,?,?,?,?)", rows)
        return [a.model_dump() for a in updated.anchors]

    def get_guide(self, vid: str) -> dict:
        if not ID_RE.fullmatch(vid):
            raise VedioError("无效的视频编号", 422)
        with self.connect() as db:
            row = db.execute("SELECT summary FROM study_media WHERE id=?", (vid,)).fetchone()
        if not row:
            raise VedioError("视频未收录", 404)
        guide_rel = json.loads(row["summary"]).get("guide", "")
        if not guide_rel:
            return {"exists": False, "path": "", "content": "", "updatedAt": ""}
        path = inside(self.root, guide_rel, {"guides"})
        if not path:
            return {"exists": False, "path": "", "content": "", "updatedAt": ""}
        content = path.read_text(encoding="utf-8", errors="replace")
        mtime = datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="milliseconds")
        return {"exists": True, "path": guide_rel, "content": content, "updatedAt": mtime}

    def put_guide(self, vid: str, content: str) -> dict:
        with self.lock, self.media_lock(exclusive=True), self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM archives WHERE id=?", (vid,)).fetchone():
                raise VedioError("历史归档版本不支持编辑讲义", 409)
            meta_path, record = self._load_active_record(vid)
            guide_rel = record.guide or f"guides/{vid}/guide.md"
            if not guide_rel.startswith(f"guides/{vid}/") or not guide_rel.endswith((".md", ".markdown")):
                guide_rel = f"guides/{vid}/guide.md"
            guide_path = self.root / guide_rel
            if guide_path.is_symlink() or guide_path.parent.is_symlink():
                raise VedioError("讲义路径不能是软链接", 409)
            atomic_write_bytes(guide_path, content.encode("utf-8"))
            g_stamp = file_stamp(guide_path)

            resources = list(record.resources)
            if not any(r.file == guide_rel for r in resources):
                resources.insert(0, {"name": "学习讲义", "file": guide_rel})
            updated = VideoRecord.model_validate(
                {**record.model_dump(), "guide": guide_rel, "resources": [r if isinstance(r, dict) else r.model_dump() for r in resources]}
            )
            atomic_write_json(meta_path, updated.model_dump())
            summary_json, details_json = _record_split(updated)
            db.execute(
                "UPDATE videos SET summary=?, details=?, meta_stamp=?, guide_stamp=? WHERE id=?",
                (summary_json, details_json, file_stamp(meta_path), g_stamp, vid),
            )
            db.execute("DELETE FROM lookup WHERE id=? AND kind='guide'", (vid,))
            guide_rows = [
                (vid, "guide", start, label, body) for start, label, body in _guide_chunks(content, updated.duration)
            ]
            if guide_rows:
                db.executemany("INSERT INTO lookup VALUES (?,?,?,?,?)", guide_rows)
        updated_at = datetime.fromtimestamp(guide_path.stat().st_mtime).astimezone().isoformat(timespec="milliseconds")
        return {"ok": True, "path": guide_rel, "updatedAt": updated_at}

    # --- Topics (metadata/topics.json) ---

    def _read_topics_file(self) -> TopicsFile:
        path = inside(self.root, "metadata/topics.json", {"metadata"})
        if not path:
            return TopicsFile()
        try:
            if path.stat().st_size > MAX_TOPICS_BYTES:
                raise ValueError("topics.json 过大")
            return TopicsFile.model_validate_json(path.read_bytes())
        except (OSError, ValueError):
            LOG.warning("无法解析 metadata/topics.json，返回空主题表")
            return TopicsFile()

    def _write_topics_file(self, data: TopicsFile) -> None:
        path = self.root / "metadata" / "topics.json"
        if path.is_symlink():
            raise VedioError("topics.json 不能是软链接", 409)
        atomic_write_json(path, data.model_dump())

    def _sanitize_topic_view(self, topic: TopicRecord, known_ids: set[str], counts: Counter) -> dict:
        data = topic.model_dump()
        data["stages"] = [
            {**st, "videos": [v for v in st["videos"] if v in known_ids]}
            for st in data["stages"]
        ]
        data["stages"] = [st for st in data["stages"] if st["videos"]]
        data["bridges"] = {vid: bridge for vid, bridge in data["bridges"].items() if vid in known_ids}
        if data["architecture"]:
            node_ids = {n["id"] for n in data["architecture"]["nodes"]}
            for node in data["architecture"]["nodes"]:
                node["videos"] = [v for v in node["videos"] if v in known_ids]
            data["architecture"]["edges"] = [
                e for e in data["architecture"]["edges"]
                if e["source"] != e["target"] and e["source"] in node_ids and e["target"] in node_ids
            ]
        data["videoCount"] = counts[(topic.category, topic.name)]
        data["ephemeral"] = False
        return data

    def topics(self) -> list[dict]:
        topics_file = self._read_topics_file()
        with self.connect() as db:
            rows = db.execute("SELECT id, summary FROM videos").fetchall()
            all_ids = {r[0] for r in db.execute("SELECT id FROM study_media")}
        counts: Counter = Counter()
        for row in rows:
            summary = json.loads(row["summary"])
            counts[(summary["category"], summary["topic"])] += 1

        views: list[dict] = []
        seen_pairs: set[tuple[str, str]] = set()
        used_slugs: set[str] = set()
        for topic in topics_file.topics:
            seen_pairs.add((topic.category, topic.name))
            used_slugs.add(topic.slug)
            views.append(self._sanitize_topic_view(topic, all_ids, counts))

        for (cat, name), count in sorted(counts.items()):
            if (cat, name) in seen_pairs:
                continue
            base_slug = slugify(name, fallback_seed=f"{cat}/{name}")
            slug = base_slug
            suffix = 2
            while slug in used_slugs:
                slug = f"{base_slug[:70]}-{suffix}"
                suffix += 1
            used_slugs.add(slug)
            views.append(
                {
                    "slug": slug,
                    "category": cat,
                    "name": name,
                    "summary": "",
                    "order": 999,
                    "stages": [],
                    "bridges": {},
                    "architecture": None,
                    "glossary": [],
                    "capstone": None,
                    "references": [],
                    "videoCount": count,
                    "ephemeral": True,
                }
            )
        views.sort(key=lambda t: (t["order"], t["category"], t["name"]))
        return views

    def create_topic(self, payload: TopicCreate) -> dict:
        with self.lock, self.media_lock(exclusive=True):
            topics_file = self._read_topics_file()
            existing_slugs = {t.slug for t in topics_file.topics}
            existing_pairs = {(t.category, t.name) for t in topics_file.topics}
            if (payload.category, payload.name) in existing_pairs:
                raise VedioError("该分类下已存在同名主题", 409)
            slug = payload.slug or slugify(payload.name, fallback_seed=f"{payload.category}/{payload.name}")
            if payload.slug and slug in existing_slugs:
                raise VedioError(f"主题 slug 已存在: {slug}", 409)
            base_slug = slug
            idx = 2
            while slug in existing_slugs:
                slug = f"{base_slug[:70]}-{idx}"
                idx += 1
            record = TopicRecord(**{**payload.model_dump(exclude={"slug"}), "slug": slug})
            topics_file.topics.append(record)
            self._write_topics_file(topics_file)
        return next(t for t in self.topics() if t["slug"] == slug)

    def update_topic(self, slug: str, patch: TopicPatch) -> dict:
        changes = patch.model_dump(exclude_unset=True)
        if not changes:
            raise VedioError("缺少要更新的主题字段", 422)
        with self.lock, self.media_lock(exclusive=True), self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            topics_file = self._read_topics_file()
            target_idx = next((i for i, t in enumerate(topics_file.topics) if t.slug == slug), None)
            if target_idx is None:
                # Allow promoting an ephemeral topic from videos if matched by slug
                current_views = {t["slug"]: t for t in self.topics()}
                eph = current_views.get(slug)
                if not eph:
                    raise VedioError("主题不存在", 404)
                base_topic = TopicRecord(slug=slug, category=eph["category"], name=eph["name"])
                topics_file.topics.append(base_topic)
                target_idx = len(topics_file.topics) - 1

            old = topics_file.topics[target_idx]
            merged = {**old.model_dump(), **changes}
            updated = TopicRecord.model_validate(merged)

            for i, item in enumerate(topics_file.topics):
                if i != target_idx and (item.category, item.name) == (updated.category, updated.name):
                    raise VedioError("目标分类下已存在同名主题", 409)

            old_pair = (old.category, old.name)
            new_pair = (updated.category, updated.name)
            topics_file.topics[target_idx] = updated
            self._write_topics_file(topics_file)

            if old_pair != new_pair:
                for meta_path in sorted((self.root / "metadata").glob("*.json")):
                    if not ID_RE.fullmatch(meta_path.stem) or meta_path.is_symlink():
                        continue
                    try:
                        raw = json.loads(meta_path.read_bytes())
                        rec = VideoRecord.model_validate(raw)
                    except (OSError, ValueError):
                        continue
                    if (rec.category, rec.topic) != old_pair:
                        continue
                    rec.category = updated.category
                    rec.topic = updated.name
                    atomic_write_json(meta_path, rec.model_dump())
                    if not rec.trashRecord and db.execute("SELECT 1 FROM videos WHERE id=?", (rec.id,)).fetchone():
                        summary_json, details_json = _record_split(rec)
                        db.execute(
                            "UPDATE videos SET summary=?, details=?, meta_stamp=? WHERE id=?",
                            (summary_json, details_json, file_stamp(meta_path), rec.id),
                        )
                        db.execute("DELETE FROM lookup WHERE id=? AND kind='video'", (rec.id,))
                        db.execute("INSERT INTO lookup VALUES (?,?,?,?,?)", _video_lookup_row(rec))

                for row in db.execute("SELECT following, undo FROM versions WHERE undo IS NOT NULL").fetchall():
                    snap = json.loads(row["undo"])
                    changed = False
                    for key in ("original", "linked"):
                        grp = snap.get(key)
                        if isinstance(grp, dict) and (grp.get("category"), grp.get("topic")) == old_pair:
                            grp["category"] = updated.category
                            grp["topic"] = updated.name
                            changed = True
                    if changed:
                        db.execute("UPDATE versions SET undo=? WHERE following=?", (compact_json(snap), row["following"]))

        return next(t for t in self.topics() if t["slug"] == slug)

    # --- Version chains & conservative migration ---

    @staticmethod
    def _anchor_mapper(old_anchors: list[dict], old_duration: float, new_anchors: list[dict], new_duration: float):
        starts = [a["time"] for a in old_anchors]
        old_counts = Counter(a["title"] for a in old_anchors)
        new_counts = Counter(a["title"] for a in new_anchors)
        intervals: dict[str, tuple[float, float]] = {}
        for i, anchor in enumerate(new_anchors):
            title = anchor["title"].strip()
            if title and old_counts[title] == 1 and new_counts[title] == 1:
                stop = anchor.get("endTime") or (new_anchors[i + 1]["time"] if i + 1 < len(new_anchors) else new_duration)
                intervals[title] = (anchor["time"], stop)

        def map_time(seconds: float) -> float | None:
            idx = bisect_right(starts, seconds) - 1
            if idx < 0 or seconds >= old_duration:
                return None
            interval = intervals.get(old_anchors[idx]["title"].strip())
            if not interval:
                return None
            target = interval[0] + (seconds - starts[idx])
            return round(target, 3) if target < interval[1] else None

        return map_time

    @staticmethod
    def _state_dict(db: sqlite3.Connection, vid: str) -> dict:
        row = db.execute("SELECT progress, favorite, notes, last_played FROM state WHERE id=?", (vid,)).fetchone()
        return dict(row) if row else {"progress": 0.0, "favorite": 0, "notes": "", "last_played": ""}

    def _save_state_in_tx(self, db: sqlite3.Connection, vid: str, state: dict, duration: float) -> None:
        db.execute(
            "INSERT OR REPLACE INTO state (id, progress, favorite, notes, last_played) "
            "VALUES (:id, :progress, :favorite, :notes, :last_played)",
            {**state, "id": vid},
        )
        db.execute("DELETE FROM lookup WHERE id=? AND kind='note'", (vid,))
        if state["notes"]:
            rows = _note_rows(vid, state["notes"], duration)
            if rows:
                db.executemany("INSERT INTO lookup VALUES (?,?,?,?,?)", rows)

    def _inherit_guide_if_missing(self, old_rec: VideoRecord, new_rec: VideoRecord) -> bool:
        if new_rec.guide or not old_rec.guide:
            return False
        old_guide = inside(self.root, old_rec.guide, {"guides"})
        if not old_guide:
            return False
        content = old_guide.read_text(encoding="utf-8", errors="replace")
        old_video_abs = str(self.root / old_rec.file)
        new_video_abs = str(self.root / new_rec.file).replace("#", "%23")
        content = content.replace(old_video_abs, new_video_abs)
        new_rel = f"guides/{new_rec.id}/guide.md"
        atomic_write_bytes(self.root / new_rel, content.encode("utf-8"))
        new_rec.guide = new_rel
        if not any(r.file == new_rel for r in new_rec.resources):
            new_rec.resources.insert(0, Resource(name="学习讲义", file=new_rel))
        return True

    def connect_versions_in_tx(
        self,
        db: sqlite3.Connection,
        old_rec: VideoRecord,
        new_rec: VideoRecord,
        change: str,
        *,
        managed: bool,
    ) -> dict:
        a, b = old_rec.id, new_rec.id
        conflict = db.execute(
            "SELECT 1 FROM versions WHERE previous IN (?,?) OR following=?",
            (a, b, b),
        ).fetchone()
        if a == b or conflict:
            raise VedioError("只能将最新一版与独立新视频关联，请先撤销已有版本关联", 409)
        if not managed and new_rec.role == "archive":
            raise VedioError("归档状态的历史视频不能直接作为新版", 409)

        parent = db.execute("SELECT entry_id FROM versions WHERE following=?", (a,)).fetchone()
        original_entry = parent["entry_id"] if parent else _entry_id(old_rec.model_dump())
        entry_id = _entry_id(new_rec.model_dump()) if new_rec.courseId else original_entry

        map_time = self._anchor_mapper(
            [x.model_dump() for x in old_rec.anchors],
            old_rec.duration,
            [x.model_dump() for x in new_rec.anchors],
            new_rec.duration,
        )

        # Conservative migration of metadata / concepts / guide on new record
        orig_meta = {
            "category": new_rec.category,
            "topic": new_rec.topic,
            "role": new_rec.role,
            "order": new_rec.order,
            "projects": list(new_rec.projects),
            "summary": new_rec.summary,
            "concepts": [c.model_dump() for c in new_rec.concepts],
        }
        if not managed:
            new_rec.category = old_rec.category
            new_rec.topic = old_rec.topic
            new_rec.role = old_rec.role if old_rec.role in {"core", "elective"} else "core"
            new_rec.order = old_rec.order
            if old_rec.projects and not new_rec.projects:
                new_rec.projects = list(old_rec.projects)
            if old_rec.summary and not new_rec.summary:
                new_rec.summary = old_rec.summary
        if old_rec.concepts and not new_rec.concepts:
            remapped = []
            for c in old_rec.concepts:
                mapped = map_time(c.time)
                if mapped is not None:
                    remapped.append({"name": c.name, "time": mapped})
            if remapped:
                new_rec.concepts = [c for c in VideoRecord.model_validate({**new_rec.model_dump(), "concepts": remapped}).concepts]
        guide_copied = self._inherit_guide_if_missing(old_rec, new_rec)

        linked_meta = {
            "category": new_rec.category,
            "topic": new_rec.topic,
            "role": new_rec.role,
            "order": new_rec.order,
            "projects": list(new_rec.projects),
            "summary": new_rec.summary,
            "concepts": [c.model_dump() for c in new_rec.concepts],
        }

        # State migration (progress, favorite, notes with remapped timestamps)
        old_state = self._state_dict(db, a)
        before_state = self._state_dict(db, b)
        label = f"v{old_rec.version}" if old_rec.version else f"旧版 {a[:8]}"

        def remap_note_ts(match: re.Match) -> str:
            sec = parse_clock(match.group(1))
            pos = map_time(sec) if sec is not None else None
            if pos is None:
                return f"[{label} {match.group(1)}]"
            h, rem = divmod(int(pos), 3600)
            return "[" + (f"{h}:" if h else "") + f"{rem // 60:02d}:{rem % 60:02d}]"

        inherited_notes = TIMESTAMP_RE.sub(remap_note_ts, old_state["notes"]) if old_state["notes"] else ""
        after_state = {**before_state, "favorite": int(bool(before_state["favorite"] or old_state["favorite"]))}
        progress_mapped = False
        if not before_state["last_played"] and not before_state["progress"] and old_state["progress"]:
            mapped_prog = map_time(old_state["progress"])
            if mapped_prog is not None:
                after_state["progress"] = mapped_prog
                after_state["last_played"] = old_state["last_played"]
                progress_mapped = True
        if inherited_notes and inherited_notes != before_state["notes"]:
            combined = (before_state["notes"] + "\n\n" if before_state["notes"] else "") + inherited_notes
            if len(combined) <= 100_000:
                after_state["notes"] = combined
        if after_state != before_state:
            self._save_state_in_tx(db, b, after_state, new_rec.duration)

        if original_entry != entry_id:
            db.execute("UPDATE versions SET entry_id=? WHERE entry_id=?", (entry_id, original_entry))

        undo_payload = None
        if not managed:
            old_rec.role = "archive"
            old_meta_path = self.root / "metadata" / f"{a}.json"
            if old_meta_path.is_file():
                atomic_write_json(old_meta_path, old_rec.model_dump())
                s_json, d_json = _record_split(old_rec)
                db.execute(
                    "UPDATE videos SET summary=?, details=?, meta_stamp=? WHERE id=?",
                    (s_json, d_json, file_stamp(old_meta_path), a),
                )
            new_meta_path = self.root / "metadata" / f"{b}.json"
            if new_meta_path.is_file():
                atomic_write_json(new_meta_path, new_rec.model_dump())
                media_path = inside(self.root, new_rec.file, {"videos"})
                if media_path:
                    self.index_record(db, new_rec, file_stamp(new_meta_path), file_stamp(media_path))
            undo_payload = compact_json(
                {
                    "before": before_state,
                    "after": after_state,
                    "original": orig_meta,
                    "linked": linked_meta,
                    "originalId": original_entry,
                    "oldRole": "core",
                }
            )

        db.execute("INSERT INTO versions VALUES (?,?,?,?,?)", (a, b, entry_id, change, undo_payload))
        return {
            "entryId": entry_id,
            "progressMapped": progress_mapped,
            "notesInherited": bool(inherited_notes),
            "guideInherited": guide_copied,
        }

    def link_versions(self, previous: str, next_id: str, change: str = "") -> dict:
        with self.lock, self.media_lock(exclusive=True), self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            _, old_rec = self._load_active_record(previous)
            _, new_rec = self._load_active_record(next_id)
            if old_rec.courseId:
                raise VedioError("受管课程请使用 vedio update 或 vedio publish 发布新版本", 409)
            info = self.connect_versions_in_tx(db, old_rec, new_rec, change, managed=False)
            return {"ok": True, "entryId": info["entryId"]}

    @staticmethod
    def _restore_unchanged(current: dict, before: dict, after: dict, *groups: tuple[str, ...]) -> None:
        for fields in groups:
            if all(current.get(f) == after.get(f) for f in fields):
                for f in fields:
                    if f in before:
                        current[f] = before[f]

    def undo_version(self, previous: str, next_id: str) -> dict:
        with self.lock, self.media_lock(exclusive=True), self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT undo, entry_id FROM versions WHERE previous=? AND following=?",
                (previous, next_id),
            ).fetchone()
            if not row:
                raise VedioError("版本关系不存在或已变化", 409)
            if not row["undo"]:
                raise VedioError("受管课程版本链不可手工撤销", 409)
            if db.execute("SELECT 1 FROM versions WHERE previous=?", (next_id,)).fetchone():
                raise VedioError("请从最新一对版本开始撤销", 409)

            snap = json.loads(row["undo"])
            new_meta_path, new_rec = self._load_active_record(next_id)
            cur_state = self._state_dict(db, next_id)
            self._restore_unchanged(
                cur_state,
                snap["before"],
                snap["after"],
                ("progress", "last_played"),
                ("notes",),
                ("favorite",),
            )
            self._save_state_in_tx(db, next_id, cur_state, new_rec.duration)

            new_dump = new_rec.model_dump()
            self._restore_unchanged(
                new_dump,
                snap["original"],
                snap["linked"],
                ("category", "topic"),
                ("role",),
                ("order",),
                ("projects",),
                ("summary",),
                ("concepts",),
            )
            restored_new = VideoRecord.model_validate(new_dump)
            atomic_write_json(new_meta_path, restored_new.model_dump())
            media_path = inside(self.root, restored_new.file, {"videos"})
            if media_path:
                self.index_record(db, restored_new, file_stamp(new_meta_path), file_stamp(media_path))

            old_meta_path = inside(self.root, f"metadata/{previous}.json", {"metadata"})
            if old_meta_path:
                old_rec = VideoRecord.model_validate(json.loads(old_meta_path.read_bytes()))
                if old_rec.role == "archive":
                    old_rec.role = snap.get("oldRole", "core")
                    atomic_write_json(old_meta_path, old_rec.model_dump())
                    s_json, d_json = _record_split(old_rec)
                    db.execute(
                        "UPDATE videos SET summary=?, details=?, meta_stamp=? WHERE id=?",
                        (s_json, d_json, file_stamp(old_meta_path), previous),
                    )

            db.execute("DELETE FROM versions WHERE previous=? AND following=?", (previous, next_id))
            if snap.get("originalId", row["entry_id"]) != row["entry_id"]:
                db.execute(
                    "UPDATE versions SET entry_id=? WHERE entry_id=?",
                    (snap["originalId"], row["entry_id"]),
                )
        return {"ok": True}

    # --- Unified 6-kind FTS5 Search ---

    def search(
        self,
        query: str,
        *,
        kinds: set[str] | None = None,
        limit: int = 200,
        include_history: bool = True,
    ) -> list[dict]:
        term = normalize_text(query.strip())
        if not term or "\x00" in term:
            return []
        tokens = list(dict.fromkeys(term.split()))[:16]
        if not tokens:
            return []
        limit = max(1, min(int(limit), 2000))
        clauses: list[str] = []
        params: list = []
        long_tokens = [tok for tok in tokens if len(tok) >= 3]
        short_tokens = [tok for tok in tokens if len(tok) < 3]
        if long_tokens:
            clauses.append("l.body MATCH ?")
            params.append(" AND ".join('"' + tok.replace('"', '""') + '"' for tok in long_tokens))
        for tok in short_tokens:
            clauses.append("instr(l.body, ?) > 0")
            params.append(tok)
        if not include_history:
            clauses.append("m.archived = 0")
        if kinds:
            filtered = sorted(k for k in kinds if k in VALID_SEARCH_KINDS)
            if not filtered:
                return []
            placeholders = ",".join("?" for _ in filtered)
            clauses.append(f"l.kind IN ({placeholders})")
            params.extend(filtered)
        params.append(limit)
        sql = f"""
            SELECT l.id, l.kind, l.start, l.label, l.body, m.summary, m.archived
            FROM lookup l
            JOIN study_media m ON m.id = l.id
            WHERE {' AND '.join(clauses)}
            ORDER BY CASE l.kind
                WHEN 'video' THEN 0
                WHEN 'anchor' THEN 1
                WHEN 'source' THEN 2
                WHEN 'guide' THEN 3
                WHEN 'note' THEN 4
                ELSE 5 END,
                l.id, l.start
            LIMIT ?
        """
        with self.connect() as db:
            rows = db.execute(sql, params).fetchall()

        hits: list[dict] = []
        for row in rows:
            summary = json.loads(row["summary"])
            label = row["label"]
            body = row["body"]
            positions = [(body.find(tok), len(tok)) for tok in tokens]
            valid_pos = [(p, n) for p, n in positions if p >= 0]
            if valid_pos and len(body) > 120:
                pos, tok_len = min(valid_pos, key=lambda pair: pair[0])
                lo = max(0, pos - 40)
                hi = min(len(body), pos + tok_len + 80)
                snippet = ("…" if lo > 0 else "") + body[lo:hi].strip() + ("…" if hi < len(body) else "")
            else:
                snippet = label
            hits.append(
                {
                    "id": row["id"],
                    "kind": row["kind"],
                    "start": row["start"],
                    "text": label,
                    "snippet": snippet,
                    "videoTitle": summary["title"],
                    "category": summary["category"],
                    "topic": summary["topic"],
                    "archived": bool(row["archived"]),
                }
            )
        return hits

    # --- Management & Integrity Check ---

    def management(self) -> dict:
        videos = self.videos(include_archived=False)
        with self.connect() as db:
            archived_count = db.execute("SELECT count(*) FROM archives").fetchone()[0]
        return {
            "root": str(self.root),
            "total": len(videos),
            "size": sum(v["size"] for v in videos if v["available"]),
            "missing": sum(not v["available"] for v in videos),
            "free": shutil.disk_usage(self.root).free,
            "duplicates": self._duplicates,
            "archivedCount": archived_count,
        }

    def check(self, *, full: bool = True) -> dict:
        """Validate all active metadata files, movies, covers, resources, source snapshots, and timestamps."""
        issues: list[str] = []
        ids: set[str] = set()
        inodes: set[tuple[int, int]] = set()
        total_size = 0
        total_videos = 0

        for meta_path in sorted((self.root / "metadata").glob("*.json")):
            if not ID_RE.fullmatch(meta_path.stem) or meta_path.is_symlink():
                continue
            raw = json.loads(meta_path.read_bytes())
            record = VideoRecord.model_validate(raw)
            if record.id != meta_path.stem or record.id != record.sha256[:16]:
                issues.append(f"元数据 ID 不匹配: {meta_path.name}")
                continue
            if record.trashRecord:
                continue
            if record.id in ids:
                issues.append(f"重复视频 ID: {record.id}")
                continue
            ids.add(record.id)
            total_videos += 1

            movie = inside(self.root, record.file, {"videos"})
            if not movie or movie.parent != self.root / "videos" or movie.suffix.lower() not in MOVIES:
                issues.append(f"视频文件缺失或路径非法: {record.file}")
                continue
            dev, ino, size, _ = ingest.snapshot(movie)
            if size != record.size or (dev, ino) in inodes or (full and ingest.digest(movie) != record.sha256):
                issues.append(f"视频大小/inode/SHA-256 校验失败: {record.file}")
                continue
            inodes.add((dev, ino))
            total_size += size

            if record.cover and not inside(self.root, record.cover, {"covers"}):
                issues.append(f"封面缺失: {record.title}")
            if record.guide and not inside(self.root, record.guide, {"guides"}):
                issues.append(f"讲义缺失: {record.title}")
            for res in record.resources:
                if not inside(self.root, res.file, RESOURCES):
                    issues.append(f"资源文件缺失: {record.title} -> {res.file}")
            for anchor in record.anchors:
                if not (0 <= anchor.time < record.duration):
                    issues.append(f"锚点时间超界: {record.title} @ {anchor.time}")
            for cue in record.cues:
                if not (0 <= cue.start < cue.end <= record.duration + 0.05):
                    issues.append(f"字幕时间超界: {record.title}")
            for src in record.sources:
                if not (0 <= src.start < src.end <= record.duration + 0.05):
                    issues.append(f"源码时间轴超界: {record.title}")
                if src.path.startswith("source-maps/"):
                    snap = inside(self.root, src.path, {"source-maps"})
                    if not snap or (full and src.sha256 and ingest.digest(snap) != src.sha256):
                        issues.append(f"源码快照缺失或摘要不匹配: {src.path}")

        with self.connect() as db:
            archived_count = db.execute("SELECT count(*) FROM archives").fetchone()[0]
        return {
            "ok": not issues,
            "total": total_videos,
            "archived": archived_count,
            "size": total_size,
            "sha256": full,
            "issues": issues,
        }
