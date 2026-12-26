"""Atomic import, declarative course publishing, and unified in-place version updates."""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from . import course as course_mod
from . import ingest
from .config import (
    DEFAULT_TOPIC,
    ID_RE,
    MOVIES,
    OTHER_CATEGORY,
    atomic_write_json,
    file_stamp,
    inside,
    is_plain_path,
    now_stamp,
)
from .library import Library, _attach_sidecar_caption
from .models import CourseManifest, VedioError, VideoRecord
from .subtitles import align_cues, extract_embedded_subtitles, find_sidecar_caption


def _ensure_dir(root: Path, *parts: str) -> Path:
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"库目录不能是软链接 {path}")
        path.mkdir(mode=0o700, exist_ok=True)
    return path


def _load_existing_meta(root: Path, sha: str) -> dict | None:
    path = root / "metadata" / f"{sha[:16]}.json"
    if path.is_symlink():
        raise ValueError("不接受元数据软链接")
    if not path.exists():
        return None
    raw = json.loads(path.read_bytes())
    record = VideoRecord.model_validate(raw)
    if record.id != sha[:16] or record.sha256 != sha:
        raise ValueError("原记录与视频摘要不匹配，请先执行 vedio check")
    if record.trashRecord:
        return raw
    movie = inside(root, record.file, {"videos"})
    if not movie or movie.parent != root / "videos" or ingest.digest(movie) != sha:
        raise ValueError("原记录与视频文件不匹配，请先执行 vedio check")
    return raw


def _move_with_undo(source: Path, target: Path, undo: ExitStack) -> None:
    if target.is_symlink() or target.exists():
        raise FileExistsError(f"目标路径已存在 {target}")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if source.is_dir():
        source.rename(target)
    else:
        os.link(source, target)
        try:
            source.unlink()
        except OSError:
            target.unlink(missing_ok=True)
            raise
    undo.callback(target.rename, source)


def _check_previous(
    library: Library,
    manifest: CourseManifest | None,
    sha: str,
    fingerprint: str,
) -> tuple[Path | None, dict | None, bool]:
    root = library.root
    current_path: Path | None = None
    old: dict | None = None
    if manifest:
        current_path = _ensure_dir(root, "courses", manifest.courseId) / "current.json"
        if current_path.is_symlink():
            raise ValueError("非法课程记录")
        if current_path.exists():
            item = json.loads(current_path.read_text(encoding="utf-8"))
            old = _load_existing_meta(root, item.get("sha256", ""))
            if (
                not old
                or item.get("courseId") != manifest.courseId
                or old.get("courseId") != manifest.courseId
                or old.get("version") != item.get("version")
                or not old.get("managedByVedio")
            ):
                raise ValueError("历史课程版本记录与片库不一致")
            if (
                manifest.version == old["version"]
                and sha == old["sha256"]
                and item.get("manifestHash") == fingerprint
            ):
                return current_path, old, True
            if manifest.version <= old["version"]:
                raise ValueError(f"版本冲突：已发布 v{old['version']}，请使用更高版本号")
            if sha == old["sha256"]:
                raise ValueError("成片内容未变化，请保留当前版本")

    existing = _load_existing_meta(root, sha)
    if existing:
        if not manifest:
            return current_path, existing, True
        raise ValueError(f"相同成片已入库（ID={existing['id']}），拒绝覆盖")

    with library.connect() as db:
        archived = db.execute("SELECT summary, details FROM archives WHERE id=?", (sha[:16],)).fetchone()
    if archived:
        meta = json.loads(archived["summary"])
        if manifest or meta.get("sha256") != sha:
            raise ValueError("历史成片已归档，请使用新成片")
        if not library.asset(meta["id"], "stream"):
            raise ValueError("历史归档文件不可用")
        return current_path, {**meta, **json.loads(archived["details"])}, True
    return current_path, old, False


def _stage_base_video(
    stage: Path,
    movie: Path,
    sha: str,
    *,
    title: str,
    kind: str,
    category: str,
    topic: str,
    tags: list[str],
    role: str = "core",
    order: int = 999,
    projects: list[str] | None = None,
    summary: str = "",
) -> dict:
    vid = sha[:16]
    dest_name = ingest.safe_filename(title, movie.suffix)
    dest = stage / "videos" / dest_name
    ingest.independent_copy(movie, dest, sha)
    info = ingest.probe(dest)
    cover = stage / "covers" / f"{vid}.jpg"
    ingest.cover_and_check(dest, info["duration"], cover)
    created = datetime.fromtimestamp(movie.stat().st_mtime).astimezone().isoformat(timespec="milliseconds")
    return {
        "schemaVersion": 2,
        "id": vid,
        "sha256": sha,
        "file": f"videos/{dest_name}",
        "title": title,
        "kind": kind,
        "category": category,
        "topic": topic,
        "tags": list(dict.fromkeys(tags)),
        "role": role,
        "order": order,
        "projects": list(dict.fromkeys(projects or [])),
        "summary": summary,
        "duration": info["duration"],
        "size": dest.stat().st_size,
        "width": info["width"],
        "height": info["height"],
        "codec": info["codec"],
        "audio": info["audio"],
        "created": created,
        "original": str(movie),
        "cover": f"covers/{vid}.jpg",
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


def _install_staged(
    library: Library,
    stage: Path,
    raw: dict,
    current_path: Path | None,
    old: dict | None,
    fingerprint: str,
    change_note: str,
) -> tuple[Path | None, dict | None]:
    root = library.root
    vid = raw["id"]
    archived_path: Path | None = None
    migration_info: dict | None = None
    new_meta_path = root / "metadata" / f"{vid}.json"

    with ExitStack() as undo, library.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        new_rec = VideoRecord.model_validate(raw)
        if old and current_path:
            old_rec = VideoRecord.model_validate(old)
            history_dir = _ensure_dir(current_path.parent, "history", f"v{old_rec.version}")
            if not old_rec.trashRecord:
                if db.execute("SELECT 1 FROM videos WHERE id=?", (old_rec.id,)).fetchone() is None:
                    raise ValueError("上一版本尚未建立索引，请先执行扫描")
                archived_path = history_dir / Path(old_rec.file).name
                _move_with_undo(root / old_rec.file, archived_path, undo)
                library.archive_record(db, old, archived_path)
            old_meta_path = root / "metadata" / f"{old_rec.id}.json"
            _move_with_undo(old_meta_path, history_dir / "metadata.json", undo)
            if old_rec.trashRecord:
                tomb = {**old, "courseId": "", "managedByVedio": False}
                atomic_write_json(old_meta_path, tomb)
                undo.callback(old_meta_path.unlink, missing_ok=True)
            _move_with_undo(current_path, history_dir / "publication.json", undo)
            prior_state = db.execute("SELECT * FROM state WHERE id=?", (old_rec.id,)).fetchone()
            if prior_state:
                atomic_write_json(history_dir / "state.json", dict(prior_state))
            migration_info = library.connect_versions_in_tx(
                db, old_rec, new_rec, change_note or f"发布 v{new_rec.version}", managed=True
            )
            db.execute("DELETE FROM videos WHERE id=?", (old_rec.id,))

        for bucket in ("guides", "screenshots", "source-maps", "subtitles"):
            src_dir = stage / bucket / vid
            if src_dir.is_dir():
                _move_with_undo(src_dir, _ensure_dir(root, bucket) / vid, undo)
        for sidecar in (stage / "subtitles").glob(f"{vid}.*"):
            _move_with_undo(sidecar, _ensure_dir(root, "subtitles") / sidecar.name, undo)

        if raw.get("cover") and (stage / raw["cover"]).is_file():
            _move_with_undo(stage / raw["cover"], _ensure_dir(root, "covers") / f"{vid}.jpg", undo)
        atomic_write_json(stage / "metadata" / new_meta_path.name, new_rec.model_dump())
        _move_with_undo(stage / "metadata" / new_meta_path.name, new_meta_path, undo)
        _move_with_undo(stage / raw["file"], _ensure_dir(root, "videos") / Path(raw["file"]).name, undo)

        library.index_record(db, new_rec, file_stamp(new_meta_path), file_stamp(root / raw["file"]))

        if current_path:
            pub_record = {
                "id": new_rec.id,
                "sha256": new_rec.sha256,
                "title": new_rec.title,
                "courseId": new_rec.courseId,
                "version": new_rec.version,
                "file": new_rec.file,
                "manifestHash": fingerprint,
                "publishedAt": now_stamp(),
            }
            atomic_write_json(current_path, pub_record)
            undo.callback(current_path.unlink, missing_ok=True)
        db.commit()
        undo.pop_all()

    return archived_path, migration_info


def _deliver(
    root: Path,
    movie: Path,
    *,
    title: str,
    bundle_base: Path,
    manifest: CourseManifest | None = None,
    category: str | None = None,
    topic: str | None = None,
    tags: list[str] | None = None,
    role: str = "core",
    order: int = 999,
    projects: list[str] | None = None,
    summary: str = "",
    change_note: str = "",
) -> dict:
    if movie.suffix.lower() not in MOVIES:
        raise ValueError(f"不支持的视频格式 {movie.suffix}")
    library = Library(root)
    sha = ingest.digest(movie)
    fingerprint = ""
    if manifest:
        if manifest.sha256 and sha != manifest.sha256:
            raise ValueError("成片 SHA-256 与课程清单不一致")
        fingerprint = hashlib.sha256(
            json.dumps(manifest.model_dump(), sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

    with library.media_lock(exclusive=True):
        _, old, seen = _check_previous(library, manifest, sha, fingerprint)
        if seen and old:
            if old.get("trashRecord"):
                from .retire import restore_copy
                restore_copy(library, old, movie)
                status = "restored"
            else:
                status = "unchanged"
            return {
                "status": status,
                "id": old["id"],
                "title": old["title"],
                "file": old["file"],
                "courseId": old.get("courseId", ""),
                "version": old.get("version", 0),
                "anchorCount": len(old.get("anchors", [])),
                "cueCount": len(old.get("cues", [])),
                "sourceCount": len(old.get("sources", [])),
                "snapshotCount": 0,
            }

    if movie.resolve().is_relative_to(library.root):
        raise ValueError("请选择库外原片；已放入 videos/ 的文件请直接执行扫描")

    snapshot_count = 0
    with tempfile.TemporaryDirectory(prefix=".publish-", dir=library.root) as temp:
        stage = Path(temp)
        for sub in ("videos", "metadata", "covers", "guides", "subtitles", "screenshots", "source-maps"):
            (stage / sub).mkdir(mode=0o700, exist_ok=True)
        raw = _stage_base_video(
            stage,
            movie,
            sha,
            title=title,
            kind=manifest.kind if manifest else "raw",
            category=manifest.category if manifest else (category or OTHER_CATEGORY),
            topic=manifest.topic if manifest else (topic or DEFAULT_TOPIC),
            tags=manifest.tags if manifest else (tags or []),
            role=manifest.role if manifest else role,
            order=manifest.order if manifest else order,
            projects=manifest.projects if manifest else (projects or []),
            summary=manifest.summary if manifest else summary,
        )
        if manifest:
            raw.update(
                courseId=manifest.courseId,
                version=manifest.version,
                managedByVedio=True,
                repository=manifest.repository.model_dump() if manifest.repository else None,
            )
            stats = course_mod.apply_course_bundle(manifest, bundle_base, stage, raw, movie)
            snapshot_count = stats["snapshotCount"]
        else:
            caption = find_sidecar_caption(movie.parent, movie.stem)
            if caption:
                _attach_sidecar_caption(stage, caption, raw)

        if not raw.get("cues"):
            try:
                emb_cues, emb_res = extract_embedded_subtitles(stage / raw["file"], stage, raw["id"])
                if emb_cues:
                    raw["cues"] = align_cues(emb_cues, raw["duration"])
                    raw["resources"].extend(emb_res)
            except (OSError, subprocess.SubprocessError):
                pass

        with library.media_lock(exclusive=True):
            current_path, old, seen = _check_previous(library, manifest, sha, fingerprint)
            if seen and old:
                return {
                    "status": "unchanged",
                    "id": old["id"],
                    "title": old["title"],
                    "file": old["file"],
                    "courseId": old.get("courseId", ""),
                    "version": old.get("version", 0),
                    "anchorCount": len(old.get("anchors", [])),
                    "cueCount": len(old.get("cues", [])),
                    "sourceCount": len(old.get("sources", [])),
                    "snapshotCount": snapshot_count,
                }
            if old:
                raw["tags"] = list(dict.fromkeys([*old.get("tags", []), *raw["tags"]]))

            original_staged = stage / raw["file"]
            if (library.root / raw["file"]).exists() and (
                not old or old.get("trashRecord") or raw["file"] != old["file"]
            ):
                base_name = ingest.safe_filename(title, movie.suffix)
                unique_name = f"{Path(base_name).stem} · {raw['id']}{Path(base_name).suffix}"
                raw["file"] = f"videos/{unique_name}"
                original_staged.rename(stage / raw["file"])

            final_movie_ref = str(library.root / raw["file"]).replace("#", "%23")
            for md_file in (stage / "guides" / raw["id"]).glob("*.md"):
                body = md_file.read_text(encoding="utf-8")
                body = body.replace(str(original_staged), final_movie_ref).replace("__VIDEO_PATH__", final_movie_ref)
                md_file.write_text(body, encoding="utf-8")

            VideoRecord.model_validate(raw)
            archived_path, migration_info = _install_staged(
                library, stage, raw, current_path, old, fingerprint, change_note
            )

    result = {
        "status": "published" if manifest else "imported",
        "id": raw["id"],
        "title": raw["title"],
        "file": raw["file"],
        "courseId": raw.get("courseId", ""),
        "version": raw.get("version", 0),
        "anchorCount": len(raw.get("anchors", [])),
        "cueCount": len(raw.get("cues", [])),
        "sourceCount": len(raw.get("sources", [])),
        "snapshotCount": snapshot_count,
    }
    if archived_path:
        result["retained"] = str(archived_path)
    if migration_info:
        result["migrated"] = migration_info
    return result


def import_video(
    path: Path,
    root: Path,
    *,
    title: str | None = None,
    category: str | None = None,
    topic: str | None = None,
    tags: list[str] | None = None,
) -> dict | list[dict]:
    """Import a single video file or the first level of a directory as kind='raw'."""
    target = path.expanduser().absolute()
    if not is_plain_path(target):
        raise ValueError(f"不接受软链接路径 {path}")
    if target.is_dir():
        files = sorted(
            p
            for p in target.iterdir()
            if p.is_file() and not p.is_symlink() and not p.name.startswith(".") and p.suffix.lower() in MOVIES
        )
        if not files:
            raise ValueError(f"目录中没有可导入的视频文件: {path}")
        return [
            _deliver(
                root,
                movie,
                title=movie.stem,
                bundle_base=movie.parent,
                category=category,
                topic=topic,
                tags=tags,
            )
            for movie in files
        ]
    movie = course_mod.resolve_local(Path.cwd(), str(path))
    return _deliver(
        root,
        movie,
        title=title or movie.stem,
        bundle_base=movie.parent,
        category=category,
        topic=topic,
        tags=tags,
    )


def publish_course(bundle_path: Path, root: Path, *, change_note: str = "") -> dict:
    """Publish a standard course bundle directory or course.json manifest."""
    manifest, base, video = course_mod.load_bundle(bundle_path)
    return _deliver(root, video, title=manifest.title, bundle_base=base, manifest=manifest, change_note=change_note)


def _resolve_target(library: Library, key: str) -> dict:
    with library.connect() as db:
        rows = db.execute(
            "SELECT id, summary FROM videos WHERE id=? OR json_extract(summary, '$.courseId')=?",
            (key, key),
        ).fetchall()
    if not key or len(rows) != 1:
        raise VedioError(f"找不到唯一的在库视频或课程: {key}", 404)
    return json.loads(rows[0]["summary"])


def update_video(target_key: str, new_source: Path, root: Path, *, change: str = "") -> dict:
    """Unified update: replace an existing video/course with a new video file or course bundle."""
    library = Library(root)
    old = _resolve_target(library, target_key)
    old_id = old["id"]
    src = new_source.expanduser().absolute()
    if not is_plain_path(src):
        raise ValueError(f"不接受软链接路径 {new_source}")

    is_bundle = (src.is_dir() and (src / "course.json").is_file()) or (
        src.is_file() and src.suffix.lower() == ".json"
    )

    if is_bundle:
        manifest, base, video = course_mod.load_bundle(src)
        if old.get("managedByVedio") and old.get("courseId"):
            if manifest.courseId != old["courseId"]:
                raise ValueError(f"目标课程为 {old['courseId']}，不能用 {manifest.courseId} 替换")
            if manifest.version <= old.get("version", 0):
                manifest = manifest.model_copy(update={"version": int(old.get("version", 0)) + 1})
            receipt = _deliver(
                root, video, title=manifest.title, bundle_base=base, manifest=manifest, change_note=change
            )
            return {
                "status": "updated",
                "previousId": old_id,
                "id": receipt["id"],
                "courseId": receipt["courseId"],
                "version": receipt["version"],
                "retained": receipt.get("retained", ""),
                "migrated": receipt.get("migrated", {}),
            }
        # Legacy/raw video upgrading into a managed v1 course bundle
        receipt = _deliver(root, video, title=manifest.title, bundle_base=base, manifest=manifest, change_note=change)
        if receipt["id"] != old_id:
            link_info = library.link_versions(old_id, receipt["id"], change or f"升级为课程 {manifest.courseId} v{manifest.version}")
            return {
                "status": "updated",
                "previousId": old_id,
                "id": receipt["id"],
                "courseId": receipt["courseId"],
                "version": receipt["version"],
                "entryId": link_info["entryId"],
            }
        return {"status": "unchanged", "previousId": old_id, "id": receipt["id"], "courseId": receipt["courseId"], "version": receipt["version"]}

    # Single video file update
    if not src.is_file() or src.suffix.lower() not in MOVIES:
        raise ValueError("更新源必须是视频文件或含 course.json 的课程目录包")
    receipt = _deliver(
        root,
        src,
        title=old["title"],
        bundle_base=src.parent,
        category=old["category"],
        topic=old["topic"],
        tags=old.get("tags", []),
        role=old["role"] if old.get("role") in {"core", "elective"} else "core",
        order=old.get("order", 999),
        projects=old.get("projects", []),
        summary=old.get("summary", ""),
    )
    new_id = receipt["id"]
    if new_id == old_id:
        return {"status": "unchanged", "previousId": old_id, "id": new_id, "courseId": old.get("courseId", ""), "version": old.get("version", 0)}

    with library.lock, library.media_lock(exclusive=True), library.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        _, old_rec = library._load_active_record(old_id)
        _, new_rec = library._load_active_record(new_id)
        migrated = library.connect_versions_in_tx(db, old_rec, new_rec, change or "更新视频版本", managed=False)

    return {
        "status": "updated",
        "previousId": old_id,
        "id": new_id,
        "courseId": old.get("courseId", ""),
        "version": old.get("version", 0),
        "migrated": migrated,
    }
