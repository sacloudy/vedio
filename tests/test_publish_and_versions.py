"""Course publishing, self-contained source snapshots, version updates, conservative migration, and undo."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from backend.library import Library
from backend.models import Anchor, AnchorsPut, StatePatch, VedioError
from backend.publish import import_video, publish_course, update_video
from conftest import make_course_bundle, mock_media_tools


def test_course_publish_snapshots_are_self_contained_and_prefer_configured_repo(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=10.0)
    root = tmp_path / "lib"
    repo = tmp_path / "ext_repo"
    bundle = make_course_bundle(tmp_path / "bundle", repo_root=repo)

    receipt = publish_course(bundle, root)
    assert receipt["status"] == "published" and receipt["snapshotCount"] == 1
    vid = receipt["id"]

    # Delete original bundle completely: snapshot inside library stays verified!
    shutil.rmtree(bundle)
    lib = Library(root)
    detail = lib.video(vid)
    assert detail is not None
    src = detail["sources"][0]
    assert src["path"].startswith(f"source-maps/{vid}/snapshot/")
    assert src["verified"] is True
    assert src["cursorTarget"] == str(root / src["path"])

    # When VEDIO_SOURCE_ROOTS includes external repo and SHA matches, cursorTarget prefers external repo
    monkeypatch.setenv("VEDIO_SOURCE_ROOTS", str(repo))
    detail_ext = lib.video(vid)
    assert detail_ext["sources"][0]["verified"] is True
    assert detail_ext["sources"][0]["cursorTarget"] == str((repo / "engine.py").resolve())

    # If external repo changes, verification STILL succeeds using library snapshot!
    (repo / "engine.py").write_text("# modified locally\n", encoding="utf-8")
    detail_fallback = lib.video(vid)
    assert detail_fallback["sources"][0]["verified"] is True
    assert detail_fallback["sources"][0]["cursorTarget"] == str(root / src["path"])

    assert lib.check(full=True)["ok"] is True


def test_managed_course_update_archives_old_edition_and_remaps_notes_and_progress(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=100.0)
    root = tmp_path / "lib"

    b1 = make_course_bundle(tmp_path / "b1", course_id="wal-zh", version=1, video_bytes=b"v1 bytes")
    r1 = publish_course(b1, root)
    v1_id = r1["id"]

    lib = Library(root)
    # Anchors in v1: 0.0 写入路径, 1.0 恢复路径
    lib.put_anchors(
        v1_id,
        AnchorsPut(
            anchors=[
                Anchor(time=0.0, title="写入路径", note="v1"),
                Anchor(time=20.0, title="恢复路径", note="v1"),
                Anchor(time=60.0, title="仅旧版章节", note="v1"),
            ]
        ),
    )
    lib.update_state(
        v1_id,
        StatePatch(
            progress=25.0,
            favorite=True,
            notes="[00:25] 恢复偏移5秒\n[01:05] 旧章笔记",
        ),
    )

    # Publish v2 via update_video: 恢复路径 shifted from 20s -> 40s
    b2 = make_course_bundle(tmp_path / "b2", course_id="wal-zh", version=2, video_bytes=b"v2 bytes")
    # Update anchors in b2's course.json
    import json
    c2_path = b2 / "course.json"
    c2 = json.loads(c2_path.read_text())
    c2["anchors"] = [
        {"time": 0.0, "title": "写入路径", "note": "v2", "concepts": []},
        {"time": 40.0, "title": "恢复路径", "note": "v2", "concepts": []},
    ]
    c2_path.write_text(json.dumps(c2, ensure_ascii=False))

    upd = update_video("wal-zh", b2, root, change="重构恢复实验")
    assert upd["status"] == "updated" and upd["version"] == 2
    v2_id = upd["id"]

    # v1 is archived and still playable/viewable via video(v1_id)
    v1_detail = lib.video(v1_id)
    assert v1_detail is not None and v1_detail["archived"] is True and v1_detail["available"] is True
    assert lib.asset(v1_id, "stream").parent == root / "courses/wal-zh/history/v1"

    # v2 inherited favorite, progress mapped 25s -> 45s, note mapped [00:25]->[00:45], unmappable -> [v1 01:05]
    v2_detail = lib.video(v2_id)
    assert v2_detail["favorite"] is True
    assert v2_detail["progress"] == 45.0
    assert "[00:45] 恢复偏移5秒" in v2_detail["notes"]
    assert "[v1 01:05] 旧章笔记" in v2_detail["notes"]
    assert len(v2_detail["versions"]) == 2
    assert v2_detail["versions"][0]["id"] == v1_id and v2_detail["versions"][1]["current"] is True

    # Managed version link cannot be manually undone
    with pytest.raises(VedioError):
        lib.undo_version(v1_id, v2_id)


def test_raw_video_update_inherits_guide_and_supports_field_level_undo(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=60.0)
    root = tmp_path / "lib"

    m1 = tmp_path / "demo_v1.mp4"
    m1.write_bytes(b"demo-v1")
    r1 = import_video(m1, root, title="手写解释器", category="编程与源码学习", topic="编译原理")
    v1 = r1["id"]

    lib = Library(root)
    lib.put_anchors(v1, AnchorsPut(anchors=[Anchor(time=0.0, title="词法分析"), Anchor(time=15.0, title="语法树")]))
    lib.put_guide(v1, "# 手写解释器讲义\n\n[00:15] AST 构建细节。")
    lib.update_state(v1, StatePatch(favorite=True, notes="[00:18] 记一下优先级"))

    m2 = tmp_path / "demo_v2.mp4"
    m2.write_bytes(b"demo-v2")
    upd = update_video(v1, m2, root, change="补录递归下降")
    v2 = upd["id"]
    assert upd["status"] == "updated"

    # Old video marked archive, new video inherited guide + favorite + notes
    assert lib.video(v1)["role"] == "archive"
    v2_detail = lib.video(v2)
    assert v2_detail["favorite"] is True
    assert v2_detail["hasGuide"] is True
    assert "AST 构建细节" in lib.get_guide(v2)["content"]
    assert "记一下优先级" in v2_detail["notes"]

    # Edit notes on v2 after linking, then undo: edited notes stay, unedited favorite reverts
    lib.update_state(v2, StatePatch(notes="新版新增的独立笔记"))
    lib.undo_version(v1, v2)
    assert lib.video(v1)["role"] == "core"
    v2_after = lib.video(v2)
    assert v2_after["notes"] == "新版新增的独立笔记"
    assert v2_after["favorite"] is False
