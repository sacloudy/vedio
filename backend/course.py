"""Standard declarative course bundle loader with self-contained source snapshot copying."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import unquote

from .config import (
    MAX_BUNDLE_FILE_BYTES,
    MAX_BUNDLE_FILES,
    MAX_BUNDLE_TOTAL_BYTES,
    MAX_TEXT_BYTES,
    MOVIES,
    PICTURES,
    SOURCE_TYPES,
    atomic_write_bytes,
    is_plain_path,
    is_safe_relative,
)
from .ingest import digest, snapshot
from .models import CourseManifest, Source
from .subtitles import align_cues, parse_subtitles

_EXCLUDED_DIRS = {"node_modules", "target", "dist", "build", "__pycache__", "venv", ".venv", ".git"}
_SECRET_NAME_RE = re.compile(r"credential|secret|password|token|private[_-]?key", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"(!?\[[^\n\]]*\])\((<[^>\n]+>|[^)\n]+)\)")


def resolve_local(base: Path, name: str, *, directory: bool = False) -> Path:
    if not name or not name.strip() or ".." in Path(name).parts:
        raise ValueError(f"不接受越级或空路径 {name!r}")
    path = (base / Path(name).expanduser()).absolute()
    if not is_plain_path(path):
        raise ValueError(f"不接受软链接路径 {path}")
    if directory:
        if not path.is_dir():
            raise ValueError(f"找不到目录 {path}")
    else:
        snapshot(path)
    return path.resolve(strict=True)


def read_text_file(path: Path) -> str:
    if snapshot(path)[2] > MAX_TEXT_BYTES:
        raise ValueError(f"文件过大 {path}")
    return path.read_text(encoding="utf-8-sig")


def load_bundle(bundle_path: Path) -> tuple[CourseManifest, Path, Path]:
    """Load a course bundle directory (containing course.json) or direct course.json manifest."""
    candidate = bundle_path.expanduser().absolute()
    if not is_plain_path(candidate):
        raise ValueError(f"不接受软链接路径 {candidate}")
    if candidate.is_dir():
        manifest_path = candidate / "course.json"
    else:
        manifest_path = candidate
    if not manifest_path.is_file() or manifest_path.suffix.lower() != ".json":
        raise ValueError(f"未找到课程清单 course.json: {bundle_path}")
    manifest_path = resolve_local(manifest_path.parent, manifest_path.name)
    course = CourseManifest.model_validate_json(read_text_file(manifest_path))
    video = resolve_local(manifest_path.parent, course.video)
    if video.suffix.lower() not in MOVIES:
        raise ValueError(f"不支持的视频格式 {video.suffix}")
    return course, manifest_path.parent, video


def _copy_asset(stage: Path, vid: str, bucket: str, src: Path | None, rel_name: str, *, data: bytes | None = None) -> Path:
    if not is_safe_relative(rel_name):
        raise ValueError(f"非法资源路径 {rel_name}")
    dest = stage / bucket / vid / rel_name
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if data is not None:
        atomic_write_bytes(dest, data)
    elif src is not None:
        shutil.copyfile(src, dest)
        dest.chmod(0o600)
    else:
        raise ValueError("缺少资源数据")
    return dest


def _copy_directory(
    folder: Path,
    stage: Path,
    vid: str,
    *,
    images: bool,
    image_map: dict[Path, Path],
    resources: list[dict],
) -> None:
    if stage.resolve().is_relative_to(folder.resolve()):
        raise ValueError("配套目录不能包含视频库")
    allowed = PICTURES if images else (SOURCE_TYPES | {".txt", ".ipynb", ".csv"}) - {".yaml", ".yml"}
    total = 0
    count = 0
    for directory, folders, files in os.walk(folder):
        base = Path(directory)
        folders[:] = sorted(
            f for f in folders if f not in _EXCLUDED_DIRS and not f.startswith(".") and not (base / f).is_symlink()
        )
        for name in sorted(files):
            path = base / name
            if (
                name.startswith(".")
                or path.suffix.lower() not in allowed
                or path.is_symlink()
                or _SECRET_NAME_RE.search(name)
            ):
                continue
            size = snapshot(path)[2]
            count += 1
            total += size
            if size > MAX_BUNDLE_FILE_BYTES or total > MAX_BUNDLE_TOTAL_BYTES or count > MAX_BUNDLE_FILES:
                raise ValueError(f"配套目录超限，请精简资料目录 {folder}")
            if images:
                if path not in image_map:
                    dest = _copy_asset(stage, vid, "screenshots", path, f"{len(image_map) + 1:03d}-{name}")
                    image_map[path] = dest
            else:
                rel = path.relative_to(folder).as_posix()
                dest = _copy_asset(stage, vid, "source-maps", path, f"experiments/{rel}")
                resources.append({"name": f"experiments/{rel}", "file": dest.relative_to(stage).as_posix()})
    if not count:
        raise ValueError(f"指定目录无可收录文件 {folder}")


def _collect_sources(course: CourseManifest, base: Path, stage: Path, vid: str, duration: float) -> tuple[list[dict], int]:
    """Validate source-map entries and copy referenced files into source-maps/<id>/snapshot/."""
    assert course.sourceMap is not None
    map_path = resolve_local(base, course.sourceMap)
    payload = json.loads(read_text_file(map_path))
    rows = payload.get("sources") if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"源码时间轴为空或格式无效 {map_path}")

    if course.sourceRoot:
        source_root = resolve_local(base, course.sourceRoot, directory=True)
    elif (base / "source").is_dir() and is_plain_path(base / "source"):
        source_root = (base / "source").resolve(strict=True)
    elif course.repository:
        source_root = resolve_local(base, course.repository.path, directory=True)
    else:
        source_root = base

    repo_root = resolve_local(base, course.repository.path, directory=True) if course.repository else None
    cache: dict[Path, tuple[str, list[str], str]] = {}
    items: list[dict] = []

    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("源码时间轴条目无效")
        rel = row.get("file") or row.get("path")
        if not isinstance(rel, str) or not is_safe_relative(rel):
            raise ValueError(f"源码相对路径无效 {rel!r}")
        src_file = resolve_local(source_root, rel)
        if not src_file.is_relative_to(source_root) or src_file.suffix.lower() not in SOURCE_TYPES:
            raise ValueError(f"源码必须位于声明的源码目录内 {rel}")
        if src_file not in cache:
            actual_sha = digest(src_file)
            lines = read_text_file(src_file).splitlines()
            snap_dest = _copy_asset(stage, vid, "source-maps", src_file, f"snapshot/{rel}")
            snap_rel = snap_dest.relative_to(stage).as_posix()
            cache[src_file] = (actual_sha, lines, snap_rel)
        actual_sha, lines, snap_rel = cache[src_file]
        expected_sha = row.get("sha256", "")
        if expected_sha and actual_sha != expected_sha:
            raise ValueError(f"源码摘要与声明不一致 {rel}")
        line = int(row["line"])
        end_line = int(row.get("endLine", line))
        start = float(row["start"])
        end = float(row["end"])
        if not (0 <= start < end <= duration + 0.05 and 1 <= line <= end_line <= len(lines)):
            raise ValueError(f"源码时间轴或行号越界 {rel}:{line}-{end_line}")
        first_line = max(line - 6, 1)
        snippet = "\n".join(text[:360] for text in lines[first_line - 1 : min(end_line, line + 18) + 8])
        external = ""
        if repo_root is not None:
            candidate_ext = repo_root / rel
            if candidate_ext.is_file() and is_plain_path(candidate_ext):
                external = str(candidate_ext.resolve())
        source_obj = Source(
            start=round(start, 3),
            end=round(min(end, duration), 3),
            path=snap_rel,
            externalPath=external,
            line=line,
            endLine=end_line,
            symbol=str(row.get("symbol") or ""),
            sha256=actual_sha,
            snippet=snippet,
            firstLine=first_line,
            verificationBasis="snapshot",
        )
        items.append(source_obj.model_dump())

    items.sort(key=lambda item: item["start"])
    return items, len(cache)


def apply_course_bundle(
    course: CourseManifest,
    base: Path,
    stage: Path,
    raw: dict,
    video_src: Path,
) -> dict:
    """Apply explicit course bundle attachments into stage and mutate raw VideoRecord dict."""
    vid = raw["id"]
    duration = raw["duration"]
    resources: list[dict] = []
    companions: dict[Path, Path] = {}
    image_map: dict[Path, Path] = {}
    snapshot_count = 0

    if course.anchors:
        for anchor in course.anchors:
            if anchor.time >= duration or (anchor.endTime is not None and anchor.endTime > duration + 0.05):
                raise ValueError(f"锚点时间超出视频时长: {anchor.title}")
        raw["anchors"] = [a.model_dump() for a in course.anchors]

    if course.concepts:
        for concept in course.concepts:
            if concept.time >= duration:
                raise ValueError(f"知识点时间超出视频时长: {concept.name}")
        raw["concepts"] = [c.model_dump() for c in course.concepts]

    if course.subtitles:
        tracks: list[list[dict]] = []
        ordered = sorted(course.subtitles.items(), key=lambda pair: not pair[0].lower().startswith("zh"))
        for lang, rel_sub in ordered:
            sub_path = resolve_local(base, rel_sub)
            if sub_path.suffix.lower() not in {".srt", ".vtt"}:
                raise ValueError(f"仅支持 SRT/VTT 字幕 {sub_path}")
            cues = parse_subtitles(read_text_file(sub_path))
            if not cues or any(c["start"] >= duration or c["end"] > duration + 0.5 for c in cues):
                raise ValueError(f"字幕无效或时间越界 {sub_path}")
            tracks.append(align_cues(cues, duration))
            dest = _copy_asset(stage, vid, "subtitles", sub_path, f"{lang}{sub_path.suffix.lower()}")
            companions[sub_path] = dest
            resources.append({"name": dest.name, "file": dest.relative_to(stage).as_posix()})
        raw["cues"] = tracks[0]
        raw["extraCues"] = [cue for track in tracks[1:] for cue in track]

    if course.screenshots:
        _copy_directory(
            resolve_local(base, course.screenshots, directory=True),
            stage,
            vid,
            images=True,
            image_map=image_map,
            resources=resources,
        )

    if course.experiments:
        _copy_directory(
            resolve_local(base, course.experiments, directory=True),
            stage,
            vid,
            images=False,
            image_map=image_map,
            resources=resources,
        )

    if course.sourceMap:
        sources, snapshot_count = _collect_sources(course, base, stage, vid, duration)
        raw["sources"] = sources
        archive_payload = {
            "commit": course.repository.commit if course.repository else "",
            "sources": sources,
        }
        sm_dest = _copy_asset(
            stage,
            vid,
            "source-maps",
            None,
            "source-map.json",
            data=json.dumps(archive_payload, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        resources.append({"name": "source-map.json", "file": sm_dest.relative_to(stage).as_posix()})

    if course.guide:
        guide_src = resolve_local(base, course.guide)
        if guide_src.suffix.lower() not in {".md", ".markdown"}:
            raise ValueError("学习讲义必须为 Markdown 文件")
        body = read_text_file(guide_src)
        if not body.strip():
            raise ValueError("学习讲义不能为空")

        def rewrite_link(match: re.Match) -> str:
            label, raw_url = match.groups()
            url, _, anchor = raw_url.strip("<>").partition("#")
            if not url or re.match(r"^[a-zA-Z][\w+.-]*:", url):
                return match.group(0)
            linked = (guide_src.parent / unquote(url)).absolute()
            try:
                resolved = linked.resolve()
                if resolved == video_src.resolve() or resolved.name == video_src.name:
                    target_ref = "__VIDEO_PATH__"
                elif resolved in companions:
                    target_ref = "../../" + companions[resolved].relative_to(stage).as_posix()
                elif (
                    resolved.suffix.lower() in PICTURES
                    and is_plain_path(linked)
                    and resolved.is_relative_to(base.resolve())
                    and resolved.is_file()
                    and resolved.stat().st_size <= MAX_BUNDLE_FILE_BYTES
                ):
                    if resolved not in image_map:
                        img_dest = _copy_asset(
                            stage, vid, "screenshots", resolved, f"{len(image_map) + 1:03d}-{resolved.name}"
                        )
                        image_map[resolved] = img_dest
                    target_ref = "../../" + image_map[resolved].relative_to(stage).as_posix()
                else:
                    return match.group(0)
                suffix = f"#{anchor}" if anchor else ""
                return f"{label}(<{target_ref}{suffix}>)"
            except (OSError, RuntimeError, ValueError):
                return match.group(0)

        rewritten = _MD_LINK_RE.sub(rewrite_link, body)
        rewritten = rewritten.replace(str(video_src), "__VIDEO_PATH__")
        guide_dest = _copy_asset(stage, vid, "guides", None, "guide.md", data=rewritten.encode("utf-8"))
        guide_rel = guide_dest.relative_to(stage).as_posix()
        raw["guide"] = guide_rel
        resources.insert(0, {"name": "学习讲义", "file": guide_rel})

    deduped = {item["file"]: item for item in resources}
    raw["resources"] = sorted(deduped.values(), key=lambda r: (not r["file"].startswith("guides/"), r["file"]))
    return {"snapshotCount": snapshot_count}
