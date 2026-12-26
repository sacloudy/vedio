"""macOS native file trash and notifications via Foundation / osascript (no UI scripting)."""
from __future__ import annotations

from pathlib import Path
import subprocess

_TRASH_SCRIPT = """
use framework "Foundation"
on run argv
    set targetURL to current application's NSURL's fileURLWithPath:(item 1 of argv)
    set fm to current application's NSFileManager's defaultManager()
    set {ok, newURL, cause} to fm's trashItemAtURL:targetURL resultingItemURL:(reference) |error|:(reference)
    if not ok then error (cause's localizedDescription() as text)
    return newURL's |path|() as text
end run
"""


def move_to_trash(path: Path) -> Path:
    result = subprocess.run(
        ["/usr/bin/osascript", "-e", _TRASH_SCRIPT, str(path.absolute())],
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    return Path(result.stdout.removesuffix("\n"))


def notify_course(title: str) -> None:
    """Deliver a one-shot macOS notification with title passed strictly as argv data."""
    subprocess.run(
        [
            "/usr/bin/osascript",
            "-e",
            'on run argv\ndisplay notification (item 1 of argv) with title "Vedio" subtitle "新课程已入库"\nend run',
            title[:160],
        ],
        capture_output=True,
        check=True,
        timeout=4,
    )
