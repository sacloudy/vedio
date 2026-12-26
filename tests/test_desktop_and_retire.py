"""Desktop private pipe (including update op), navigation inbox, Trash retirement, and kqueue lifecycle."""
from __future__ import annotations

import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import time
from urllib.parse import quote
from urllib.request import urlopen

import pytest

from backend import desktop, mac, navigation, retire
from backend.library import Library
from backend.models import StatePatch
from backend.publish import import_video, publish_course
from conftest import make_course_bundle, make_mp4, mock_media_tools


def test_open_source_verifies_snapshot_before_cursor(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=10.0)
    root = tmp_path / "lib"
    bundle = make_course_bundle(tmp_path / "bundle")
    vid = publish_course(bundle, root)["id"]
    lib = Library(root)
    detail = lib.video(vid)
    src = detail["sources"][0]
    link = "cursor://file" + quote(src["cursorTarget"], safe="/-_.!~*'()") + f":{src['line']}"

    called = []
    monkeypatch.setattr(desktop.subprocess, "run", lambda cmd, **kw: called.append(cmd))
    desktop.open_source(lib, vid, link)
    assert called == [["/usr/bin/open", link]]

    # Tampered URL or tampered snapshot rejected
    with pytest.raises(ValueError):
        desktop.open_source(lib, vid, "cursor://file/etc/passwd:1")
    (root / src["path"]).write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError):
        desktop.open_source(lib, vid, link)


def test_navigation_inbox_ttl_and_validation(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=10.0)
    root = tmp_path / "lib"
    m = tmp_path / "clip.mp4"
    m.write_bytes(b"clip-bytes")
    vid = import_video(m, root)["id"]
    lib = Library(root)

    with pytest.raises(ValueError):
        navigation.enqueue(root, "../escape")
    navigation.enqueue(root, "f" * 16)
    navigation.enqueue(root, vid)
    assert navigation.take_latest(lib) == vid
    assert navigation.take_latest(lib) is None


def test_desktop_trash_receipt_restore_and_update_op(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=20.0)
    root = tmp_path / "lib"
    trash_dir = tmp_path / "mock-trash"
    trash_dir.mkdir()
    monkeypatch.setattr(mac, "move_to_trash", lambda p: p.rename(trash_dir / p.name))

    m1 = tmp_path / "orig.mp4"
    m1.write_bytes(b"orig-v1")
    vid = import_video(m1, root)["id"]
    lib = Library(root)
    lib.update_state(vid, StatePatch(favorite=True, progress=5.0, notes="保留这条笔记"))

    events = []
    monkeypatch.setattr(desktop, "send", lambda **kw: events.append(kw))

    # 1. Confirm + trash
    desktop.handle(lib, {"op": "confirm", "id": vid})
    confirm_evt = events.pop()
    assert confirm_evt["confirm"] == "orig.mp4" and confirm_evt["archived"] is False

    desktop.handle(lib, {"op": "trash", "id": vid, "stamp": confirm_evt["stamp"]})
    assert events.pop()["removed"] == vid
    assert lib.video(vid) is None
    assert (trash_dir / "orig.mp4").is_file()

    # 2. Finder restore + scan revives video and watch state
    (trash_dir / "orig.mp4").rename(root / "videos" / "orig.mp4")
    assert lib.scan()["total"] == 1
    restored = lib.video(vid)
    assert restored is not None and restored["favorite"] is True and restored["notes"] == "保留这条笔记"

    # 3. Desktop op="update" replaces video and pushes watch + reload event
    m2 = tmp_path / "orig_v2.mp4"
    m2.write_bytes(b"orig-v2")
    desktop.handle(lib, {"op": "update", "id": vid, "path": str(m2)})
    final_evt = events[-1]
    assert final_evt["reload"] is True and final_evt["watch"] != vid
    new_vid = final_evt["watch"]
    assert lib.video(new_vid)["favorite"] is True
    assert "保留这条笔记" in lib.video(new_vid)["notes"]


def test_archived_course_trash_and_finder_restore(tmp_path: Path, monkeypatch):
    mock_media_tools(monkeypatch, duration=20.0)
    root = tmp_path / "lib"
    trash_dir = tmp_path / "mock-trash"
    trash_dir.mkdir()
    monkeypatch.setattr(mac, "move_to_trash", lambda p: p.rename(trash_dir / p.name))

    b1 = make_course_bundle(tmp_path / "b1", course_id="demo-zh", version=1, video_bytes=b"course-v1")
    v1 = publish_course(b1, root)["id"]
    b2 = make_course_bundle(tmp_path / "b2", course_id="demo-zh", version=2, video_bytes=b"course-v2")
    v2 = publish_course(b2, root)["id"]

    lib = Library(root)
    archived_path = lib.asset(v1, "stream")
    assert archived_path is not None and archived_path.parent == root / "courses/demo-zh/history/v1"

    from backend.config import file_stamp
    retire.trash(lib, v1, file_stamp(archived_path))
    assert lib.video(v1) is None and lib.video(v2) is not None

    # Finder restores archived movie back to history/v1 -> scan() revives archive
    (trash_dir / archived_path.name).rename(archived_path)
    lib.scan()
    restored = lib.video(v1)
    assert restored is not None and restored["archived"] is True and restored["available"] is True



def _wait_event(proc, key: str):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if select.select([proc.stdout], [], [], 0.25)[0]:
            line = proc.stdout.readline()
            assert line, "sidecar exited early"
            event = json.loads(line)
            assert not event.get("error"), event
            if key in event:
                return event
    pytest.fail(f"timed out waiting for {key}")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS kqueue and private pipe")
def test_desktop_sidecar_port_conflict_import_and_kqueue_rename(tmp_path: Path):
    root = tmp_path / "library"
    movie = make_mp4(tmp_path / "hello.mp4", color="green", duration=1.0)
    movie.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:00,900\n桌面端字幕\n", encoding="utf-8")

    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        busy_port = blocker.getsockname()[1]

        proc = subprocess.Popen(
            [sys.executable, "-m", "backend.desktop"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
            env={**os.environ, "VEDIO_PORT": str(busy_port), "VEDIO_HOME": str(root)},
        )
        try:
            hello = _wait_event(proc, "port")
            assert hello["port"] != busy_port and hello["pid"] == proc.pid
            base = f"http://127.0.0.1:{hello['port']}"
            proc.stdin.write(b'{"op":"ready"}\n')
            proc.stdin.write((json.dumps({"op": "import", "paths": [str(movie)]}) + "\n").encode())
            assert _wait_event(proc, "message")["busy"]
            assert "新增 1" in _wait_event(proc, "message")["message"]

            rows = json.load(urlopen(base + "/api/videos", timeout=5))
            assert len(rows) == 1 and rows[0]["cueCount"] == 1
            vid = rows[0]["id"]

            navigation.enqueue(root, vid)
            assert _wait_event(proc, "watch")["watch"] == vid

            # kqueue detects rename in videos/ without periodic timer
            (root / rows[0]["file"]).rename(root / "videos" / "renamed.mp4")
            deadline = time.monotonic() + 6
            while json.load(urlopen(base + "/api/videos", timeout=5))[0]["file"] != "videos/renamed.mp4":
                assert time.monotonic() < deadline
                time.sleep(0.15)
        finally:
            proc.stdin.close()
            proc.wait(timeout=6)
        assert proc.returncode == 0
