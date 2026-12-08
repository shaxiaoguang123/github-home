"""Resumable uploads. Bind authorization and content hash before accepting any chunks."""

import hashlib
import io
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .ai_config import ID, Strict, digest
from .auth import require_admin
from .config import MAX_UPLOAD_BYTES
from .db import get_db
from .models import ImportJob
from .scheduling import lock
from .v2_models import IntakeFile, IntakePart

router = APIRouter(prefix="/api/v3/imports", dependencies=[Depends(require_admin)])
Hash = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
CHUNK = 1024 * 1024


class FileSpec(Strict):
    name: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0, le=MAX_UPLOAD_BYTES)
    sha256: Hash


class Authorization(Strict):
    model: ID
    profile: Hash
    reviewer: ID | None = None
    reviewer_profile: Hash | None = None
    semantic_duplicates: bool = Field(default=False, exclude_if=lambda v: not v)
    answer: ID | None = None
    answer_profile: Hash | None = None
    parallel: bool = False
    format_ai: bool = False
    table_model: ID | None = Field(None, exclude_if=lambda v: v is None)
    table_profile: Hash | None = Field(None, exclude_if=lambda v: v is None)


class Manifest(Strict):
    batch: UUID
    files: list[FileSpec] = Field(min_length=1, max_length=200)
    automatic: Authorization | None = None


def table_permission(db, enabled, model, profile):
    from .ai import profile_for

    if model is None and profile is None:
        return {}
    if not enabled or not model or not profile:
        raise HTTPException(422, "表格原图复核需要启用格式审查并明确选择服务")
    if digest(profile_for(db, "vision", model)) != profile:
        raise HTTPException(409, "表格复核服务已变化，请重新授权")
    return dict(table_model=model, table_profile=profile)


def validate(db, options):
    from .ai import profile_for

    req = options.get("automatic_request")
    if req:
        if req.get("semantic_duplicates") and not req.get("reviewer"):
            raise HTTPException(422, "语义查重需要明确选择复核模型")
        table_permission(db, req.get("format_ai"), req.get("table_model"), req.get("table_profile"))
        for role, key, signature in [
            ("text", "model", "profile"),
            ("review", "reviewer", "reviewer_profile"),
            ("answer", "answer", "answer_profile"),
        ]:
            model = req.get(key)
            if (key == "model" or model) and digest(profile_for(db, role, model)) != req.get(signature):
                raise HTTPException(409, "服务配置已变更，请重新授权")


def view(f):
    req = f.options.get("automatic_request", {})
    return dict(
        id=f.id,
        batch=f.batch,
        name=f.name,
        size=f.size,
        sha256=f.sha256,
        received=f.received,
        import_id=f.import_id,
        duplicate=f.duplicate,
        table_model=req.get("table_model"),
        models=[req[k] for k in ("model", "table_model", "reviewer", "answer") if req.get(k)],
    )


def batch_uploads(db, batch):
    return list(db.scalars(select(IntakeFile).where(IntakeFile.batch == batch).order_by(IntakeFile.id)))


@router.post("/batches")
def create(data: Manifest, db: Session = Depends(get_db)):
    lock(db)
    batch = str(data.batch)
    options = dict(batch=batch)
    if data.automatic:
        options["automatic_request"] = {**data.automatic.model_dump(), "budget": None}
    rows = batch_uploads(db, batch)
    if rows:
        if len(rows) != len(data.files) or any(
            r.options != options or (r.name, r.size, r.sha256) != (v.name, v.size, v.sha256)
            for r, v in zip(rows, data.files, strict=True)
        ):
            raise HTTPException(409, "此批次已有不同的清单")
    else:
        validate(db, options)
        rows = [IntakeFile(**v.model_dump(), batch=batch, options=options) for v in data.files]
        db.add_all(rows)
        db.commit()
    return [view(f) for f in rows]


@router.get("/uploads")
def pending(db: Session = Depends(get_db)):
    return [
        view(f)
        for f in db.scalars(
            select(IntakeFile).where(IntakeFile.import_id.is_(None)).order_by(IntakeFile.id.desc()).limit(200)
        )
    ]


def require(db, fid):
    f = db.get(IntakeFile, fid)
    if not f:
        raise HTTPException(404, "上传记录不存在")
    return f


@router.delete("/uploads/{fid}")
def discard(fid: int, db: Session = Depends(get_db)):
    lock(db)
    f = require(db, fid)
    if f.import_id:
        raise HTTPException(409, "上传已完成")
    db.delete(f)
    db.commit()
    return {"ok": True}


@router.put("/uploads/{fid}/part")
async def append(
    fid: int,
    file: UploadFile,
    offset: int = Query(ge=0, le=MAX_UPLOAD_BYTES),
    sha256: str = Query(pattern="^[a-f0-9]{64}$"),
    db: Session = Depends(get_db),
):
    raw = await file.read(CHUNK + 1)
    if not raw or len(raw) > CHUNK or hashlib.sha256(raw).hexdigest() != sha256:
        raise HTTPException(422, "分块大小或摘要无效")
    lock(db)
    f = require(db, fid)
    old = db.get(IntakePart, (fid, offset))
    if old and old.sha256 == sha256:
        return view(f)
    if (
        f.import_id
        or f.received != offset
        or offset + len(raw) > f.size
        or len(raw) != min(CHUNK, f.size - offset)
    ):
        raise HTTPException(409, "上传位置已变化，请刷新续传")
    db.add(IntakePart(file_id=fid, offset=offset, sha256=sha256, data=raw))
    f.received += len(raw)
    db.commit()
    return view(f)


@router.post("/uploads/{fid}/finish")
def finish(fid: int, db: Session = Depends(get_db)):
    from .imports import job_out, store_manifest_upload

    lock(db)
    f = require(db, fid)
    if f.import_id:
        return {**job_out(db.get(ImportJob, f.import_id), db), "duplicate": f.duplicate}
    if f.received != f.size:
        raise HTTPException(409, "文件尚未传完")
    buf = io.BytesIO()
    for part in db.scalars(select(IntakePart).where(IntakePart.file_id == fid).order_by(IntakePart.offset)):
        if part.offset != buf.tell() or hashlib.sha256(part.data).hexdigest() != part.sha256:
            raise HTTPException(409, "分块校验失败")
        buf.write(part.data)
    return store_manifest_upload(db, fid, f.name, f.options, buf.getvalue())


def attach(db, fid, attachment, job, duplicate, options):
    if not fid:
        return
    f = require(db, fid)
    if (
        f.options != options
        or f.sha256 != attachment.sha256
        or f.size != attachment.size
        or (f.import_id and f.import_id != job.id)
    ):
        raise HTTPException(409, "内容或授权与上传清单不同")
    if f.import_id:
        return
    f.received = f.size
    f.import_id = job.id
    f.duplicate = duplicate
    db.execute(delete(IntakePart).where(IntakePart.file_id == fid))
