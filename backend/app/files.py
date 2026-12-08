"""Bounded uploads, content sniffing and permission-aware attachment delivery."""

import hashlib
import io
import uuid
import zipfile
from pathlib import Path
from typing import Literal
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import optional_admin, require_admin
from .common import audit, get_settings, module_open, require_item, serialize
from .config import MAX_PDF_PAGES, MAX_UPLOAD_BYTES, UPLOAD_DIR
from .db import get_db
from .document_ir import DOCX_MIME, read_docx
from .file_usage import inline_ids, profile_ids
from .models import Attachment, AttachmentReference, Content, ImportJob, PublicFileReuse, RevisionFile
from .schemas import FilePatch, OrderIn

router = APIRouter(prefix="/api/files", tags=["files"])
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".md", ".txt", ".docx"}


def attachment_path(attachment):
    path = (UPLOAD_DIR / attachment.storage_key).resolve()
    if not path.is_relative_to(UPLOAD_DIR.resolve()):
        raise HTTPException(400, "附件路径无效")
    return path


def file_view(db, a):
    value = serialize(a, exclude=("storage_key",))
    value["url"] = f"/api/files/{a.id}/download"
    refs = list(db.scalars(select(AttachmentReference).where(AttachmentReference.attachment_id == a.id)))
    value["references"] = [{"content_id": r.content_id, "public": r.public} for r in refs]
    value["import_count"] = db.scalar(
        select(func.count()).select_from(ImportJob).where(ImportJob.attachment_id == a.id)
    )
    value["import_count"] += sum(
        a.id in ids
        for ids in db.scalars(
            select(ImportJob.options["embedded_images"]).where(
                ImportJob.options["embedded_images"].is_not(None)
            )
        )
        if isinstance(ids, list)
    )
    value["public_reusable"] = db.get(PublicFileReuse, a.id) is not None
    value["profile_fields"] = [k for k, fid in profile_ids(get_settings(db)).items() if fid == a.id]
    value["revision_count"] = db.scalar(
        select(func.count()).select_from(RevisionFile).where(RevisionFile.attachment_id == a.id)
    )
    return value


def ensure_unused(db, a):
    uses = file_view(db, a)
    if any(uses[key] for key in ("references", "import_count", "revision_count", "profile_fields")):
        raise HTTPException(
            409,
            {
                "message": "请先解除当前引用；历史版本引用的附件会保留",
                "id": a.id,
                **{k: uses[k] for k in ("references", "import_count", "revision_count", "profile_fields")},
            },
        )


def upload_name(filename):
    name = Path((filename or "upload").replace("\\", "/")).name
    if not name or len(name) > 255:
        raise HTTPException(422, "文件名无效")
    return name


async def store_upload(db, upload, *, created_paths=None):
    name = upload_name(upload.filename)
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "支持PDF、PNG、JPEG、WebP、Markdown、TXT和DOCX文件")
    chunks = []
    size = 0
    while chunk := await upload.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "单个文件不能超过50MB")
        chunks.append(chunk)
    return store_bytes(db, name, b"".join(chunks), created_paths=created_paths)


def store_bytes(db, name, raw, *, created_paths=None):
    suffix = Path(name).suffix.lower()
    size = len(raw)
    if suffix not in ALLOWED_EXTENSIONS or size > MAX_UPLOAD_BYTES:
        raise HTTPException(422, "附件格式或大小不支持")
    if not raw:
        raise HTTPException(422, "文件为空")
    digest = hashlib.sha256(raw).hexdigest()
    existing = db.scalar(select(Attachment).where(Attachment.sha256 == digest))
    if existing:
        return existing
    mime = "text/plain"
    if suffix == ".pdf":
        if not raw[:1024].lstrip().startswith(b"%PDF-"):
            raise HTTPException(415, "文件内容不是有效PDF")
        try:
            reader = PdfReader(io.BytesIO(raw), strict=True)
            if reader.is_encrypted:
                raise ValueError("加密PDF不支持")
            count = len(reader.pages)
            if not 0 < count <= MAX_PDF_PAGES:
                raise ValueError("PDF页数应为1至200页")
        except Exception as exc:
            raise HTTPException(422, f"PDF无法读取：{str(exc)[:120]}") from exc
        mime = "application/pdf"
    elif suffix == ".docx":
        try:
            read_docx(io.BytesIO(raw))
        except (
            zipfile.BadZipFile,
            KeyError,
            ValueError,
            ParseError,
            DefusedXmlException,
            RuntimeError,
            OSError,
        ) as exc:
            raise HTTPException(422, "DOCX 无法解析，请检查文档格式及大小") from exc
        mime = DOCX_MIME
    elif suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        try:
            im = Image.open(io.BytesIO(raw))
            if im.format not in ("PNG", "JPEG", "WEBP"):
                raise ValueError("实际图片格式不支持")
            if im.width * im.height > 40_000_000:
                raise ValueError("图片像素超过4000万")
            mime = Image.MIME[im.format]
            expected = {"PNG": {".png"}, "JPEG": {".jpg", ".jpeg"}, "WEBP": {".webp"}}
            if suffix not in expected[im.format]:
                raise ValueError("扩展名与图片格式不一致")
            im.verify()
        except (
            UnidentifiedImageError,
            ValueError,
            OSError,
            SyntaxError,
            Image.DecompressionBombError,
        ) as exc:
            raise HTTPException(422, f"图片无法读取：{str(exc)[:120]}") from exc
    else:
        try:
            decoded = raw.decode("utf-8-sig")
            if "\x00" in decoded:
                raise ValueError("包含二进制字符")
        except (UnicodeError, ValueError) as exc:
            raise HTTPException(422, "文本文件须为有效UTF-8编码") from exc
        mime = "text/markdown" if suffix == ".md" else "text/plain"
    key = f"{uuid.uuid4().hex}{suffix}"
    path = UPLOAD_DIR / key
    path.write_bytes(raw)
    if created_paths is not None:
        created_paths.append(path)
    a = Attachment(name=name, storage_key=key, mime_type=mime, size=size, sha256=digest, is_public=False)
    db.add(a)
    db.flush()
    audit(db, "file.upload", "attachment", a.id, {"name": name, "size": size})
    return a


@router.post("", status_code=201)
async def upload_file(
    file: UploadFile = File(...), user=Depends(require_admin), db: Session = Depends(get_db)
):
    before = db.scalar(select(func.count()).select_from(Attachment))
    a = await store_upload(db, file)
    db.commit()
    result = file_view(db, a)
    result["duplicate"] = db.scalar(select(func.count()).select_from(Attachment)) == before
    return result


@router.get("")
def list_files(
    q: str = "",
    orphaned: bool = False,
    kind: Literal["image"] | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(40, ge=1, le=200),
    user=Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(Attachment)
    if q:
        stmt = stmt.where(Attachment.name.contains(q, autoescape=True))
    if kind == "image":
        stmt = stmt.where(Attachment.mime_type.startswith("image/"))
    if orphaned:
        stmt = stmt.where(
            ~Attachment.id.in_(select(AttachmentReference.attachment_id)),
            ~Attachment.id.in_(select(ImportJob.attachment_id)),
            ~Attachment.id.in_(select(RevisionFile.attachment_id)),
            ~Attachment.id.in_(list(profile_ids(get_settings(db)).values())),
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    return {
        "items": [
            file_view(db, a)
            for a in db.scalars(
                stmt.order_by(Attachment.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ],
        "total": total,
    }


@router.post("/batch-delete")
def batch_delete(payload: OrderIn, user=Depends(require_admin), db: Session = Depends(get_db)):
    files = [require_item(db, Attachment, i) for i in set(payload.ids)]
    for a in files:
        ensure_unused(db, a)
    paths = [attachment_path(a) for a in files]
    for a in files:
        audit(db, "file.delete", "attachment", a.id)
        db.delete(a)
    db.commit()
    for p in paths:
        p.unlink(missing_ok=True)
    return {"deleted": len(files)}


@router.get("/{id}/download")
def download_file(id: int, user=Depends(optional_admin), db: Session = Depends(get_db)):
    a = require_item(db, Attachment, id)
    if not user:
        if not a.is_public:
            raise HTTPException(404, "附件不存在")
        from .answer_models import AnswerEntry, AnswerRevision
        from .content import content_view

        candidate_ids = set(
            db.scalars(
                select(AttachmentReference.content_id).where(
                    AttachmentReference.attachment_id == id, AttachmentReference.public.is_(True)
                )
            )
        )
        if db.get(PublicFileReuse, id):
            candidate_ids.update(
                db.scalars(
                    select(AnswerEntry.question_id)
                    .join(
                        AnswerRevision,
                        (AnswerRevision.answer_entry_id == AnswerEntry.id)
                        & (AnswerRevision.revision_number == AnswerEntry.current_revision),
                    )
                    .join(RevisionFile, RevisionFile.answer_revision_id == AnswerRevision.id)
                    .where(
                        RevisionFile.attachment_id == id,
                        AnswerEntry.visibility == "public",
                        AnswerEntry.status == "approved",
                    )
                )
            )
        allowed = any(
            (c := db.get(Content, cid))
            and c.deleted_at is None
            and c.visibility == "public"
            and c.status == "published"
            and module_open(db, c.kind)
            and (c.kind != "interview" or c.extra.get("_published_summary"))
            and (
                id in inline_ids(content_view(db, c, public=True))
                or id in c.extra.get("_explicit_attachment_ids", [])
            )
            for cid in candidate_ids
        )
        settings = get_settings(db)
        if not allowed and not (id in profile_ids(settings).values() and settings["modules"].get("home")):
            raise HTTPException(404, "附件不存在")
    path = attachment_path(a)
    if not path.is_file():
        raise HTTPException(404, "附件文件不存在")
    disposition = (
        "inline" if a.mime_type.startswith("image/") or a.mime_type == "application/pdf" else "attachment"
    )
    return FileResponse(
        path,
        media_type=a.mime_type,
        filename=a.name,
        content_disposition_type=disposition,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/{id}")
def get_file(id: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    return file_view(db, require_item(db, Attachment, id))


@router.patch("/{id}")
def patch_file(id: int, payload: FilePatch, user=Depends(require_admin), db: Session = Depends(get_db)):
    a = require_item(db, Attachment, id)
    if payload.name is not None:
        if (
            "/" in payload.name
            or "\\" in payload.name
            or Path(payload.name).suffix.lower() != Path(a.name).suffix.lower()
        ):
            raise HTTPException(422, "重命名须保留文件扩展名，不能包含路径")
        a.name = payload.name
    if payload.is_public is not None:
        a.is_public = payload.is_public
        grant = db.get(PublicFileReuse, id)
        if payload.is_public and grant is None:
            db.add(PublicFileReuse(attachment_id=id))
        elif not payload.is_public and grant is not None:
            db.delete(grant)
        for ref in db.scalars(select(AttachmentReference).where(AttachmentReference.attachment_id == id)):
            ref.public = payload.is_public
    audit(db, "file.update", "attachment", id)
    db.commit()
    return file_view(db, a)


@router.delete("/{id}")
def delete_file(id: int, confirm: bool = False, user=Depends(require_admin), db: Session = Depends(get_db)):
    a = require_item(db, Attachment, id)
    ensure_unused(db, a)
    if not confirm:
        raise HTTPException(409, "永久删除附件需要确认")
    path = attachment_path(a)
    audit(db, "file.delete", "attachment", id)
    db.delete(a)
    db.commit()
    path.unlink(missing_ok=True)
    return {"ok": True}
