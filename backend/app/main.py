"""Single-origin FastAPI application and local production SPA serving."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    admin,
    ai,
    ai_business,
    analytics,
    answers,
    auth,
    backup,
    content,
    document_ir,
    files,
    formatting,
    import_monitor,
    imports,
    ingestion,
    intake,
    interview,
    note_suggestions,
    notebook_archive,  # noqa: F401
    notebooks,
    overview,
    planning,
    project_scheduler,
    projects,
    public,
    published_format,
    question_archive,
    research,
    reviews,
    scheduling,
    search,
    settings,
    source_audit,
    taxonomy,
)
from .aliases import collection_router
from .bootstrap import initialize_database
from .config import ROOT
from .db import SessionLocal
from .maintenance import MaintenanceMiddleware, RequestBarrier, service_lock
from .middleware import BodySizeLimitMiddleware
from .ocr_worker import start_worker, stop_worker


@asynccontextmanager
async def lifespan(app):
    with service_lock():
        app.state.request_barrier = RequestBarrier()
        if os.getenv("WORKSPACE_TESTING") != "1":
            initialize_database()
        start_worker()
        ai.start_worker()
        project_scheduler.start_worker()
        try:
            yield
        finally:
            project_scheduler.stop_worker()
            ai.stop_worker()
            stop_worker()


app = FastAPI(
    title="Margin Knowledge Workspace",
    version="2.0.0",
    description="Local-first single-admin knowledge, active recall, OCR and learning workspace.",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
app.state.request_barrier = RequestBarrier()


@app.middleware("http")
async def request_guard(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            length = request.headers.get("content-length")
            if length and (not length.isdigit() or int(length) > 520 * 1024 * 1024):
                return JSONResponse(
                    {"detail": "请求体过大"}, status_code=413, headers={"Cache-Control": "no-store"}
                )
            origin = request.headers.get("origin")
            allowed = {
                f"{request.url.scheme}://{request.headers.get('host', '')}",
                *os.getenv("TRUSTED_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173").split(","),
            }
            if origin and origin.rstrip("/") not in allowed:
                return JSONResponse(
                    {"detail": "请求来源不受信任"}, status_code=403, headers={"Cache-Control": "no-store"}
                )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
    else:
        response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.exception_handler(IntegrityError)
async def integrity_error(request, exc):
    return JSONResponse({"detail": "记录冲突或关联记录已变化，请刷新后重试"}, status_code=409)


@app.exception_handler(StaleDataError)
async def stale_error(request, exc):
    return JSONResponse({"detail": "内容已在其他窗口更新，请重新加载"}, status_code=409)


@app.exception_handler(OperationalError)
async def database_error(request, exc):
    return JSONResponse(
        {"detail": "数据库暂时忙碌，请稍后重试"}, status_code=503, headers={"Retry-After": "1"}
    )


@app.get("/api/health", tags=["health"])
def health():
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok", "version": app.version, "database": "ready"}


for router in (
    auth.router,
    content.router,
    taxonomy.router,
    files.router,
    formatting.router,
    formatting.questions,
    published_format.router,
    imports.router,
    intake.router,
    imports.v3,
    import_monitor.router,
    reviews.router,
    interview.router,
    note_suggestions.router,
    planning.router,
    analytics.router,
    notebooks.router,
    overview.router,
    settings.router,
    public.router,
    research.router,
    search.router,
    admin.router,
    ai.router,
    scheduling.router,
    ai_business.router,
    answers.router,
    answers.v3,
    source_audit.router,
    document_ir.router,
    ingestion.router,
    projects.router,
    question_archive.router,
    backup.router,
):
    app.include_router(router)

for route, kind in [
    ("questions", "question"),
    ("notes", "note"),
    ("algorithms", "algorithm"),
    ("interviews", "interview"),
]:
    app.include_router(collection_router(route, kind))

app.add_middleware(MaintenanceMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        host.strip()
        for host in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver").split(",")
        if host.strip()
    ],
    www_redirect=False,
)

static_root = ROOT / "frontend/dist"
if (static_root / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=static_root / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/") or path == "api":
        raise HTTPException(404, "接口不存在")
    candidate = (static_root / path).resolve()
    if not candidate.is_relative_to(static_root.resolve()):
        raise HTTPException(404, "文件不存在")
    if candidate.is_file():
        return FileResponse(candidate)
    index = static_root / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse(
        {"message": "Frontend build missing. Run pnpm --dir frontend build.", "api_docs": "/api/docs"},
        status_code=503,
    )
