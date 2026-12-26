"""Local-only FastAPI server implementing the frozen Vedio v2 REST contract."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import re

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import APP_NAME, APP_VERSION, PICTURES, TEXT_RESOURCES, default_root
from .library import Library
from .models import (
    AnchorsPut,
    GuidePut,
    MetaPatch,
    StatePatch,
    TopicCreate,
    TopicPatch,
    VedioError,
    VersionLink,
    VersionPair,
)

LOG = logging.getLogger(__name__)
DIST = Path(__file__).resolve().parents[1] / "frontend/dist"
_LOCAL_HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost)(:\d{1,5})?$")


def _is_local_same_origin(request: Request) -> bool:
    host = request.headers.get("host", "").lower()
    if not _LOCAL_HOST_RE.fullmatch(host):
        return False
    if (
        request.method in {"GET", "HEAD"}
        and request.url.path in {"/", "/index.html"}
        and request.headers.get("sec-fetch-mode") == "navigate"
        and request.headers.get("sec-fetch-dest", "document") == "document"
    ):
        return True
    if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return False
    origin = request.headers.get("origin")
    if origin is not None and origin.lower() != f"http://{host}":
        return False
    if request.method not in {"GET", "HEAD"}:
        referer = request.headers.get("referer")
        if referer and not referer.lower().startswith(f"http://{host}/"):
            return False
        ctype = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if ctype != "application/json":
            return False
    return True


def create_app(root: Path | None = None, *, interval: float = 30.0, dist: Path = DIST) -> FastAPI:
    """Create the FastAPI application; storage initializes only inside lifespan."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = app.state.library = Library(root if root is not None else default_root())
        await asyncio.to_thread(store.scan)
        finished = asyncio.Event()

        async def periodic_scan():
            while interval > 0:
                try:
                    await asyncio.wait_for(finished.wait(), interval)
                    break
                except asyncio.TimeoutError:
                    try:
                        await asyncio.to_thread(store.scan)
                    except Exception:
                        LOG.exception("周期扫描失败，稍后重试")

        watcher = asyncio.create_task(periodic_scan())
        try:
            yield
        finally:
            finished.set()
            await watcher

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        if not _is_local_same_origin(request):
            return JSONResponse({"detail": "仅允许本机同源访问"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:",
        )
        if request.url.path.startswith("/assets/") and response.status_code == 200:
            response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        elif request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(VedioError)
    async def handle_vedio_error(request: Request, exc: VedioError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    # --- System & Management ---

    @app.get("/api/health")
    def health():
        return {"app": APP_NAME, "version": APP_VERSION}

    @app.get("/api/management")
    def management():
        return app.state.library.management()

    @app.post("/api/rescan")
    def rescan():
        return app.state.library.scan()

    # --- Videos & Watch State ---

    @app.get("/api/videos")
    def list_videos(includeArchived: bool = Query(default=False)):
        return app.state.library.videos(include_archived=includeArchived)

    @app.get("/api/videos/{vid}")
    def get_video(vid: str):
        item = app.state.library.video(vid)
        if item is None:
            raise HTTPException(404, "视频未收录")
        return item

    @app.patch("/api/videos/{vid}")
    def patch_state(vid: str, payload: StatePatch):
        return app.state.library.update_state(vid, payload)

    # --- Direct Layer 1 Edits (Meta, Anchors, Guide) ---

    @app.patch("/api/videos/{vid}/meta")
    def patch_meta(vid: str, payload: MetaPatch):
        return app.state.library.update_meta(vid, payload)

    @app.put("/api/videos/{vid}/anchors")
    def put_anchors(vid: str, payload: AnchorsPut):
        anchors = app.state.library.put_anchors(vid, payload)
        return {"ok": True, "anchors": anchors}

    @app.get("/api/videos/{vid}/guide")
    def get_guide(vid: str):
        return app.state.library.get_guide(vid)

    @app.put("/api/videos/{vid}/guide")
    def put_guide(vid: str, payload: GuidePut):
        return app.state.library.put_guide(vid, payload.content)

    # --- Media & Sandboxed Static Resources ---

    @app.api_route("/api/videos/{vid}/stream", methods=["GET", "HEAD"])
    def stream_video(vid: str):
        path = app.state.library.asset(vid, "stream")
        if not path:
            raise HTTPException(404, "视频已移动或被替换，请重新扫描")
        return FileResponse(path)

    @app.api_route("/api/videos/{vid}/cover", methods=["GET", "HEAD"])
    def cover_image(vid: str):
        path = app.state.library.asset(vid, "cover")
        if not path:
            raise HTTPException(404, "没有封面")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=300"})

    @app.api_route("/api/videos/{vid}/resources/{index}", methods=["GET", "HEAD"])
    def get_resource(vid: str, index: int):
        path = app.state.library.asset(vid, "resource", index)
        if not path:
            raise HTTPException(404, "资料不可用")
        headers = {"Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'none'"}
        if path.suffix.lower() in TEXT_RESOURCES:
            return FileResponse(path, media_type="text/plain; charset=utf-8", headers=headers)
        if path.suffix.lower() in PICTURES:
            return FileResponse(path, headers=headers)
        return FileResponse(path, media_type="application/octet-stream", filename=path.name, headers=headers)

    @app.api_route("/api/videos/{vid}/resources/{index}/images/{filename}", methods=["GET", "HEAD"])
    def guide_image(vid: str, index: int, filename: str):
        path = app.state.library.guide_image(vid, index, filename)
        if not path:
            raise HTTPException(404, "未找到讲义插图")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=300"})

    # --- Topics ---

    @app.get("/api/topics")
    def list_topics():
        return app.state.library.topics()

    @app.post("/api/topics")
    def create_topic(payload: TopicCreate):
        return app.state.library.create_topic(payload)

    @app.patch("/api/topics/{slug}")
    def patch_topic(slug: str, payload: TopicPatch):
        return app.state.library.update_topic(slug, payload)

    # --- Versions ---

    @app.post("/api/versions/link")
    def link_versions(payload: VersionLink):
        return app.state.library.link_versions(payload.previous, payload.next, payload.change)

    @app.post("/api/versions/undo")
    def undo_versions(payload: VersionPair):
        return app.state.library.undo_version(payload.previous, payload.next)

    # --- Unified Search ---

    @app.get("/api/search")
    def search(
        q: str = Query(default="", max_length=256),
        kind: str = Query(default="", max_length=64),
        limit: int = Query(default=200, ge=1, le=2000),
        includeHistory: bool = Query(default=True),
    ):
        kinds = {part.strip() for part in kind.split(",") if part.strip()} if kind else None
        return app.state.library.search(q, kinds=kinds, limit=limit, include_history=includeHistory)

    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")

    return app


app = create_app()
