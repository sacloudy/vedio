"""Unified 10-command CLI for Vedio v2. Successes write a single JSON payload to stdout."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import webbrowser

from .config import default_root
from .library import Library
from .migrate import migrate_library
from .models import TopicCreate, TopicPatch, VedioError
from .publish import import_video, publish_course, update_video


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vedio", description="Vedio v2 本地视频学习库命令行")
    commands = p.add_subparsers(required=True, dest="command")

    def add_cmd(name: str, help_text: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--root", type=Path, default=default_root(), help="片库根目录（默认 VEDIO_HOME）")
        return sub

    # 1. import
    imp = add_cmd("import", "导入单个视频或目录作为原始视频 (kind=raw)")
    imp.add_argument("path", type=Path)
    imp.add_argument("--title")
    imp.add_argument("--category")
    imp.add_argument("--topic")
    imp.add_argument("--tag", action="append", default=[])

    # 2. publish
    pub = add_cmd("publish", "发布标准课程目录包或 course.json 清单 (kind=course)")
    pub.add_argument("bundle", type=Path)

    # 3. update
    upd = add_cmd("update", "原地更新指定视频或受管课程版本并迁移进度/笔记/讲解")
    upd.add_argument("target", help="16 位视频 ID 或受管课程 courseId")
    upd.add_argument("source", type=Path, help="新版视频文件或课程目录包")
    upd.add_argument("--change", default="", help="本次版本更新说明")

    # 4. topic
    top = commands.add_parser("topic", help="管理主题导学 (metadata/topics.json)")
    top_sub = top.add_subparsers(required=True, dest="topic_cmd")

    top_list = top_sub.add_parser("list", help="列出所有主题")
    top_list.add_argument("--root", type=Path, default=default_root())

    top_set = top_sub.add_parser("set", help="新建或从 JSON 导入主题")
    top_set.add_argument("--category")
    top_set.add_argument("--name")
    top_set.add_argument("--slug")
    top_set.add_argument("--summary", default="")
    top_set.add_argument("--order", type=int, default=999)
    top_set.add_argument("--from-json", type=Path, dest="from_json")
    top_set.add_argument("--root", type=Path, default=default_root())

    top_ren = top_sub.add_parser("rename", help="按 slug 重命名或更新主题并同步视频分组")
    top_ren.add_argument("slug")
    top_ren.add_argument("--category")
    top_ren.add_argument("--name")
    top_ren.add_argument("--summary")
    top_ren.add_argument("--order", type=int)
    top_ren.add_argument("--root", type=Path, default=default_root())

    # 5. list
    lst = add_cmd("list", "列出片库中的视频")
    lst.add_argument("--category")
    lst.add_argument("--topic")
    lst.add_argument("--kind", choices=["raw", "course"])
    lst.add_argument("--include-archived", action="store_true")

    # 6. search
    srch = add_cmd("search", "统一 FTS5 检索（支持 6 类内容及 --file/--line 源码定位）")
    srch.add_argument("query", nargs="?")
    srch.add_argument("--file")
    srch.add_argument("--line", type=int)
    srch.add_argument("--kind")
    srch.add_argument("--limit", type=int, default=30)
    srch.add_argument("--include-history", action="store_true")

    # 7. check
    chk = add_cmd("check", "校验片库完整性（媒体/封面/讲义/源码快照/时间轴）")
    chk.add_argument("--quick", action="store_true", help="跳过全量 SHA-256 校验")

    # 8. doctor
    add_cmd("doctor", "检查本机 ffmpeg/ffprobe 与 SQLite FTS5 trigram 依赖")

    # 9. migrate
    mig = commands.add_parser("migrate", help="将旧版 v0.4 片库无损备份并迁移至 v2 两层结构")
    mig.add_argument("legacy_root", type=Path, help="旧片库根目录")
    mig.add_argument("target_root", type=Path, nargs="?", default=None, help="目标新库目录（省略则先备份再原地迁移）")
    mig.add_argument("--backup-dir", type=Path, default=None, help="自定义迁移前完整备份目录")
    mig.add_argument("--no-backup", action="store_true", help="跳过自动备份（仅用于测试）")
    mig.add_argument("--dry-run", action="store_true", help="仅预检不写入")

    # 10. open
    opn = add_cmd("open", "打开桌面应用或跳转到指定视频/课程")
    opn.add_argument("id", nargs="?")

    return p


def _search(lib: Library, args) -> list[dict]:
    if not 1 <= args.limit <= 2000 or not (args.query or args.file):
        raise ValueError("请输入关键词或 --file，且 limit 在 1 至 2000 之间")
    if not args.file:
        if args.line is not None:
            raise ValueError("--line 需配合 --file 使用")
        kinds = {k.strip() for k in args.kind.split(",") if k.strip()} if args.kind else None
        return lib.search(args.query, kinds=kinds, limit=args.limit, include_history=args.include_history)
    if args.query or (args.line is not None and args.line < 1):
        raise ValueError("请使用 vedio search --file 文件名 [--line 正整数]")
    needle = args.file.casefold()
    table = "study_media" if args.include_history else "videos"
    with lib.connect() as db:
        rows = db.execute(
            f"SELECT id, details FROM {table} WHERE id IN "
            "(SELECT id FROM lookup WHERE kind='source' AND instr(body, ?) > 0) ORDER BY id",
            (needle,),
        )
        matches = []
        for row in rows:
            for src in json.loads(row["details"]).get("sources", []):
                paths = [src.get("path", ""), src.get("externalPath", "")]
                if any(p == args.file or p.endswith("/" + args.file) for p in paths if p) and (
                    args.line is None or src["line"] <= args.line <= src["endLine"]
                ):
                    matches.append(
                        {"id": row["id"], "start": src["start"], "path": src["path"], "line": src["line"]}
                    )
                    if len(matches) >= args.limit:
                        return matches
    return matches


def _open(lib: Library, key: str | None) -> dict:
    if lib.root != (Path.home() / "Movies/视频库").resolve():
        raise ValueError("open 仅支持默认片库 ~/Movies/视频库")
    route = ""
    target_id = ""
    if key:
        matches = [v for v in lib.videos() if key in (v["id"], v.get("courseId"))]
        if len(matches) != 1:
            raise ValueError("请指定唯一的在库视频 ID 或课程 ID")
        target_id = matches[0]["id"]
        route = f"#/watch/{target_id}"
    if sys.platform == "darwin":
        from .navigation import enqueue
        for base in (Path.home() / "Applications", Path("/Applications")):
            app = base / "Vedio.app"
            if app.is_dir():
                req = enqueue(lib.root, target_id) if target_id else None
                try:
                    subprocess.run(["/usr/bin/open", str(app)], check=True)
                except (OSError, subprocess.SubprocessError):
                    if req:
                        req.unlink(missing_ok=True)
                    raise
                return {"app": str(app), "route": route}
    url = "http://127.0.0.1:4319/" + route
    if not webbrowser.open(url):
        raise RuntimeError(f"无法打开本机视频库 {url}")
    return {"url": url}


def _topic_cmd(args) -> dict | list[dict]:
    lib = Library(args.root)
    if args.topic_cmd == "list":
        return lib.topics()
    if args.topic_cmd == "set":
        if args.from_json:
            raw = json.loads(args.from_json.expanduser().read_text(encoding="utf-8-sig"))
            payload = TopicCreate.model_validate(raw)
        else:
            if not args.category or not args.name:
                raise ValueError("topic set 需要 --category 和 --name，或使用 --from-json")
            payload = TopicCreate(
                slug=args.slug,
                category=args.category,
                name=args.name,
                summary=args.summary,
                order=args.order,
            )
        existing = {t["slug"]: t for t in lib.topics() if not t.get("ephemeral")}
        if payload.slug and payload.slug in existing:
            patch_data = payload.model_dump(exclude={"slug"})
            return lib.update_topic(payload.slug, TopicPatch.model_validate(patch_data))
        return lib.create_topic(payload)
    if args.topic_cmd == "rename":
        fields = {}
        for attr in ("category", "name", "summary", "order"):
            val = getattr(args, attr, None)
            if val is not None:
                fields[attr] = val
        return lib.update_topic(args.slug, TopicPatch.model_validate(fields))
    raise ValueError("未知的 topic 子命令")


def run(args) -> dict | list:
    if args.command == "migrate":
        return migrate_library(
            args.legacy_root,
            args.target_root,
            backup_dir=args.backup_dir,
            no_backup=args.no_backup,
            dry_run=args.dry_run,
        )
    if args.command == "topic":
        return _topic_cmd(args)

    root = args.root.expanduser()
    if args.command == "doctor":
        tools = {name: shutil.which(name) for name in ("ffprobe", "ffmpeg")}
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE VIRTUAL TABLE probe USING fts5(text, tokenize='trigram')")
        return {"ok": all(tools.values()), "root": str(root), "sqlite": sqlite3.sqlite_version, "fts5": True, **tools}

    if args.command == "import":
        return import_video(
            args.path,
            root,
            title=args.title,
            category=args.category,
            topic=args.topic,
            tags=args.tag or None,
        )

    if args.command == "publish":
        receipt = publish_course(args.bundle, root)
        if (
            receipt.get("status") == "published"
            and sys.platform == "darwin"
            and root.resolve() == (Path.home() / "Movies/视频库").resolve()
        ):
            from .mac import notify_course
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                notify_course(receipt["title"])
        return receipt

    if args.command == "update":
        return update_video(args.target, args.source, root, change=args.change)

    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"片库目录不存在或为软链接: {root}")
    lib = Library(root)

    if args.command == "check":
        return lib.check(full=not args.quick)

    if args.command == "list":
        rows = lib.videos(include_archived=args.include_archived)
        if args.category:
            rows = [r for r in rows if r["category"] == args.category]
        if args.topic:
            rows = [r for r in rows if r["topic"] == args.topic]
        if args.kind:
            rows = [r for r in rows if r["kind"] == args.kind]
        keys = ("id", "courseId", "version", "kind", "title", "category", "topic", "role", "order", "file", "available", "archived")
        return [{k: r[k] for k in keys if k in r} for r in rows]

    if args.command == "search":
        return _search(lib, args)

    if args.command == "open":
        return _open(lib, args.id)

    raise ValueError(f"未知命令: {args.command}")


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    os.umask(0o077)
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = run(args)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 1 if isinstance(result, dict) and result.get("ok") is False else 0
    except (
        VedioError,
        ValueError,
        OSError,
        TypeError,
        KeyError,
        RuntimeError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as exc:
        print("vedio:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
