"""PyInstaller entry point dispatching --desktop to backend.desktop and everything else to backend.cli."""
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        os.environ["PATH"] = str(Path(sys._MEIPASS)) + os.pathsep + os.environ.get("PATH", "")
    if sys.argv[1:] == ["--desktop"]:
        from backend.desktop import main
    else:
        from backend.cli import main
    sys.exit(main())
