#!/usr/bin/env python3
"""Generate a lightweight 15-second 720p H.264/AAC demo video using system ffmpeg."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys


def build_video(output: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg not found in PATH. Install it with: brew install ffmpeg")

    output.parent.mkdir(parents=True, exist_ok=True)
    # Three distinct 5-second visual cards (0-5s WAL Append, 5-10s Checkpoint, 10-15s Recovery)
    # built solely with standard ffmpeg filters (no external font dependency).
    filter_complex = (
        "color=c=0x11222b:s=1280x720:r=30:d=5,"
        "drawbox=x=80:y=90:w=1120:h=540:color=0x18a88b@0.18:t=fill,"
        "drawbox=x=120:y=220:w=280:h=160:color=0x18a88b@0.85:t=fill,"
        "drawbox=x=500:y=220:w=280:h=160:color=0x38bdf8@0.80:t=fill,"
        "drawbox=x=880:y=220:w=280:h=160:color=0xf59e0b@0.75:t=fill[v0];"
        "color=c=0x161c2e:s=1280x720:r=30:d=5,"
        "drawbox=x=80:y=90:w=1120:h=540:color=0x38bdf8@0.16:t=fill,"
        "drawbox=x=160:y=180:w=420:h=340:color=0x0ea5e9@0.80:t=fill,"
        "drawbox=x=700:y=180:w=420:h=340:color=0x10b981@0.80:t=fill[v1];"
        "color=c=0x1b1726:s=1280x720:r=30:d=5,"
        "drawbox=x=80:y=90:w=1120:h=540:color=0xa78bfa@0.16:t=fill,"
        "drawbox=x=140:y=240:w=220:h=220:color=0x10b981@0.85:t=fill,"
        "drawbox=x=420:y=240:w=220:h=220:color=0x10b981@0.85:t=fill,"
        "drawbox=x=700:y=240:w=220:h=220:color=0x10b981@0.85:t=fill,"
        "drawbox=x=980:y=240:w=160:h=220:color=0xf43f5e@0.85:t=fill[v2];"
        "[v0][v1][v2]concat=n=3:v=1:a=0,format=yuv420p[v];"
        "anullsrc=channel_layout=stereo:sample_rate=48000,atrim=duration=15[a]"
    )

    cmd = [
        ffmpeg,
        "-v", "error",
        "-y",
        "-filter_complex", filter_complex,
        "-map", "[v]",
        "-map", "[a]",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "26",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "96k",
        "-movflags", "+faststart",
        str(output),
    ]
    subprocess.run(cmd, check=True)
    print(f"Generated {output} ({output.stat().st_size} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the 15s demo video for examples/sample-course.")
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "video.mp4",
        help="Destination MP4 path (default: examples/sample-course/video.mp4)",
    )
    args = parser.parse_args()
    build_video(args.output)


if __name__ == "__main__":
    main()
