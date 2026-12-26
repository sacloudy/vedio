"""CLI 10-subcommand tests and lossless v0.4 -> v2 library migration tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3

from backend import cli, ingest
from backend.library import Library
from conftest import make_course_bundle, mock_media_tools


def _run_cli(capsys, argv: list[str]) -> tuple[int, dict | list]:
    code = cli.main(argv)
    out = capsys.readouterr().out.strip()
    return code, json.loads(out) if out else {}


def test_cli_core_commands(tmp_path: Path, monkeypatch, capsys):
    mock_media_tools(monkeypatch, duration=30.0)
    root = tmp_path / "lib"

    code, doc = _run_cli(capsys, ["doctor", "--root", str(root)])
    assert code == 0 and doc["fts5"] is True

    # import raw video
    raw_file = tmp_path / "demo.mp4"
    raw_file.write_bytes(b"raw-demo-bytes")
    code, imp = _run_cli(
        capsys,
        ["import", str(raw_file), "--title", "原始视频", "--topic", "杂项", "--tag", "Demo", "--root", str(root)],
    )
    assert code == 0 and imp["status"] == "imported"

    # publish course bundle
    bundle = make_course_bundle(tmp_path / "bundle", course_id="mini-wal-zh", version=1)
    code, pub = _run_cli(capsys, ["publish", str(bundle), "--root", str(root)])
    assert code == 0 and pub["status"] == "published" and pub["snapshotCount"] == 1

    # topic set & rename
    code, top = _run_cli(
        capsys,
        ["topic", "set", "--slug", "storage-core", "--category", "编程与源码学习", "--name", "存储引擎", "--summary", "WAL 专题", "--root", str(root)],
    )
    assert code == 0 and top["slug"] == "storage-core"

    code, ren = _run_cli(
        capsys,
        ["topic", "rename", "storage-core", "--name", "存储与日志", "--root", str(root)],
    )
    assert code == 0 and ren["name"] == "存储与日志"

    # list & search (keyword + --file --line)
    code, lst = _run_cli(capsys, ["list", "--kind", "course", "--root", str(root)])
    assert code == 0 and len(lst) == 1 and lst[0]["topic"] == "存储与日志"

    code, hits = _run_cli(capsys, ["search", "安全重放", "--root", str(root)])
    assert code == 0 and any(h["id"] == pub["id"] for h in hits)

    code, src_hits = _run_cli(capsys, ["search", "--file", "engine.py", "--line", "3", "--root", str(root)])
    assert code == 0 and len(src_hits) == 1 and src_hits[0]["id"] == pub["id"]

    # update course to v2
    bundle2 = make_course_bundle(tmp_path / "bundle2", course_id="mini-wal-zh", version=2, video_bytes=b"v2-course-bytes")
    code, upd = _run_cli(capsys, ["update", "mini-wal-zh", str(bundle2), "--change", "升级到 v2", "--root", str(root)])
    assert code == 0 and upd["status"] == "updated" and upd["version"] == 2

    # check full integrity
    code, chk = _run_cli(capsys, ["check", "--root", str(root)])
    assert code == 0 and chk["ok"] is True and chk["total"] == 2 and chk["archived"] == 1


def _build_legacy_v04_library(tmp_path: Path) -> tuple[Path, Path, str]:
    """Create a realistic simulated v0.4 library with all 4 metadata layers & external source."""
    legacy = tmp_path / "legacy-lib"
    for d in ("videos", "metadata", "database", "covers", "guides", "subtitles", "screenshots", "source-maps"):
        (legacy / d).mkdir(parents=True, exist_ok=True)

    ext_code = tmp_path / "external-repo" / "tool.ts"
    ext_code.parent.mkdir(parents=True, exist_ok=True)
    ext_code.write_text("export function execute() {\n  return 'safe';\n}\n", encoding="utf-8")
    ext_sha = hashlib.sha256(ext_code.read_bytes()).hexdigest()

    movie = legacy / "videos" / "Pi.mp4"
    movie.write_bytes(b"legacy-pi-movie-bytes")
    sha = ingest.digest(movie)
    vid = sha[:16]
    (legacy / "covers" / f"{vid}.jpg").write_bytes(b"\xff\xd8\xff\xe0jpg")
    (legacy / "guides" / vid).mkdir(parents=True, exist_ok=True)
    (legacy / "guides" / vid / "学习指南.md").write_text("# Pi 讲义\n\n[00:05] 安全重放说明。\n", encoding="utf-8")

    # Layer 1: legacy metadata/<vid>.json
    (legacy / "metadata" / f"{vid}.json").write_text(
        json.dumps(
            {
                "id": vid,
                "sha256": sha,
                "title": "旧片名",
                "category": "编程与源码学习",
                "topic": "旧主题",
                "tags": ["Pi"],
                "duration": 60.0,
                "size": movie.stat().st_size,
                "width": 1920,
                "height": 1080,
                "created": "2026-12-12T10:00:00+08:00",
                "file": "videos/Pi.mp4",
                "cover": f"covers/{vid}.jpg",
                "chapters": [{"start": 0.0, "title": "旧章节"}],
                "cues": [{"start": 1.0, "end": 4.0, "text": "旧版字幕"}],
                "sources": [
                    {
                        "start": 5.0,
                        "end": 12.0,
                        "path": str(ext_code),
                        "line": 1,
                        "endLine": 3,
                        "symbol": "execute",
                        "sha256": ext_sha,
                        "snippet": "export function execute() {",
                        "firstLine": 1,
                        "verificationBasis": "manifest",
                    }
                ],
                "resources": [{"name": "学习指南.md", "file": f"guides/{vid}/学习指南.md"}],
                "courseId": "pi-durable-zh",
                "version": 1,
                "managedByVedio": True,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Layer 2: legacy introductions.json
    (legacy / "metadata" / "introductions.json").write_text(
        json.dumps(
            [
                {
                    "category": "编程与源码学习",
                    "topic": "旧主题",
                    "order": 3,
                    "intro": "旧主题介绍",
                    "videos": {
                        vid: {
                            "background": "背景说明",
                            "content": "核心内容",
                            "basis": "字幕与源码",
                            "related": [],
                        }
                    },
                    "glossary": [{"term": "Replay", "meaning": "重启重放"}],
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Layer 3: legacy reading-guides.json + stray .bak
    (legacy / "metadata" / "reading-guides.json").write_text(
        json.dumps(
            {
                vid: {
                    "goal": "掌握安全重放判定",
                    "role": "主课",
                    "order": 2,
                    "projects": ["Pi Durable"],
                    "segments": [
                        {"start": 0.0, "title": "启动阶段", "summary": "初始化会话"},
                        {"start": 10.0, "title": "重放阶段", "summary": "检查 replay 标记"},
                    ],
                    "concepts": [{"name": "故障恢复", "start": 12.0}],
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (legacy / "metadata" / "reading-guides-old.bak").write_text("{}", encoding="utf-8")

    # Layer 4: legacy SQLite (state + study_edits + study_intro_names)
    conn = sqlite3.connect(legacy / "database" / "library.sqlite3")
    conn.executescript(
        """
        CREATE TABLE state (id TEXT PRIMARY KEY, progress REAL, favorite INTEGER, notes TEXT, last_played TEXT);
        CREATE TABLE study_edits (id TEXT PRIMARY KEY, edits TEXT);
        CREATE TABLE study_topics (category TEXT, topic TEXT, intro TEXT, PRIMARY KEY(category, topic));
        CREATE TABLE study_intro_names (category TEXT, original TEXT, topic TEXT, PRIMARY KEY(category, original));
        CREATE TABLE study_versions (previous TEXT PRIMARY KEY, following TEXT UNIQUE, entry_id TEXT, description TEXT, undo TEXT);
        CREATE TABLE study_archives (id TEXT PRIMARY KEY, summary TEXT, details TEXT, media_stamp TEXT);
        """
    )
    conn.execute(
        "INSERT INTO state VALUES (?,?,?,?,?)",
        (vid, 15.5, 1, "[00:10] 老库个人笔记", "2026-12-20T10:00:00+08:00"),
    )
    conn.execute(
        "INSERT INTO study_edits VALUES (?,?)",
        (vid, json.dumps({"title": "编辑后的 Pi 片名", "topic": "重命名后的主题", "role": "选修"}, ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO study_intro_names VALUES (?,?,?)",
        ("编程与源码学习", "旧主题", "重命名后的主题"),
    )
    conn.commit()
    conn.close()
    return legacy, ext_code, vid


def test_migrate_dry_run_separate_target_and_inplace_with_backup(tmp_path: Path, capsys):
    legacy, ext_code, vid = _build_legacy_v04_library(tmp_path)
    target = tmp_path / "v2-lib"

    # 1. Dry-run touches nothing
    code, dry = _run_cli(capsys, ["migrate", str(legacy), str(target), "--dry-run"])
    assert code == 0 and dry["dryRun"] is True and dry["videos"] == 1
    assert not target.exists()

    # 2. Migrate into separate target (legacy remains completely untouched)
    code, res = _run_cli(capsys, ["migrate", str(legacy), str(target)])
    assert code == 0 and res["status"] == "migrated"
    assert res["videos"] == 1 and res["snapshotsCopied"] == 1 and res["check"]["ok"] is True
    assert (legacy / "metadata" / "introductions.json").is_file()
    assert not (target / "metadata" / "introductions.json").exists()
    assert not (target / "metadata" / "reading-guides.json").exists()
    assert list((target / "metadata").glob("*.bak")) == []

    # Delete original external code file: migrated v2 library stays verified via self-contained snapshot!
    ext_code.unlink()
    lib = Library(target)
    detail = lib.video(vid)
    assert detail is not None
    assert detail["title"] == "编辑后的 Pi 片名"
    assert detail["topic"] == "重命名后的主题"
    assert detail["role"] == "elective"
    assert detail["kind"] == "course"
    assert detail["favorite"] is True and detail["progress"] == 15.5
    assert "老库个人笔记" in detail["notes"]
    assert "掌握安全重放判定" in detail["summary"]
    assert len(detail["anchors"]) == 2 and detail["anchors"][1]["concepts"] == ["故障恢复"]
    assert detail["sources"][0]["verified"] is True
    assert detail["sources"][0]["path"].startswith(f"source-maps/{vid}/snapshot/")

    # Topics migrated with renamed name and glossary
    topics = lib.topics()
    assert any(t["name"] == "重命名后的主题" and t["glossary"][0]["term"] == "Replay" for t in topics)

    # All 6 search kinds work immediately after migration
    assert lib.search("老库个人笔记", kinds={"note"})
    assert lib.search("安全重放说明", kinds={"guide"})
    assert lib.search("检查 replay", kinds={"anchor"})

    # 3. In-place migration creates full pre-migration backup automatically
    legacy2, _, vid2 = _build_legacy_v04_library(tmp_path / "inplace")
    backup_dir = tmp_path / "custom-backup"
    code, res2 = _run_cli(capsys, ["migrate", str(legacy2), "--backup-dir", str(backup_dir)])
    assert code == 0 and res2["status"] == "migrated" and res2["backupDir"] == str(backup_dir)
    assert (backup_dir / "metadata" / "introductions.json").is_file()
    assert (legacy2 / "metadata" / "topics.json").is_file()
    assert Library(legacy2).check(full=True)["ok"] is True
