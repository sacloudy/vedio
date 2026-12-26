"""Lossless v0.4 -> v2 library migration tool with automatic pre-migration backup."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from . import ingest
from .config import (
    CODE_CATEGORY,
    DEFAULT_TOPIC,
    ID_RE,
    MOVIES,
    OTHER_CATEGORY,
    RESOURCES,
    SHA_RE,
    SOURCE_TYPES,
    atomic_write_bytes,
    atomic_write_json,
    compact_json,
    file_stamp,
    inside,
    is_plain_path,
    is_safe_relative,
    slugify,
)
from .library import Library
from .models import TopicRecord, TopicsFile, VideoRecord

_ROLE_MAP = {
    "主课": "core",
    "选修": "elective",
    "历史": "archive",
    "core": "core",
    "elective": "elective",
    "archive": "archive",
}


def _backup_directory(src: Path, dest: Path) -> None:
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"备份目录已存在: {dest}")
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform == "darwin":
        subprocess.run(["/bin/cp", "-c", "-R", "-p", str(src), str(dest)], check=True)
    else:
        shutil.copytree(src, dest, symlinks=False)


def _copy_file_cow(src: Path, dst: Path) -> None:
    dst.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if dst.exists():
        return
    if sys.platform == "darwin":
        subprocess.run(["/bin/cp", "-c", "-p", str(src), str(dst)], check=True)
    else:
        shutil.copy2(src, dst)


def _read_legacy_sqlite(legacy_root: Path) -> dict:
    db_path = legacy_root / "database" / "library.sqlite3"
    data = {
        "state": {},
        "study_edits": {},
        "study_topics": {},
        "study_intro_names": {},
        "study_versions": [],
        "study_archives": [],
    }
    if not db_path.is_file() or db_path.is_symlink():
        return data
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "state" in tables:
            data["state"] = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM state")}
        if "study_edits" in tables:
            for r in conn.execute("SELECT id, edits FROM study_edits"):
                try:
                    data["study_edits"][r["id"]] = json.loads(r["edits"])
                except ValueError:
                    continue
        if "study_topics" in tables:
            for r in conn.execute("SELECT category, topic, intro FROM study_topics"):
                data["study_topics"][(r["category"], r["topic"])] = r["intro"]
        if "study_intro_names" in tables:
            for r in conn.execute("SELECT category, original, topic FROM study_intro_names"):
                data["study_intro_names"][(r["category"], r["original"])] = r["topic"]
        if "study_versions" in tables:
            data["study_versions"] = [dict(r) for r in conn.execute("SELECT * FROM study_versions")]
        if "study_archives" in tables:
            data["study_archives"] = [dict(r) for r in conn.execute("SELECT * FROM study_archives")]
    finally:
        conn.close()
    return data


def _snapshot_rel_from_path(raw_path: str, used: set[str]) -> str:
    p = Path(raw_path)
    parts = [seg for seg in p.parts[-4:] if seg not in ("", "/", ".", "..") and not seg.startswith(".")]
    candidate = "/".join(parts) if parts else p.name
    if not is_safe_relative(candidate):
        candidate = p.name
    stem = Path(candidate).stem
    suffix = Path(candidate).suffix
    parent = Path(candidate).parent.as_posix()
    rel = candidate
    idx = 2
    while rel in used:
        name = f"{stem}-{idx}{suffix}"
        rel = f"{parent}/{name}" if parent != "." else name
        idx += 1
    used.add(rel)
    return rel


def _build_summary(intro_vid: dict, guide: dict, edits: dict) -> str:
    parts = []
    goal = edits.get("goal", guide.get("goal", ""))
    bg = edits.get("background", intro_vid.get("background", ""))
    content = edits.get("content", intro_vid.get("content", ""))
    for piece in (goal, content, bg):
        text = (piece or "").strip()
        if text and text not in parts:
            parts.append(text)
    return "\n\n".join(parts)[:8000]


def _build_anchors(raw: dict, guide: dict, edits: dict, duration: float) -> list[dict]:
    segments = edits.get("segments") or guide.get("segments") or []
    concepts = edits.get("concepts", guide.get("concepts", []))
    raw_items = segments if segments else raw.get("chapters", [])
    anchors: list[dict] = []
    last_t = -1.0
    for item in raw_items:
        t = round(float(item.get("start", item.get("time", 0.0))), 3)
        if t < 0 or t >= duration or t <= last_t:
            continue
        title = str(item.get("title") or "").strip().replace("\r", " ").replace("\n", " ")[:500]
        if not title:
            continue
        note = str(item.get("summary") or item.get("note") or "").strip()[:4000]
        anchors.append({"time": t, "title": title, "note": note, "concepts": []})
        last_t = t

    if anchors and concepts:
        for c in concepts:
            c_name = str(c.get("name", "")).strip()[:60]
            c_t = float(c.get("start", c.get("time", -1)))
            if not c_name or not (0 <= c_t < duration):
                continue
            owner = anchors[0]
            for anchor in anchors:
                if anchor["time"] <= c_t:
                    owner = anchor
                else:
                    break
            if c_name not in owner["concepts"] and len(owner["concepts"]) < 20:
                owner["concepts"].append(c_name)
    return anchors


def migrate_library(
    legacy_root: Path,
    target_root: Path | None = None,
    *,
    backup_dir: Path | None = None,
    no_backup: bool = False,
    dry_run: bool = False,
) -> dict:
    """Migrate a legacy v0.4 library into a clean v2 two-layer library."""
    legacy = legacy_root.expanduser().resolve(strict=True)
    if not legacy.is_dir() or legacy.is_symlink():
        raise ValueError(f"旧片库目录无效: {legacy}")

    in_place = target_root is None or target_root.expanduser().resolve() == legacy
    target = legacy if in_place else target_root.expanduser().resolve()

    resolved_backup: Path | None = None
    if backup_dir is not None:
        resolved_backup = backup_dir.expanduser().resolve()
    elif in_place and not no_backup:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        resolved_backup = legacy.parent / f"Vedio 迁移备份-{stamp}"

    # Read all legacy sources strictly read-only
    sqlite_data = _read_legacy_sqlite(legacy)
    intro_file = legacy / "metadata" / "introductions.json"
    legacy_intros = json.loads(intro_file.read_bytes()) if intro_file.is_file() and not intro_file.is_symlink() else []
    rg_file = legacy / "metadata" / "reading-guides.json"
    legacy_rgs = json.loads(rg_file.read_bytes()) if rg_file.is_file() and not rg_file.is_symlink() else {}

    intro_by_vid: dict[str, dict] = {}
    intro_group_by_vid: dict[str, tuple[str, str]] = {}
    for group in legacy_intros if isinstance(legacy_intros, list) else []:
        cat = group.get("category", "")
        orig_topic = group.get("topic", "")
        eff_topic = sqlite_data["study_intro_names"].get((cat, orig_topic), orig_topic)
        for vid, vdata in (group.get("videos") or {}).items():
            intro_by_vid[vid] = vdata
            intro_group_by_vid[vid] = (cat, eff_topic)

    meta_files = sorted(
        p for p in (legacy / "metadata").glob("*.json") if ID_RE.fullmatch(p.stem) and not p.is_symlink()
    )

    if dry_run:
        return {
            "status": "dry-run",
            "dryRun": True,
            "legacyRoot": str(legacy),
            "targetRoot": str(target),
            "backupDir": str(resolved_backup) if resolved_backup else "",
            "videos": len(meta_files),
            "topics": len(legacy_intros) if isinstance(legacy_intros, list) else 0,
            "stateRows": len(sqlite_data["state"]),
            "versions": len(sqlite_data["study_versions"]),
        }

    # Backup before any write if requested or in-place
    if resolved_backup is not None:
        _backup_directory(legacy, resolved_backup)

    # Copy media and supporting assets when migrating to a distinct target directory
    if not in_place:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        for folder in ("videos", "covers", "guides", "subtitles", "screenshots", "source-maps", "courses", "records"):
            src_dir = legacy / folder
            if src_dir.is_dir() and not src_dir.is_symlink():
                for src_file in sorted(src_dir.rglob("*")):
                    if src_file.is_file() and not src_file.is_symlink():
                        rel = src_file.relative_to(src_dir)
                        _copy_file_cow(src_file, target / folder / rel)

    # Ensure clean v2 database directory (remove old sqlite before rebuilding v2 schema)
    db_dir = target / "database"
    db_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    for old_db_file in ("library.sqlite3", "library.sqlite3-wal", "library.sqlite3-shm"):
        (db_dir / old_db_file).unlink(missing_ok=True)

    # Build TopicsFile (metadata/topics.json)
    topics_list: list[TopicRecord] = []
    used_slugs: set[str] = set()
    seen_topic_pairs: set[tuple[str, str]] = set()
    for group in legacy_intros if isinstance(legacy_intros, list) else []:
        cat = str(group.get("category") or OTHER_CATEGORY).strip()
        orig_topic = str(group.get("topic") or DEFAULT_TOPIC).strip()
        eff_name = sqlite_data["study_intro_names"].get((cat, orig_topic), orig_topic)
        if not cat or not eff_name or (cat, eff_name) in seen_topic_pairs:
            continue
        seen_topic_pairs.add((cat, eff_name))
        summary = sqlite_data["study_topics"].get((cat, eff_name)) or str(group.get("intro") or "").strip()
        base_slug = slugify(eff_name, fallback_seed=f"{cat}/{eff_name}")
        slug = base_slug
        idx = 2
        while slug in used_slugs:
            slug = f"{base_slug[:70]}-{idx}"
            idx += 1
        used_slugs.add(slug)
        topic_payload = {
            "slug": slug,
            "category": cat,
            "name": eff_name,
            "summary": summary[:4000],
            "order": int(group.get("order") or 999),
            "stages": group.get("stages") or [],
            "bridges": group.get("bridges") or {},
            "architecture": group.get("architecture"),
            "glossary": group.get("glossary") or [],
            "capstone": group.get("capstone"),
            "references": group.get("references") or [],
        }
        try:
            topics_list.append(TopicRecord.model_validate(topic_payload))
        except ValueError:
            topics_list.append(TopicRecord(slug=slug, category=cat, name=eff_name, summary=summary[:4000]))

    for (cat, name), intro in sqlite_data["study_topics"].items():
        if (cat, name) in seen_topic_pairs:
            continue
        seen_topic_pairs.add((cat, name))
        base_slug = slugify(name, fallback_seed=f"{cat}/{name}")
        slug = base_slug
        idx = 2
        while slug in used_slugs:
            slug = f"{base_slug[:70]}-{idx}"
            idx += 1
        used_slugs.add(slug)
        topics_list.append(TopicRecord(slug=slug, category=cat, name=name, summary=str(intro or "")[:4000]))

    atomic_write_json(target / "metadata" / "topics.json", TopicsFile(topics=topics_list).model_dump())

    # Convert every legacy metadata/<id>.json to v2 VideoRecord & snapshot verifiable external sources
    snapshots_copied = 0
    videos_migrated = 0
    for meta_path in meta_files:
        raw = json.loads(meta_path.read_bytes())
        vid = raw.get("id", meta_path.stem)
        if not ID_RE.fullmatch(vid) or not SHA_RE.fullmatch(raw.get("sha256", "")):
            continue
        edits = sqlite_data["study_edits"].get(vid, {})
        rg = legacy_rgs.get(vid, {}) if isinstance(legacy_rgs, dict) else {}
        intro_v = intro_by_vid.get(vid, {})
        duration = float(raw.get("duration") or 0.0)

        category = str(edits.get("category") or raw.get("category") or OTHER_CATEGORY).replace("\r", " ").replace("\n", " ").strip()[:200] or OTHER_CATEGORY
        topic = str(edits.get("topic") or raw.get("topic") or DEFAULT_TOPIC).replace("\r", " ").replace("\n", " ").strip()[:200] or DEFAULT_TOPIC
        title = str(edits.get("title") or raw.get("title") or Path(raw.get("file", vid)).stem).replace("\r", " ").replace("\n", " ").strip()[:500] or vid
        tags = edits.get("tags") if "tags" in edits else raw.get("tags", [])
        raw_role = edits.get("role") or rg.get("role") or "core"
        role = _ROLE_MAP.get(raw_role, "core")
        order = int(edits.get("order") or rg.get("order") or 999)
        projects = edits.get("projects") if "projects" in edits else rg.get("projects", [])
        summary = _build_summary(intro_v, rg, edits)
        anchors = _build_anchors(raw, rg, edits, duration)

        raw_concepts = edits.get("concepts") if "concepts" in edits else rg.get("concepts", [])
        concepts = []
        for c in raw_concepts or []:
            c_name = str(c.get("name", "")).strip()[:60]
            c_t = float(c.get("start", c.get("time", -1)))
            if c_name and 0 <= c_t < duration:
                concepts.append({"name": c_name, "time": round(c_t, 3)})

        # Locate or normalize guide.md
        resources = list(raw.get("resources", []))
        guide_rel = next((r["file"] for r in resources if r.get("file", "").startswith("guides/") and r["file"].endswith(".md")), "")
        if guide_rel and not (target / guide_rel).is_file():
            guide_rel = ""

        # Snapshot verifiable external sources into source-maps/<vid>/snapshot/
        used_snap_rels: set[str] = set()
        copied_by_src: dict[tuple[str, str], str] = {}
        new_sources = []
        for src in raw.get("sources", []):
            start = float(src.get("start", 0))
            end = min(float(src.get("end", 0)), duration)
            if not (0 <= start < end):
                continue
            src_path = str(src.get("path", ""))
            src_sha = str(src.get("sha256", ""))
            external_path = ""
            final_path = src_path
            basis = src.get("verificationBasis") or "import"
            if basis not in {"snapshot", "manifest", "import"}:
                basis = "import"

            if src_path.startswith("source-maps/") and (target / src_path).is_file():
                basis = "snapshot"
            elif src_path and Path(src_path).is_absolute() and SHA_RE.fullmatch(src_sha):
                ext = Path(src_path)
                key = (src_path, src_sha)
                if key in copied_by_src:
                    final_path = copied_by_src[key]
                    external_path = src_path
                    basis = "snapshot"
                elif (
                    ext.is_file()
                    and is_plain_path(ext)
                    and ext.suffix.lower() in SOURCE_TYPES
                    and ingest.digest(ext) == src_sha
                ):
                    rel = _snapshot_rel_from_path(src_path, used_snap_rels)
                    snap_rel = f"source-maps/{vid}/snapshot/{rel}"
                    snap_dest = target / snap_rel
                    snap_dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    shutil.copyfile(ext, snap_dest)
                    snap_dest.chmod(0o600)
                    copied_by_src[key] = snap_rel
                    snapshots_copied += 1
                    final_path = snap_rel
                    external_path = src_path
                    basis = "snapshot"

            line = max(1, int(src.get("line", 1)))
            end_line = max(line, int(src.get("endLine", line)))
            new_sources.append(
                {
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "path": final_path,
                    "externalPath": external_path,
                    "line": line,
                    "endLine": end_line,
                    "symbol": str(src.get("symbol", "")),
                    "sha256": src_sha,
                    "snippet": str(src.get("snippet", "")),
                    "firstLine": max(1, int(src.get("firstLine", 1))),
                    "verificationBasis": basis,
                }
            )

        kind = "course" if (raw.get("managedByVedio") or new_sources or guide_rel or category == CODE_CATEGORY) else "raw"
        repo_val = raw.get("repository")
        if not isinstance(repo_val, dict) or not repo_val.get("path"):
            repo_val = None

        cover_rel = str(raw.get("cover") or "")
        if cover_rel and not inside(target, cover_rel, {"covers"}):
            cover_rel = ""

        v2_record = VideoRecord.model_validate(
            {
                "schemaVersion": 2,
                "id": vid,
                "sha256": raw["sha256"],
                "file": raw["file"],
                "title": title,
                "kind": kind,
                "category": category,
                "topic": topic,
                "tags": [str(t).replace("\r", " ").replace("\n", " ").strip()[:60] for t in tags if str(t).strip()][:40],
                "role": role,
                "order": max(1, min(999, order)),
                "projects": [str(p).replace("\r", " ").replace("\n", " ").strip()[:60] for p in projects if str(p).strip()][:20],
                "summary": summary,
                "duration": duration,
                "size": int(raw.get("size") or 0),
                "width": int(raw.get("width") or 0),
                "height": int(raw.get("height") or 0),
                "codec": str(raw.get("codec") or ""),
                "audio": bool(raw.get("audio", True)),
                "created": str(raw.get("created") or ""),
                "original": str(raw.get("original") or ""),
                "cover": cover_rel,
                "anchors": anchors,
                "concepts": concepts,
                "cues": [
                    {"start": round(float(c["start"]), 3), "end": round(min(float(c["end"]), duration), 3), "text": str(c["text"])}
                    for c in raw.get("cues", [])
                    if 0 <= float(c["start"]) < min(float(c["end"]), duration)
                ],
                "extraCues": [
                    {"start": round(float(c["start"]), 3), "end": round(min(float(c["end"]), duration), 3), "text": str(c["text"])}
                    for c in raw.get("extraCues", [])
                    if 0 <= float(c["start"]) < min(float(c["end"]), duration)
                ],
                "sources": new_sources,
                "guide": guide_rel,
                "resources": [r for r in resources if inside(target, r.get("file", ""), RESOURCES)],
                "courseId": str(raw.get("courseId") or ""),
                "version": int(raw.get("version") or 0),
                "managedByVedio": bool(raw.get("managedByVedio", False)),
                "repository": repo_val,
                "autoCaption": str(raw.get("autoCaption") or ""),
                "trashRecord": str(raw.get("trashRecord") or ""),
                "archivedTrash": bool(raw.get("archivedTrash", False)),
            }
        )
        atomic_write_json(target / "metadata" / f"{vid}.json", v2_record.model_dump())
        videos_migrated += 1

    # Remove deprecated v0.4 sidecars from target so target is strictly clean v2
    for deprecated in ("introductions.json", "reading-guides.json", "maintenance.json"):
        (target / "metadata" / deprecated).unlink(missing_ok=True)
    for bak in (target / "metadata").glob("reading-guides-*.bak"):
        bak.unlink(missing_ok=True)

    # Populate v2 SQLite state, versions, archives, and rebuild full 6-kind FTS5 index
    lib = Library(target)
    with lib.connect() as db:
        for vid, st in sqlite_data["state"].items():
            db.execute(
                "INSERT OR REPLACE INTO state (id, progress, favorite, notes, last_played) VALUES (?,?,?,?,?)",
                (vid, float(st.get("progress", 0)), int(st.get("favorite", 0)), str(st.get("notes", "")), str(st.get("last_played", ""))),
            )
        for ver in sqlite_data["study_versions"]:
            db.execute(
                "INSERT OR REPLACE INTO versions (previous, following, entry_id, description, undo) VALUES (?,?,?,?,?)",
                (ver["previous"], ver["following"], ver["entry_id"], ver.get("description", ""), ver.get("undo")),
            )
        for arch in sqlite_data["study_archives"]:
            db.execute(
                "INSERT OR REPLACE INTO archives (id, summary, details, media_stamp) VALUES (?,?,?,?)",
                (arch["id"], arch["summary"], arch["details"], arch["media_stamp"]),
            )

    scan_result = lib.scan()
    check_result = lib.check(full=False)

    return {
        "status": "migrated",
        "dryRun": False,
        "legacyRoot": str(legacy),
        "targetRoot": str(target),
        "backupDir": str(resolved_backup) if resolved_backup else "",
        "videos": videos_migrated,
        "topics": len(topics_list),
        "snapshotsCopied": snapshots_copied,
        "stateRows": len(sqlite_data["state"]),
        "versions": len(sqlite_data["study_versions"]),
        "scan": scan_result,
        "check": check_result,
    }
