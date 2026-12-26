"""Unit tests for subtitle parsing, safe ingestion, APFS cloning, and 4-point cover extraction."""
from __future__ import annotations

from pathlib import Path
import pytest

from backend import ingest
from backend.subtitles import align_cues, parse_subtitles
from conftest import make_mp4


def test_parse_srt_and_webvtt_preserves_generics():
    srt = (
        "\ufeff1\r\n00:01:02,034 --> 00:01:05,030\r\n"
        "<b>中文讲解</b>\r\nPromise<T> &amp; Result<E>\r\n\r\n"
        "2\r\n00:01:09,000 --> 00:01:08,000\r\n倒序丢弃\r\n"
    )
    assert parse_subtitles(srt) == [
        {"start": 62.034, "end": 65.03, "text": "中文讲解\nPromise<T> & Result<E>"}
    ]

    vtt = (
        "WEBVTT\n\nNOTE ignore\n\ncue1\n"
        "00:00.100 --> 00:02.500 align:start\n<v Speaker>Safe replay</v>\n"
    )
    assert parse_subtitles(vtt) == [{"start": 0.1, "end": 2.5, "text": "Safe replay"}]


def test_align_cues_clamps_without_negative_intervals():
    cues = [
        {"start": 1.0, "end": 12.0, "text": "ok"},
        {"start": 10.5, "end": 11.0, "text": "out"},
    ]
    assert align_cues(cues, 10.0) == [{"start": 1.0, "end": 10.0, "text": "ok"}]


def test_safe_filename_preserves_numeric_prefix():
    assert ingest.safe_filename("Series 089 · Fetch 实战", ".mp4") == "Series 089 · Fetch 实战.mp4"
    assert ingest.safe_filename("a/b:c?d", ".MP4") == "a·b·c·d.mp4"


def test_independent_copy_clones_and_rejects_symlinks_and_tampering(tmp_path: Path):
    src = tmp_path / "orig.mp4"
    src.write_bytes(b"video payload bytes")
    sha = ingest.digest(src)

    dst = tmp_path / "lib" / "orig.mp4"
    ingest.independent_copy(src, dst, sha)
    assert dst.read_bytes() == b"video payload bytes"
    assert not dst.samefile(src)

    # Re-running with identical bytes is idempotent
    ingest.independent_copy(src, dst, sha)

    # Conflict with different target content fails
    other = tmp_path / "other.mp4"
    other.write_bytes(b"different content")
    with pytest.raises(FileExistsError):
        ingest.independent_copy(other, dst, ingest.digest(other))

    # Symlink rejected
    link = tmp_path / "link.mp4"
    link.symlink_to(src)
    with pytest.raises(ValueError):
        ingest.independent_copy(link, tmp_path / "lib" / "link.mp4", sha)

    # Mismatched expected SHA rejected
    with pytest.raises(ValueError):
        ingest.independent_copy(src, tmp_path / "lib" / "bad.mp4", "0" * 64)


def test_real_probe_and_four_point_cover(tmp_path: Path):
    movie = make_mp4(tmp_path / "clip.mp4", color="teal", duration=1.5)
    info = ingest.probe(movie)
    assert info["width"] == 160 and info["height"] == 90
    assert 1.0 <= info["duration"] <= 2.5
    assert info["codec"] == "h264"
    cover = tmp_path / "cover.jpg"
    ingest.cover_and_check(movie, info["duration"], cover)
    assert cover.is_file() and cover.stat().st_size > 100
