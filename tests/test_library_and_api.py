"""REST API, Layer 1 direct edits (meta/anchors/guide), 6-kind FTS5 search, and security boundary tests."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from backend.library import Library
from backend.publish import import_video, publish_course
from backend.server import create_app
from conftest import make_course_bundle, mock_media_tools

HEADERS = {"Host": "127.0.0.1:4319", "Origin": "http://127.0.0.1:4319", "Content-Type": "application/json"}


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=120.0)
    root = tmp_path / "lib"

    # Import 1 raw video
    raw_src = tmp_path / "raw_talk.mp4"
    raw_src.write_bytes(b"raw video payload")
    raw_res = import_video(raw_src, root)

    # Publish 1 course bundle
    bundle = make_course_bundle(tmp_path / "bundle", video_bytes=b"course video payload")
    course_res = publish_course(bundle, root)

    app = create_app(root, interval=0, dist=tmp_path / "no-dist")
    with TestClient(app, base_url="http://127.0.0.1:4319") as client:
        yield client, root, raw_res["id"], course_res["id"]


def test_sqlite_schema_has_no_legacy_study_overlay_tables(env):
    _, root, _, _ = env
    conn = sqlite3.connect(root / "database/library.sqlite3")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    conn.close()
    assert {"videos", "state", "versions", "archives", "study_media", "lookup"}.issubset(tables)
    assert "study_edits" not in tables
    assert "study_topics" not in tables
    assert "study_intro_names" not in tables


def test_health_management_rescan_and_security_headers(env):
    client, _, _, course_id = env
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["app"] == "Vedio"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cross-origin-resource-policy"] == "same-origin"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]

    # OpenAPI / Swagger disabled
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    # Cross-origin and DNS rebinding blocked
    assert client.get("/api/videos", headers={"Host": "evil.example"}).status_code == 403
    assert client.get("/api/videos", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert (
        client.post(
            "/api/rescan",
            content="{}",
            headers={"Host": "127.0.0.1:4319", "Content-Type": "text/plain"},
        ).status_code
        == 403
    )

    # Management & rescan
    mgmt = client.get("/api/management").json()
    assert mgmt["total"] == 2 and mgmt["missing"] == 0 and mgmt["archivedCount"] == 0
    rescan = client.post("/api/rescan", json={}, headers=HEADERS).json()
    assert rescan["total"] == 2

    # Resources enforce CSP sandbox
    detail = client.get(f"/api/videos/{course_id}").json()
    guide_res = client.get(detail["resources"][0]["url"])
    assert guide_res.status_code == 200
    assert "sandbox; default-src 'none'" in guide_res.headers["content-security-policy"]


def test_raw_video_inline_meta_anchors_guide_and_six_kind_search(env):
    client, root, raw_id, course_id = env

    # 1. PATCH /api/videos/{vid}/meta writes directly to metadata/<id>.json
    r = client.patch(
        f"/api/videos/{raw_id}/meta",
        json={
            "title": "自录 Raft 共识笔记",
            "category": "编程与源码学习",
            "topic": "分布式一致性",
            "tags": ["Raft", "共识"],
            "summary": "记录心跳超时与选举任期切换",
        },
        headers=HEADERS,
    )
    assert r.status_code == 200
    assert r.json()["title"] == "自录 Raft 共识笔记"
    on_disk = json.loads((root / "metadata" / f"{raw_id}.json").read_text())
    assert on_disk["title"] == "自录 Raft 共识笔记" and on_disk["topic"] == "分布式一致性"

    # 2. PUT /api/videos/{vid}/anchors writes directly to metadata/<id>.json and updates FTS5
    r = client.put(
        f"/api/videos/{raw_id}/anchors",
        json={
            "anchors": [
                {"time": 10.0, "title": "领导者选举", "note": "随机超时避免选票分裂", "concepts": ["Raft选举"]},
                {"time": 45.5, "endTime": 80.0, "title": "日志复制", "note": "多数派提交", "concepts": []},
            ]
        },
        headers=HEADERS,
    )
    assert r.status_code == 200 and len(r.json()["anchors"]) == 2
    assert len(json.loads((root / "metadata" / f"{raw_id}.json").read_text())["anchors"]) == 2

    # 3. GET/PUT /api/videos/{vid}/guide creates guide.md from scratch for a raw video
    g0 = client.get(f"/api/videos/{raw_id}/guide").json()
    assert g0["exists"] is False
    g1 = client.put(
        f"/api/videos/{raw_id}/guide",
        json={"content": "# Raft 速记\n\n[00:45] 多数派确认后推进 commitIndex。\n"},
        headers=HEADERS,
    )
    assert g1.status_code == 200 and g1.json()["path"] == f"guides/{raw_id}/guide.md"
    assert (root / "guides" / raw_id / "guide.md").is_file()
    assert client.get(f"/api/videos/{raw_id}/guide").json()["exists"] is True

    # 4. PATCH /api/videos/{vid} updates notes & immediately indexes kind='note'
    st = client.patch(
        f"/api/videos/{raw_id}",
        json={"progress": 46.0, "favorite": True, "notes": "[00:10] 关键点：脑裂防护机制"},
        headers=HEADERS,
    )
    assert st.status_code == 200 and st.json()["favorite"] is True and st.json()["hasNote"] is True

    # 5. Verify all 6 FTS5 lookup kinds + 2-char CJK instr fallback
    # video
    hits_video = client.get("/api/search", params={"q": "选举任期", "kind": "video"}).json()
    assert any(h["id"] == raw_id and h["kind"] == "video" for h in hits_video)
    # anchor
    hits_anchor = client.get("/api/search", params={"q": "选票分裂", "kind": "anchor"}).json()
    assert any(h["id"] == raw_id and h["kind"] == "anchor" and h["start"] == 10.0 for h in hits_anchor)
    # guide (with timestamp extracted from [00:45])
    hits_guide = client.get("/api/search", params={"q": "commitIndex", "kind": "guide"}).json()
    assert any(h["id"] == raw_id and h["kind"] == "guide" and h["start"] == 45.0 for h in hits_guide)
    # note (with timestamp extracted from [00:10])
    hits_note = client.get("/api/search", params={"q": "脑裂防护", "kind": "note"}).json()
    assert any(h["id"] == raw_id and h["kind"] == "note" and h["start"] == 10.0 for h in hits_note)
    # subtitle (from published course)
    hits_sub = client.get("/api/search", params={"q": "安全重放", "kind": "subtitle"}).json()
    assert any(h["id"] == course_id and h["kind"] == "subtitle" for h in hits_sub)
    # source (from published course)
    hits_src = client.get("/api/search", params={"q": "write_record", "kind": "source"}).json()
    assert any(h["id"] == course_id and h["kind"] == "source" for h in hits_src)
    # 2-char CJK fallback (instr)
    hits_short = client.get("/api/search", params={"q": "脑裂"}).json()
    assert any(h["id"] == raw_id and h["kind"] == "note" for h in hits_short)
    # Multi-token mixed CJK (2-char) + ASCII (>=3-char) AND search
    hits_wal_cjk = client.get("/api/search", params={"q": "WAL 恢复"}).json()
    assert any(h["id"] == course_id and h["kind"] == "video" for h in hits_wal_cjk)
    hits_multi_src = client.get("/api/search", params={"q": "write_record append"}).json()
    assert any(h["id"] == course_id and h["kind"] == "source" for h in hits_multi_src)
    hits_multi_note = client.get("/api/search", params={"q": "脑裂 关键点"}).json()
    assert any(h["id"] == raw_id and h["kind"] == "note" for h in hits_multi_note)
    # Unmatched second token must return empty (strict AND)
    assert client.get("/api/search", params={"q": "WAL 不存在的词"}).json() == []


def test_topic_crud_and_rename_synchronizes_videos_and_search(env):
    client, root, raw_id, _ = env
    client.patch(
        f"/api/videos/{raw_id}/meta",
        json={"category": "编程与源码学习", "topic": "旧主题名"},
        headers=HEADERS,
    )
    created = client.post(
        "/api/topics",
        json={
            "slug": "consensus-lab",
            "category": "编程与源码学习",
            "name": "旧主题名",
            "summary": "分布式算法专题",
            "order": 2,
        },
        headers=HEADERS,
    )
    assert created.status_code == 200 and created.json()["videoCount"] == 1

    # Duplicate name in same category -> 409
    dup = client.post(
        "/api/topics",
        json={"category": "编程与源码学习", "name": "旧主题名"},
        headers=HEADERS,
    )
    assert dup.status_code == 409

    # Rename via PATCH /api/topics/{slug} updates metadata/<id>.json + SQLite + FTS5
    renamed = client.patch(
        "/api/topics/consensus-lab",
        json={"name": "新共识专题", "summary": "更新后的专题介绍"},
        headers=HEADERS,
    )
    assert renamed.status_code == 200 and renamed.json()["name"] == "新共识专题"
    assert json.loads((root / "metadata" / f"{raw_id}.json").read_text())["topic"] == "新共识专题"
    assert any(h["id"] == raw_id for h in client.get("/api/search", params={"q": "新共识专题"}).json())


def test_stream_range_cover_guide_images_and_versions_api(env, tmp_path: Path):
    client, root, raw_id, course_id = env

    # Range stream & cover
    stream_res = client.get(f"/api/videos/{course_id}/stream", headers={"Range": "bytes=0-5"})
    assert stream_res.status_code == 206 and len(stream_res.content) == 6
    assert client.get(f"/api/videos/{course_id}/cover").status_code == 200

    # Guide image confined to video's own screenshots/
    assert client.get(f"/api/videos/{course_id}/resources/0/images/001-diagram.png").status_code == 200
    assert client.get(f"/api/videos/{course_id}/resources/0/images/..%2F..%2Fsecret.png").status_code == 404
    assert client.get(f"/api/videos/{course_id}/resources/0/images/../../secret.png").status_code in (404, 422)
    assert client.get(f"/api/videos/{course_id}/resources/0/images/missing.png").status_code == 404

    # Invalid anchor ordering / out-of-bounds rejected with 422
    bad_anchor = client.put(
        f"/api/videos/{raw_id}/anchors",
        json={"anchors": [{"time": 50.0, "title": "后"}, {"time": 10.0, "title": "前"}]},
        headers=HEADERS,
    )
    assert bad_anchor.status_code == 422

    # Link & undo via HTTP API + self-link 409 rejection
    m2 = tmp_path / "raw_v2.mp4"
    m2.write_bytes(b"raw v2 bytes")
    v2_id = import_video(m2, root)["id"]
    client.post("/api/rescan", json={}, headers=HEADERS)

    assert client.post("/api/versions/link", json={"previous": raw_id, "next": raw_id}, headers=HEADERS).status_code == 409
    linked = client.post("/api/versions/link", json={"previous": raw_id, "next": v2_id, "change": "HTTP关联"}, headers=HEADERS)
    assert linked.status_code == 200 and linked.json()["ok"] is True
    assert client.get(f"/api/videos/{v2_id}").json()["previousId"] == raw_id

    undone = client.post("/api/versions/undo", json={"previous": raw_id, "next": v2_id}, headers=HEADERS)
    assert undone.status_code == 200 and undone.json()["ok"] is True
    assert client.get(f"/api/videos/{v2_id}").json()["previousId"] == ""


def test_cache_control_headers_for_html_api_and_hashed_assets(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=30.0)
    root = tmp_path / "lib"
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>Vedio v2</title>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log('v2');", encoding="utf-8")

    app = create_app(root, interval=0, dist=dist)
    with TestClient(app, base_url="http://127.0.0.1:4319") as client:
        r_root = client.get("/")
        assert r_root.status_code == 200
        assert r_root.headers["cache-control"] == "no-store"

        r_index = client.get("/index.html")
        assert r_index.status_code == 200
        assert r_index.headers["cache-control"] == "no-store"

        r_api = client.get("/api/videos")
        assert r_api.status_code == 200
        assert r_api.headers["cache-control"] == "no-store"

        r_asset = client.get("/assets/index-abc123.js")
        assert r_asset.status_code == 200
        assert r_asset.headers["cache-control"] == "public, max-age=31536000, immutable"

        r_missing_asset = client.get("/assets/missing.js")
        assert r_missing_asset.status_code == 404
        assert r_missing_asset.headers["cache-control"] == "no-store"


