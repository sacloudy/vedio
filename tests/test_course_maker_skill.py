"""End-to-end tests for the portable skills/vedio-course-maker engine and Vedio v2 publishing."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from backend.library import Library
from backend.publish import publish_course

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_SCRIPTS = REPO_ROOT / "skills/vedio-course-maker/scripts"
if str(SKILL_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SKILL_SCRIPTS))

import cli as skill_cli  # noqa: E402
from validate_lesson import validate_lesson  # noqa: E402


def _make_sample_mp4(dest: Path, duration: int = 6) -> None:
    half = max(1, duration // 2)
    fc = (
        f"color=c=0x102030:s=1280x720:r=15:d={half},"
        "drawbox=x=120:y=160:w=420:h=240:color=0x18a88b@0.9:t=fill[v0];"
        f"color=c=0x261830:s=1280x720:r=15:d={duration - half},"
        "drawbox=x=640:y=200:w=420:h=240:color=0xe6c978@0.9:t=fill[v1];"
        "[v0][v1]concat=n=2:v=1:a=0,format=yuv420p[v];"
        f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=duration={duration}[a]"
    )
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-filter_complex", fc,
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "64k",
            str(dest),
        ],
        check=True,
    )


def test_extract_video_with_sidecar_and_without_subtitles(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    video = tmp_path / "talk.mp4"
    _make_sample_mp4(video, duration=6)

    # Case 1: Sidecar SRT present
    srt = tmp_path / "talk.zh.srt"
    srt.write_text(
        "1\n00:00:00,200 --> 00:00:02,800\n先写入预写日志再修改内存。\n\n"
        "2\n00:00:03,100 --> 00:00:05,800\n崩溃重启时用校验和忽略损坏尾帧。\n",
        encoding="utf-8",
    )
    out_with_sub = tmp_path / "analysis_sub"
    rc = skill_cli.main(["extract-video", str(video), "--out", str(out_with_sub), "--interval", "2"])
    assert rc == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["ok"] is True
    assert manifest["transcript"]["source"] == "sidecar"
    assert manifest["transcript"]["cueCount"] == 2
    assert (out_with_sub / "analysis-manifest.json").is_file()
    assert (out_with_sub / "contact-sheet.jpg").is_file()
    assert len(manifest["keyframes"]) >= 1
    assert all((out_with_sub / kf["file"]).is_file() for kf in manifest["keyframes"])

    # Case 2: No subtitles -> exports 16kHz audio.wav without uploading anywhere
    srt.unlink()
    out_no_sub = tmp_path / "analysis_nosub"
    rc2 = skill_cli.main(["extract-video", str(video), "--out", str(out_no_sub), "--asr", "none", "--interval", "2"])
    assert rc2 == 0
    manifest2 = json.loads(capsys.readouterr().out)
    assert manifest2["transcript"]["source"] == "skipped"
    assert manifest2["transcript"]["cueCount"] == 0
    assert manifest2["transcript"]["audioFile"] == "audio.wav"
    assert (out_no_sub / "audio.wav").is_file()
    assert (out_no_sub / "contact-sheet.jpg").is_file()


def test_dual_mode_course_maker_e2e_render_qa_bundle_and_vedio_publish(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    monkeypatch.setenv("VEDIO_X264_PRESET", "ultrafast")
    work = tmp_path / "course_work"
    src_dir = work / "source"
    src_dir.mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "examples/sample-course/source/engine.py", src_dir / "engine.py")

    lesson = {
        "courseId": "mini-wal-dual-demo-zh",
        "version": 1,
        "title": "Mini WAL 双模式代码讲解示例",
        "category": "编程与源码学习",
        "topic": "存储引擎与持久化",
        "series": "Mini WAL",
        "versionLabel": "v1.0",
        "goal": "结合真实源码与示意伪码验证固定风格渲染与 Vedio v2 入库闭环。",
        "tags": ["WAL", "Storage", "Python"],
        "role": "core",
        "order": 1,
        "projects": ["Mini WAL Engine"],
        "repo": "source",
        "fps": 10,
        "chapters": [
            {
                "name": "章节介绍",
                "nav": "导览",
                "summary": "先看 WAL 顺序追加与 fsync 落盘路径。",
                "concepts": ["预写日志"],
                "question": "为什么必须先 fsync 再改 MemTable？",
                "answer": "避免崩溃后丢失已向调用方确认成功的写入。",
                "scenes": [
                    {
                        "title": "写入落盘三步流",
                        "kind": "flow",
                        "takeaway": "日志刷盘成功后才更新内存状态。",
                        "visual": ["编码帧", "写盘同步", "改内存"],
                        "beats": [
                            ["先为载荷计算 CRC32 并组装日志帧。", "编码帧", "拼装序号与校验和"],
                            ["追加到日志文件并执行 os.fsync。", "写盘同步", "确保持久化不丢数"],
                            ["落盘完成后才更新内存 MemTable。", "改内存", "保持内存与日志一致"],
                        ],
                    }
                ],
            },
            {
                "name": "源码与恢复伪码",
                "nav": "实现",
                "summary": "对照真实写盘源码与崩溃恢复示意伪码。",
                "concepts": ["崩溃恢复"],
                "scenes": [
                    {
                        "title": "真实源码：先写盘再改内存",
                        "kind": "code",
                        "takeaway": "engine.py 严格保证先 fsync 后更新。",
                        "beats": [
                            ["第 40 到 47 行计算校验并调用 os.fsync 落盘。", "落盘校验", "先刷盘保证持久性"],
                            ["第 49 到 53 行才更新序号和内存键值表。", "更新状态", "仅在写盘后生效"],
                        ],
                        "code": {
                            "mode": "real",
                            "path": "engine.py",
                            "symbol": "MiniWALEngine._append",
                            "ranges": [[40, 53]],
                            "focus": [[44, 45, 46, 47], [49, 50, 51]],
                        },
                    },
                    {
                        "title": "示意伪码：忽略损坏尾帧",
                        "kind": "code",
                        "takeaway": "CRC32 校验失败时立即中止重放。",
                        "beats": [
                            ["重启先载入最近一次完整快照作为基线。", "载入快照", "恢复已压缩状态"],
                            ["逐帧验证校验和，遇到半写尾帧立刻停止。", "隔离尾帧", "保护已提交数据"],
                        ],
                        "code": {
                            "mode": "illustrative",
                            "badge": "示意伪码",
                            "title": "WAL 崩溃恢复逻辑",
                            "language": "python",
                            "lines": [
                                "state, seq = load_snapshot()",
                                "for frame in read_wal_lines():",
                                "    if crc32(frame.body) != frame.crc:",
                                "        break  # 忽略半写尾帧",
                                "    apply(state, frame)",
                            ],
                            "focus": [[1], [2, 3, 4, 5]],
                        },
                    },
                ],
            },
        ],
    }
    lesson_file = work / "lesson.json"
    lesson_file.write_text(json.dumps(lesson, ensure_ascii=False, indent=2), encoding="utf-8")

    # 1. Preflight
    assert skill_cli.main(["preflight", str(lesson_file), "--fps", "10"]) == 0
    pf = json.loads(capsys.readouterr().out)
    assert pf["ok"] is True
    assert pf["realCodeScenes"] == 1
    assert pf["illustrativeCodeScenes"] == 1
    assert (work / "build/board-0.jpg").is_file()

    # 2. Render (--no-voice for fast deterministic CI)
    assert skill_cli.main(["render", str(lesson_file), "--no-voice", "--jobs", "1", "--fps", "10"]) == 0
    ren = json.loads(capsys.readouterr().out)
    assert ren["ok"] is True and Path(ren["video"]).is_file()

    # 3. Post-encode QA
    assert skill_cli.main(["qa", str(lesson_file), "--no-voice", "--fps", "10"]) == 0
    qa_res = json.loads(capsys.readouterr().out)
    assert qa_res["ok"] is True
    assert qa_res["width"] == 1920 and qa_res["height"] == 1080
    assert qa_res["chapters"] == 2
    assert qa_res["maxMae"] < 6.0

    # 4. Export Vedio v2 bundle
    bundle_dir = tmp_path / "exported_bundle"
    assert skill_cli.main(["bundle", str(lesson_file), "--out", str(bundle_dir), "--fps", "10"]) == 0
    bnd = json.loads(capsys.readouterr().out)
    assert bnd["ok"] is True
    assert bnd["realSourceSpans"] == 2
    assert bnd["realSourceFiles"] == 1
    assert bnd["illustrativeScenes"] == 1

    # Verify source-map.json strictly contains ONLY real source (zero illustrative pseudo-code!)
    source_map = json.loads((bundle_dir / "source-map.json").read_text(encoding="utf-8"))
    assert len(source_map) == 2
    assert {entry["file"] for entry in source_map} == {"engine.py"}
    guide_text = (bundle_dir / "guide.md").read_text(encoding="utf-8")
    assert "[示意伪码]" in guide_text
    assert "load_snapshot()" in guide_text

    # 5. Publish directly into an isolated temporary Vedio v2 library
    lib_root = tmp_path / "vedio_lib"
    receipt = publish_course(bundle_dir, lib_root)
    assert receipt["status"] == "published"
    assert receipt["sourceCount"] == 2
    assert receipt["snapshotCount"] == 1
    vid = receipt["id"]

    # Remove original work & bundle to prove library is 100% self-contained
    shutil.rmtree(work)
    shutil.rmtree(bundle_dir)

    lib = Library(lib_root)
    chk = lib.check(full=True)
    assert chk["ok"] is True, chk
    detail = lib.video(vid)
    assert detail is not None
    assert len(detail["sources"]) == 2
    assert all(s["verified"] is True for s in detail["sources"])
    assert all(s["path"].startswith(f"source-maps/{vid}/snapshot/engine.py") for s in detail["sources"])

    # Search hits both real source / subtitle and illustrative pseudo-code indexed via guide.md
    hits_pseudo = lib.search("示意伪码")
    assert any(h["id"] == vid and h["kind"] == "guide" for h in hits_pseudo)
    hits_fsync = lib.search("fsync")
    assert any(h["id"] == vid and h["kind"] == "source" for h in hits_fsync)


def test_validate_lesson_rejects_bad_schema_and_out_of_bounds_lines(tmp_path: Path):
    src = tmp_path / "source"
    src.mkdir()
    (src / "demo.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    bad = tmp_path / "lesson.json"
    bad.write_text(
        json.dumps(
            {
                "courseId": "BAD ID!",
                "title": "Bad",
                "repo": "source",
                "chapters": [
                    {
                        "name": "Ch1",
                        "scenes": [
                            {
                                "title": "S1",
                                "kind": "code",
                                "beats": [["a", "b", "c"], ["d", "e", "f"]],
                                "code": {
                                    "mode": "illustrative",
                                    "lines": ["only one line"],
                                    "focus": [[1], [99]],
                                },
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    res = validate_lesson(bad)
    assert res["ok"] is False
    assert any("courseId" in e for e in res["errors"])
