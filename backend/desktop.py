"""Desktop sidecar server: private stdin/stdout JSONL pipe + macOS kqueue directory watcher."""
from __future__ import annotations

import asyncio
from contextlib import closing
import json
import logging
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import threading
from urllib.parse import quote

import uvicorn

from . import navigation
from .config import ID_RE, MOVIES, file_stamp
from .library import Library
from .publish import import_video, publish_course, update_video
from .retire import trash
from .server import create_app

LOG = logging.getLogger("vedio")
_OUTPUT_LOCK = threading.Lock()


def send(**event) -> None:
    with _OUTPUT_LOCK:
        print(json.dumps(event, ensure_ascii=False), flush=True)


def open_source(library: Library, vid: str, link: str) -> None:
    """Open only verified source links (snapshot or allowlisted external repo) in Cursor."""
    lesson = library.video(vid)
    for item in (lesson or {}).get("sources", []):
        target = item.get("cursorTarget") or ""
        if not item.get("verified") or not target:
            continue
        expected = "cursor://file" + quote(target, safe="/-_.!~*'()") + f":{item['line']}"
        if link == expected:
            subprocess.run(["/usr/bin/open", expected], check=True)
            return
    raise ValueError("源码未核验或路径不可用，无法跳转")


def import_files(library: Library, paths: list[str]) -> None:
    media: list[Path] = []
    bundles: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute() or path.is_symlink():
            continue
        if path.is_dir() and (path / "course.json").is_file() and not (path / "course.json").is_symlink():
            bundles.append(path)
            continue
        entries = sorted(path.iterdir()) if path.is_dir() else [path]
        media.extend(
            p
            for p in entries
            if p.suffix.lower() in MOVIES and not p.name.startswith(".") and not p.is_symlink() and p.is_file()
        )
    if not media and not bundles:
        raise ValueError("请选择视频文件、包含视频的文件夹或标准课程包目录")

    media = list(dict.fromkeys(media))
    bundles = list(dict.fromkeys(bundles))
    total = len(media) + len(bundles)
    errors: list[str] = []
    added = 0
    step = 0

    for bundle in bundles:
        step += 1
        send(message=f"正在发布课程 {step} / {total}　{bundle.name}", busy=True)
        try:
            res = publish_course(bundle, library.root)
            added += int(res["status"] != "unchanged")
        except Exception as exc:
            LOG.exception("课程发布失败")
            errors.append(f"{bundle.name} · {exc}")

    for path in media:
        step += 1
        send(message=f"正在导入 {step} / {total}　{path.name}", busy=True)
        try:
            res = import_video(path, library.root)
            if isinstance(res, dict):
                added += int(res["status"] != "unchanged")
        except Exception as exc:
            LOG.exception("导入视频失败")
            errors.append(f"{path.name} · {exc}")

    existing = total - added - len(errors)
    summary = f"新增 {added} 部，已收录 {existing} 部" + (f"，失败 {len(errors)} 部。{errors[0]}" if errors else "")
    send(reload=True, message=summary, error=bool(errors))


def handle(library: Library, command: dict) -> None:
    op = command["op"]
    if op == "import":
        import_files(library, command["paths"])
        return
    vid = command.get("id", "")
    if op == "reveal" and not vid:
        subprocess.run(["/usr/bin/open", str(library.root / "videos")], check=True)
        return
    if not ID_RE.fullmatch(vid):
        raise ValueError("无效的视频编号")
    if op == "update":
        source_path = Path(command["path"])
        if not source_path.is_absolute() or source_path.is_symlink():
            raise ValueError("无效的更新源路径")
        send(message=f"正在更新视频版本…　{source_path.name}", busy=True)
        result = update_video(vid, source_path, library.root, change=str(command.get("change", "")))
        if result["status"] == "unchanged":
            send(reload=True, message="新旧成片内容完全相同，保持当前版本")
        else:
            send(watch=result["id"], reload=True, message="已更新到新版本，进度与笔记已迁移")
        return
    if op == "source":
        open_source(library, vid, command["link"])
        return
    if op == "resource":
        path = library.asset(vid, "resource", int(command["index"]))
        if path:
            subprocess.run(["/usr/bin/open", "-R", str(path)], check=True)
            return
        raise ValueError("资料已移动或无法访问")
    if op == "trash":
        trash(library, vid, command["stamp"])
        send(message="已移到废纸篓，笔记和学习资料已保留", reload=True, removed=vid)
        return
    path = library.asset(vid, "stream")
    if not path:
        raise ValueError("视频已移动，请重新扫描")
    if op == "reveal":
        subprocess.run(["/usr/bin/open", "-R", str(path)], check=True)
    elif op == "confirm":
        item = library.video(vid)
        if not item or not item["available"] or library.root / item["file"] != path:
            raise ValueError("视频已移动，请重新扫描")
        send(
            confirm=path.name,
            id=vid,
            stamp=file_stamp(path),
            title=item["title"],
            archived=path.parent != library.root / "videos",
        )


def open_pending(library: Library) -> None:
    vid = navigation.take_latest(library)
    if vid:
        send(watch=vid, reload=True)


async def watch(library: Library, ready: asyncio.Event) -> None:
    """Sleep in macOS kqueue; debounce bursts (0.45s) with zero idle polling."""
    with closing(select.kqueue()) as queue:
        fds: list[int] = []
        loop = asyncio.get_running_loop()
        changed = asyncio.Event()

        def drain() -> None:
            if queue.control(None, 16, 0):
                changed.set()

        try:
            navigation.inbox(library.root)
            for name in ("videos", "metadata", "guides", "inbox"):
                fd = os.open(library.root / name, os.O_RDONLY)
                fds.append(fd)
                event = select.kevent(
                    fd,
                    filter=select.KQ_FILTER_VNODE,
                    flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                    fflags=select.KQ_NOTE_WRITE | select.KQ_NOTE_RENAME,
                )
                queue.control([event], 0)
            loop.add_reader(queue.fileno(), drain)
            while True:
                await changed.wait()
                await asyncio.sleep(0.45)
                changed.clear()
                try:
                    result = await asyncio.to_thread(library.scan)
                    send(reload=True, total=result["total"])
                    if ready.is_set():
                        await asyncio.to_thread(open_pending, library)
                except Exception:
                    LOG.exception("更新本地索引失败")
                    send(message="自动更新未完成，请在管理中手动重新扫描", error=True)
        finally:
            loop.remove_reader(queue.fileno())
            for fd in fds:
                os.close(fd)


class DesktopServer(uvicorn.Server):
    async def main_loop(self) -> None:
        reader = asyncio.StreamReader(limit=4 * 1024 * 1024)
        pipe, _ = await asyncio.get_running_loop().connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer
        )
        library = self.config.app.state.library
        ready = asyncio.Event()
        waiter = asyncio.create_task(watch(library, ready))

        def watch_finished(task: asyncio.Task) -> None:
            if not task.cancelled() and task.exception():
                LOG.warning("文件监视器不可用", exc_info=task.exception())
                send(error=True, message="文件监视器不可用，请在管理中手动扫描")

        waiter.add_done_callback(watch_finished)
        await self.on_tick(0)
        send(port=self.servers[0].sockets[0].getsockname()[1], pid=os.getpid())
        try:
            while not self.should_exit:
                data = await reader.readline()
                if not data:
                    break
                try:
                    command = json.loads(data)
                    if command.get("op") == "ready":
                        ready.set()
                        await asyncio.to_thread(open_pending, library)
                    else:
                        await asyncio.to_thread(handle, library, command)
                except Exception as exc:
                    LOG.exception("桌面操作失败")
                    send(error=True, message=f"操作未完成 · {exc}")
        finally:
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
            pipe.close()


def main() -> None:
    os.umask(0o077)
    logging.basicConfig(level=logging.WARNING)
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", int(os.environ.get("VEDIO_PORT", "4319"))))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(
            create_app(interval=0),
            access_log=False,
            log_level="warning",
            ws="none",
            http="h11",
            loop="asyncio",
            lifespan="on",
            date_header=False,
            timeout_graceful_shutdown=2,
        )
        DesktopServer(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
