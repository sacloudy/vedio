"""User-confirmed Finder Trash operations, crash recovery, and content-hash restoration."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import uuid4

from . import ingest, mac
from .config import ID_RE, MOVIES, atomic_write_json, file_stamp, inside, now_stamp
from .models import VideoRecord

LOG = logging.getLogger(__name__)


def _receipt_path(root: Path, vid: str) -> Path:
    folder = root
    for part in ("records", "trash", vid):
        folder = folder / part
        if folder.is_symlink():
            raise ValueError("回收记录目录不能是软链接")
        folder.mkdir(mode=0o700, exist_ok=True)
    return folder / f"{now_stamp().replace(':', '-')}-{uuid4().hex[:8]}.json"


def _archive_metadata(root: Path, vid: str, path: Path) -> dict:
    relative = path.relative_to(root)
    meta = inside(root, (relative.parent / "metadata.json").as_posix(), {"courses"})
    if not meta or path.is_symlink() or path.name.startswith(".") or path.suffix.lower() not in MOVIES:
        raise ValueError("归档路径无效")
    raw = json.loads(meta.read_bytes())
    record = VideoRecord.model_validate(raw)
    expected = ("courses", record.courseId, "history", f"v{record.version}")
    if (
        relative.parent.parts != expected
        or not record.managedByVedio
        or record.version < 1
        or record.id != vid
        or record.sha256[:16] != vid
        or record.file != f"videos/{path.name}"
        or record.trashRecord
    ):
        raise ValueError("归档资料与成片不匹配")
    return {**raw, "file": relative.as_posix()}


def trash(library, vid: str, expected_stamp: str) -> Path:
    """Move only a verified, indexed media file to Trash while keeping notes, guides, and metadata."""
    if not ID_RE.fullmatch(vid):
        raise ValueError("无效的视频编号")
    root = library.root
    with library.lock, library.media_lock(exclusive=True), library.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        path = library.asset(vid, "stream")
        if not path or file_stamp(path) != expected_stamp:
            raise ValueError("视频已被移动或修改，请刷新重试")
        archived = path.parent != root / "videos"
        meta = root / "metadata" / f"{vid}.json"
        if archived:
            if meta.parent.is_symlink() or meta.exists() or meta.is_symlink():
                raise ValueError("历史版本与在库记录冲突")
            raw = _archive_metadata(root, vid, path)
        else:
            if not inside(root, f"metadata/{vid}.json", {"metadata"}):
                raise ValueError("找不到视频资料，请重新扫描")
            raw = json.loads(meta.read_bytes())
        record = VideoRecord.model_validate(raw)
        if (
            record.trashRecord
            or record.id != vid
            or record.sha256[:16] != vid
            or root / record.file != path
            or ingest.digest(path) != record.sha256
        ):
            raise ValueError("视频和索引不匹配，请重新扫描")
        state_row = db.execute("SELECT * FROM state WHERE id=?", (vid,)).fetchone()
        receipt = _receipt_path(root, vid)
        entry = {
            "id": vid,
            "time": now_stamp(),
            "file": record.file,
            "sha256": record.sha256,
            "archived": archived,
            "metadata": raw,
            "state": dict(state_row) if state_row else None,
        }
        atomic_write_json(receipt, entry)
        marker = {**raw, "trashRecord": receipt.relative_to(root).as_posix()}
        if archived:
            marker["archivedTrash"] = True
        atomic_write_json(meta, marker)
        try:
            db.execute("DELETE FROM lookup WHERE id=?", (vid,))
            if archived:
                db.execute("DELETE FROM archives WHERE id=?", (vid,))
            else:
                db.execute("DELETE FROM videos WHERE id=?", (vid,))
            if file_stamp(path) != expected_stamp:
                raise ValueError("视频已变化，取消移入废纸篓")
            dest = mac.move_to_trash(path)
        except Exception:
            if path.exists():
                if archived:
                    meta.unlink(missing_ok=True)
                else:
                    atomic_write_json(meta, raw)
                receipt.unlink(missing_ok=True)
            raise
        try:
            atomic_write_json(receipt, {**entry, "trashed": str(dest)})
        except OSError:
            LOG.exception("已移入废纸篓 %s，恢复快照保留在 %s", dest, receipt)
        return dest


def _recover_archive(library, db, vid: str, marker: dict, source: Path | None = None) -> None:
    root = library.root
    target = root / marker["file"]
    raw = _archive_metadata(root, vid, target)
    record = VideoRecord.model_validate(raw)
    if record.sha256 != marker.get("sha256") or not marker.get("trashRecord"):
        raise ValueError("归档版本与回收记录不一致")
    if not target.exists():
        if source is None:
            if db.execute("SELECT 1 FROM archives WHERE id=?", (vid,)).fetchone():
                db.execute("DELETE FROM archives WHERE id=?", (vid,))
                db.execute("DELETE FROM lookup WHERE id=?", (vid,))
            return
        ingest.independent_copy(source, target, record.sha256)
    before = ingest.snapshot(target)
    if ingest.digest(target) != record.sha256 or ingest.snapshot(target) != before:
        raise ValueError("归档位置的文件与原视频不一致")
    db.execute("DELETE FROM archives WHERE id=?", (vid,))
    library.archive_record(db, raw, target)
    library.reindex_video_rows(db, record)
    (root / "metadata" / f"{vid}.json").unlink(missing_ok=True)


def reconcile_archives(library, db) -> set[str]:
    """Reconcile managed archive tombstones on scan after Finder restore or crash."""
    reserved = {row[0] for row in db.execute("SELECT id FROM archives")}
    for (vid,) in db.execute("SELECT previous FROM versions WHERE undo IS NULL").fetchall():
        if not ID_RE.fullmatch(vid):
            continue
        marker = inside(library.root, f"metadata/{vid}.json", {"metadata"})
        if not marker:
            continue
        try:
            raw = json.loads(marker.read_bytes())
            if isinstance(raw, dict) and raw.get("archivedTrash") and raw.get("id") == vid:
                reserved.add(vid)
                _recover_archive(library, db, vid, raw)
        except (OSError, TypeError, ValueError, KeyError):
            LOG.warning("历史版本尚未恢复 %s", vid)
    return reserved


def restore_copy(library, raw: dict, source: Path) -> None:
    """Restore a trashed movie when re-importing identical bytes (caller holds exclusive media_lock)."""
    root = library.root
    record = VideoRecord.model_validate(raw)
    if record.archivedTrash:
        with library.connect() as db:
            _recover_archive(library, db, record.id, raw, source)
        return
    target = root / record.file
    if (
        target.parent != root / "videos"
        or target.name.startswith(".")
        or target.suffix.lower() not in MOVIES
        or target.is_symlink()
    ):
        raise ValueError("旧版视频路径无效")
    if target.exists():
        if ingest.digest(target) != record.sha256:
            raise FileExistsError("恢复位置已被另一部视频占用")
    else:
        ingest.independent_copy(source, target, record.sha256)
    meta = root / "metadata" / f"{record.id}.json"
    active = {**raw, "trashRecord": "", "archivedTrash": False}
    atomic_write_json(meta, active)
    restored = VideoRecord.model_validate(active)
    with library.connect() as db:
        library.index_record(db, restored, file_stamp(meta), file_stamp(target))
