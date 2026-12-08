"""Authenticated document import, correction, draft preview and transactional commit."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Literal

import regex
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .auth import require_admin
from .common import audit
from .config import MAX_PDF_PAGES, MAX_UPLOAD_BYTES
from .db import get_db
from .document_ir import preview_path
from .import_answers import answer_progress, automatic_run
from .import_answers import router as import_answers_router
from .ingestion import Confirm as ReviewConfirm
from .ingestion import confirm, has_confirmed_review
from .models import Attachment, AttachmentReference, Category, Content, ImportJob
from .schemas import StrictModel

router = APIRouter(prefix="/api/import", tags=["import"], dependencies=[Depends(require_admin)])


v3 = APIRouter(prefix="/api/v3/imports", dependencies=[Depends(require_admin)])
v3.include_router(import_answers_router)


@v3.post("/{jid}/withdraw")
def withdraw(jid: int, db: Session = Depends(get_db), preview: bool = False, expected: str = ""):
    from .auto_import import withdraw as retire

    result = retire(db, jid, commit=False, preview=preview)
    return finish_withdraw(db, [result], preview, expected, batch=False)


def finish_withdraw(db, results, preview, expected, *, batch):
    from .ai_config import digest

    token = digest(results)
    counts = {key: sum(len(r[key]) for r in results) for key in ("removed", "protected")}
    if preview:
        db.rollback()
        return dict(**counts, expected=token)
    if expected and token != expected:
        db.rollback()
        raise HTTPException(409, "撤回范围已变化，请重新预览")
    db.commit()
    return counts if batch else results[0]


class CorrectIn(BaseModel):
    corrected_text: str | None = Field(default=None, max_length=2_000_000)
    pages: list[dict] | None = Field(default=None, max_length=MAX_PDF_PAGES)


class SplitIn(BaseModel):
    mode: Literal["heading", "numbered", "number", "qa", "regex", "manual", "note"] = "numbered"
    pattern: str | None = Field(default=None, max_length=500)
    text: str | None = Field(default=None, max_length=2_000_000)
    source_page: int | None = Field(default=None, ge=1, le=MAX_PDF_PAGES)


class DraftIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    body: str = Field(default="", max_length=1_000_000)
    answer: str = Field(default="", max_length=1_000_000)
    category_id: int | None = None
    tags: list[str] = Field(default_factory=list, max_length=30)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    source_page: int = Field(default=1, ge=1, le=MAX_PDF_PAGES)
    duplicate_id: int | None = None
    action: Literal["new", "skip", "update"] = "new"
    visibility: Literal["private", "public"] = "private"
    kind: Literal["question", "note"] = "question"


class DraftsIn(BaseModel):
    drafts: list[DraftIn] = Field(max_length=1000)


class ConfirmIn(BaseModel):
    model_config = {"extra": "forbid"}
    category_id: int | None = None
    tags: list[str] = Field(default_factory=list, max_length=30)
    skip_duplicates: bool = True
    kind: Literal["question", "note"] = "question"


class RetryIn(BaseModel):
    pages: list[int] = Field(default_factory=list, max_length=MAX_PDF_PAGES)
    failed_version: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


def _job(db: Session, job_id: int) -> ImportJob:
    job = db.get(ImportJob, job_id)
    if job is None:
        raise HTTPException(404, "导入任务不存在")
    return job


def _editable(job: ImportJob):
    if job.status not in ("ready", "failed", "cancelled"):
        raise HTTPException(409, "请先等待处理完成；已入库的任务不能再次修改")


_SUPER_SUBSCRIPT = "¹²³" + "".join(chr(n) for n in range(0x2070, 0x20A0))
_SUPER_SUBSCRIPT_SPLIT = re.compile("([" + _SUPER_SUBSCRIPT + "])")
_TECH_SYMBOLS = "+#-*/=%<>!&|^~\\_()[]{}:;,.\"'`\x1f"


def _normalized(text: str) -> str:
    # Technical symbols distinguish expressions, identifiers, versions and mathematical powers.
    parts = _SUPER_SUBSCRIPT_SPLIT.split(text)
    title = "".join(p if p in _SUPER_SUBSCRIPT else unicodedata.normalize("NFKC", p) for p in parts).strip()
    title = re.sub(r"^(?:>>\s*)?(?:第\s*\d+\s*题[：:]?|\d{1,4}(?:、|[.)]\s+))\s*", "", title)
    title = re.sub(r"(?<=\w)\s+(?=\w)|(?<=[+\-*/=!&|<>])\s+(?=[+\-*/=!&|<>])", "\x1f", title)
    return "".join(c for c in title if c.isalnum() or c in _TECH_SYMBOLS or c in _SUPER_SUBSCRIPT
                   or unicodedata.category(c) == "Sm").casefold()


def _duplicates(db: Session, *, questions_only=False) -> dict[str, int]:
    stmt = select(Content.id, Content.title).where(
        Content.kind.in_(["question"] if questions_only else ["question", "note"]),
        Content.deleted_at.is_(None),
    )
    if questions_only:
        # Match mark_duplicates, which uses the oldest exact title when several exist.
        stmt = stmt.order_by(Content.id.desc())
    return {_normalized(title): cid for cid, title in db.execute(stmt)}


def needs_copy(db, job):
    from .ingestion import extraction_jobs
    from .v2_models import ImportReview

    version = job.options.get("document_version")
    return bool(
        job.status == "imported"
        or job.drafts
        or job.options.get("correction_history")
        or db.get(ImportReview, job.id)
        or has_confirmed_review(db, job.id)
        or (version and db.scalar(extraction_jobs(job.id, version).limit(1)) is not None)
    )


def job_out(job: ImportJob, db: Session, *, detail: bool = True) -> dict:
    from .import_monitor import scopes

    attachment = db.get(Attachment, job.attachment_id)
    result = {
        "scopes": scopes(db, job),
        "id": job.id,
        "attachment_id": job.attachment_id,
        "filename": attachment.name if attachment else "源文件已删除",
        "status": job.status,
        "progress": job.progress,
        "error": job.error,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "result_ids": job.result_ids,
        "page_count": len(job.pages or []),
        "failed_pages": job.options.get("failed_pages", []),
        "options": job.options,
    }
    from .ai_models import AIJob
    from .ingestion import extraction_jobs
    from .v2_models import ImportReview

    version = job.options.get("document_version")
    latest = db.scalar(extraction_jobs(job.id, version).limit(1)) if version else None
    if latest:
        from sqlalchemy.orm import load_only

        run = db.get(
            AIJob,
            latest,
            options=[
                load_only(
                    AIJob.attempt,
                    AIJob.status,
                    AIJob.progress_done,
                    AIJob.progress_total,
                    AIJob.payload,
                    AIJob.error_code,
                )
            ],
        )
        review = db.get(ImportReview, job.id)
        original = automatic_run(db, job.id, version) if run.payload.get("replay_key") else None
        automatic = (original or run).payload.get("automatic_result", {})
        reviewer = (
            db.get(
                AIJob,
                run.payload["audit_job"],
                options=[
                    load_only(
                        AIJob.attempt,
                        AIJob.status,
                        AIJob.progress_done,
                        AIJob.progress_total,
                        AIJob.error_code,
                        AIJob.payload,
                    )
                ],
            )
            if run.payload.get("audit_job")
            else None
        )
        overlapping = (
            reviewer
            and reviewer.payload.get("source_stream")
            and run.status not in ("completed", "cancelled")
        )
        stage = run if overlapping or not reviewer else reviewer
        from collections import Counter

        from .formatting import revision_states

        format_rows = revision_states(db, job, review, include_generated=False)
        formats = Counter(state for state, _ in format_rows.values())
        formatting = formats["waiting"]
        waiting_format_jobs = [pending for state, pending in format_rows.values() if state == "waiting" and pending]
        running_format_jobs = (
            set(db.scalars(select(AIJob.id).where(AIJob.id.in_(waiting_format_jobs), AIJob.status == "running")))
            if waiting_format_jobs else set()
        )

        def stage_progress(task):
            children = task.payload.get("children", []) if task.payload.get("joining") else []
            states = list(db.scalars(select(AIJob.status).where(AIJob.id.in_(children)))) if children else []
            return dict(
                parallel_running=states.count("running"),
                parallel_queued=states.count("queued"),
                parallel_blocked=sum(v in ("failed", "interrupted", "paused", "cancelled") for v in states),
                parallel_delivered=len(task.payload.get("published_parts", [])),
                status=task.status,
                done=task.progress_done,
                total=task.progress_total,
            )

        result["extraction"] = dict(
            **stage_progress(stage),
            audit_progress=stage_progress(reviewer) if overlapping else None,
            review_revision=review.version if review and review.document_version == version else 0,
            formatting=formatting,
            format_running=sum(
                pending in running_format_jobs for state, pending in format_rows.values() if state == "waiting"
            ),
            format_passed=formats["passed"],
            format_review=formats["review"],
            id=stage.id,
            attempt=stage.attempt,
            stage="独立复核" if stage != run else "拆题",
            audit_requested=bool(run.payload.get("request", {}).get("audit_model")),
            generate_requested=bool(run.payload.get("request", {}).get("generate_missing")),
            extracting_done=run.progress_done,
            extracting_total=run.progress_total,
            error=stage.error_code,
            pending=len(review.drafts) + len(review.unassigned) - formatting if review else 0,
            unassigned=len(review.unassigned) if review and review.document_version == version else 0,
            automatic=len(automatic.get("created", [])),
            **answer_progress(db, automatic),
        )
        if detail:
            decisions = automatic.get("decisions", {})
            category_ids = {d["category_id"] for d in decisions.values()}
            names = (
                dict(
                    db.execute(select(Category.id, Category.name).where(Category.id.in_(category_ids))).all()
                )
                if category_ids
                else {}
            )
            result["extraction"]["decisions"] = {
                key: {**d, "category": names.get(d["category_id"]), "question_id": d.get("question_id")}
                for key, d in decisions.items()
            }
    if detail:
        from .ocr_replay import available, failed_in_scope

        result["ocr_replay_available"] = available(job, attachment)
        result["retriable_failed_pages"] = failed_in_scope(job)
        result["analysis_copies"] = list(
            db.scalars(
                select(ImportJob.id)
                .where(
                    ImportJob.options["retry_source_id"].as_integer() == job.id,
                    ImportJob.options["analysis_copy"].as_string().is_not(None),
                )
                .order_by(ImportJob.id.desc())
            )
        )
        result["retry_as_new"] = needs_copy(db, job)
        ids = job.result_ids or []
        items = (
            {
                cid: {"id": cid, "kind": kind, "title": title, "status": status}
                for cid, kind, title, status in db.execute(
                    select(Content.id, Content.kind, Content.title, Content.status).where(
                        Content.id.in_(ids), Content.deleted_at.is_(None)
                    )
                )
            }
            if ids
            else {}
        )
        result["result_items"] = [items[cid] for cid in ids if cid in items]
        result.update(
            raw_text=job.raw_text, corrected_text=job.corrected_text, pages=job.pages, drafts=job.drafts
        )
    return result


@router.get("")
@router.get("/")
def list_imports(
    db: Session = Depends(get_db), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)
):
    total = db.scalar(select(func.count()).select_from(ImportJob))
    jobs = db.scalars(select(ImportJob).order_by(ImportJob.id.desc()).offset(offset).limit(limit))
    return {"items": [job_out(j, db, detail=False) for j in jobs], "total": total}


def _new_import(db, attachment_id, **options):
    job = ImportJob(
        attachment_id=attachment_id,
        status="queued",
        options={"engine": "RapidOCR/ONNX Runtime CPU", **options},
    )
    db.add(job)
    db.flush()
    from .import_monitor import event

    event(db, job.id, "upload.received")
    audit(db, "import.enqueue", "import", job.id, {"attachment_id": attachment_id})
    return job


@router.post("")
@router.post("/")
async def enqueue_import(
    file: UploadFile = File(...), db: Session = Depends(get_db), x_intake_file: int | None = Header(None, ge=1)
):
    from .intake import require

    options = {"batch": require(db, x_intake_file).batch} if x_intake_file else {}
    return await store_import(db, file, options, x_intake_file)


@v3.post("")
async def automatic_upload(
    file: UploadFile,
    x_intake_file: int | None = Header(None, ge=1),
    model: str = Query(min_length=1, max_length=80),
    profile: str = Query(pattern="^[a-f0-9]{64}$"),
    batch: str = Query(pattern="^[a-f0-9-]{36}$"),
    budget: int | None = Query(None, ge=1000, le=20000000),
    parallel: bool = False,
    format_ai: bool = False,
    table_model: str | None = Query(None, max_length=80),
    table_profile: str | None = Query(None, max_length=64),
    reviewer: str | None = Query(None, max_length=80),
    reviewer_profile: str | None = Query(None, max_length=64),
    semantic_duplicates: bool = False,
    answer: str | None = Query(None, max_length=80),
    answer_profile: str | None = Query(None, max_length=64),
    db: Session = Depends(get_db),
):
    from .intake import validate

    table = {k: v for k, v in dict(table_model=table_model, table_profile=table_profile).items() if v is not None}
    options = dict(
        batch=batch,
        automatic_request=dict(
            parallel=parallel,
            format_ai=format_ai,
            **table,
            reviewer=reviewer,
            reviewer_profile=reviewer_profile,
            **({"semantic_duplicates": True} if semantic_duplicates else {}),
            model=model,
            profile=profile,
            budget=budget,
            answer=answer,
            answer_profile=answer_profile,
        ),
    )
    # A manifest may finish storing its private file even after authorization expires.
    if x_intake_file is None:
        validate(db, options)
    return await store_import(db, file, options, x_intake_file)


async def store_import(db, file, options, fid=None):
    from .files import store_upload

    if fid is not None:
        raw = await file.read(MAX_UPLOAD_BYTES + 1)
        return await run_in_threadpool(store_manifest_upload, db, fid, file.filename, options, raw)
    return register_import(db, await store_upload(db, file), options)


def store_manifest_upload(db, fid, filename, options, raw):
    from .files import store_bytes, upload_name
    from .intake import require
    from .scheduling import lock

    signature = hashlib.sha256(raw).hexdigest()
    lock(db)
    item = require(db, fid)
    if item.options != options or item.name != filename:
        raise HTTPException(409, "上传清单不匹配")
    if len(raw) != item.size or signature != item.sha256:
        raise HTTPException(409, "文件摘要与上传清单不同，请重新选择同一份文件")
    if item.import_id is not None:
        return {**job_out(db.get(ImportJob, item.import_id), db), "duplicate": item.duplicate}
    return register_import(db, store_bytes(db, upload_name(filename), raw), options, fid)


def register_import(db, attachment, options, fid=None):
    from .intake import attach

    previous = db.scalar(
        select(ImportJob)
        .where(
            ImportJob.attachment_id == attachment.id, ImportJob.options["analysis_copy"].as_string().is_(None)
        )
        .order_by(ImportJob.id.desc())
        .limit(1)
    )
    if previous:
        attach(db, fid, attachment, previous, True, options)
        db.commit()
        return {**job_out(previous, db), "duplicate": True}
    job = _new_import(db, attachment.id, **options)
    attach(db, fid, attachment, job, False, options)
    db.commit()
    return {**job_out(job, db), "duplicate": False}


@router.get("/{job_id}")
def read_import(job_id: int, db: Session = Depends(get_db)):
    return job_out(_job(db, job_id), db)


@router.get("/{job_id}/pages/{number}")
def preview_page(job_id: int, number: int, db: Session = Depends(get_db)):
    job = _job(db, job_id)
    if number < 1 or number > MAX_PDF_PAGES or not any(p["number"] == number for p in job.pages):
        raise HTTPException(404, "页面不存在")
    page = next(p for p in job.pages if p["number"] == number)
    path = preview_path(job_id, page)
    if not path.is_file():
        raise HTTPException(404, "该文档无图像预览")
    return FileResponse(
        path,
        media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.patch("/{job_id}")
def correct_import(job_id: int, data: CorrectIn, db: Session = Depends(get_db)):
    job = _job(db, job_id)
    _editable(job)
    history = list(job.options.get("correction_history", []))
    history.append({"text": job.corrected_text, "at": str(job.updated_at)})
    job.options = {**job.options, "correction_history": history[-15:]}
    if data.pages is not None:
        corrected = {}
        for page in data.pages:
            number = page.get("number")
            text = page.get("corrected_text")
            if not isinstance(number, int) or not isinstance(text, str) or len(text) > 500_000:
                raise HTTPException(422, "页面校对需要 number 和 corrected_text")
            corrected[number] = text
        job.pages = [
            {
                **page,
                "corrected_text": corrected.get(page["number"], page.get("corrected_text", page["text"])),
            }
            for page in job.pages
        ]
        job.corrected_text = "\n\n".join(page["corrected_text"] for page in job.pages)
    if data.corrected_text is not None:
        job.corrected_text = data.corrected_text
    db.commit()
    return job_out(job, db)


def split_document(
    text: str, mode: str, pattern: str | None = None, pages: list[dict] | None = None
) -> list[dict]:
    """Deterministic structural splitting with bounded regex execution.

    It is intentionally reviewable: a preview is never silently imported.
    """
    text = text.strip()
    if not text:
        return []
    if mode in ("note", "manual"):
        spans = [(0, len(text))]
    else:
        patterns = {
            "heading": r"(?m)^#{1,6}\s+.+$",
            "numbered": r"(?m)^\s*(?:\d{1,4}\s*[.、)）]|[一二三四五六七八九十百]+[、.]|第\s*\d+\s*题[:：]?)\s*\S.*$",
            "number": r"(?m)^\s*(?:\d{1,4}\s*[.、)）]|[一二三四五六七八九十百]+[、.])\s*\S.*$",
            "qa": r"(?mi)^\s*(?:Q(?:uestion)?\s*\d*\s*[:：.]|问(?:题)?\s*\d*\s*[:：])\s*.+$",
        }
        expression = pattern if mode == "regex" else patterns[mode]
        if not expression:
            raise ValueError("自定义模式需要分隔正则表达式")
        try:
            starts = [m.start() for m in regex.finditer(expression, text, timeout=0.2)]
        except (regex.error, TimeoutError) as exc:
            raise ValueError("正则无效或处理超时，请简化规则") from exc
        starts = sorted(set(starts))
        if not starts:
            spans = [(0, len(text))]
        else:
            spans = list(zip(starts, starts[1:] + [len(text)]))
        if len(spans) > 1000:
            raise ValueError("拆分超过 1000 条，请分批导入")
    offsets = []
    cursor = 0
    for page in pages or []:
        offsets.append((cursor, int(page["number"])))
        cursor += len(page.get("corrected_text", page["text"])) + 2
    drafts = []
    for start, end in spans:
        segment = text[start:end].strip()
        if not segment:
            continue
        first, _, remaining = segment.partition("\n")
        title = re.sub(
            r"^(?:#{1,6}\s*|\d{1,4}\s*[.、)）]\s*|(?:Q(?:uestion)?\s*\d*|问题?)\s*[:：.]\s*)",
            "",
            first,
            flags=re.IGNORECASE,
        ).strip()
        # A recognizable answer marker separates prose from the prompt.
        answer_match = re.search(r"(?mi)^\s*(?:A(?:nswer)?|答(?:案)?)\s*[:：]\s*", remaining)
        if answer_match:
            body = remaining[: answer_match.start()].strip()
            answer = remaining[answer_match.end() :].strip()
        else:
            body, answer = remaining.strip(), ""
        page_number = 1
        for offset, number in offsets:
            if offset <= start:
                page_number = number
        drafts.append(
            {
                "title": (title or "未命名题目")[:500],
                "body": segment if mode == "note" else body,
                "answer": answer,
                "source_page": page_number,
                "category_id": None,
                "tags": [],
                "difficulty": "medium",
                "visibility": "private",
                "kind": "note" if mode == "note" else "question",
                "duplicate_id": None,
                "action": "new",
            }
        )
    return drafts


@router.post("/{job_id}/split")
def split_import(job_id: int, data: SplitIn, db: Session = Depends(get_db)):
    job = _job(db, job_id)
    _editable(job)
    if job.options.get("failed_pages") and (
        data.mode not in ("manual", "note")
        or (data.text is None and not job.options.get("correction_history"))
    ):
        raise HTTPException(409, "部分页面识别失败。请重试失败页，或手动录入已核对的文字")
    text = data.text if data.text is not None else job.corrected_text or job.raw_text
    try:
        drafts = split_document(text, data.mode, data.pattern, job.pages)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    duplicate_titles = _duplicates(db)
    for draft in drafts:
        if data.mode == "manual" and data.source_page is not None:
            if job.pages and data.source_page not in {page["number"] for page in job.pages}:
                raise HTTPException(422, "选择的来源页面不存在")
            draft["source_page"] = data.source_page
        draft["duplicate_id"] = duplicate_titles.get(_normalized(draft["title"]))
    job.drafts = drafts
    job.options = {**job.options, "split_mode": data.mode, "split_pattern": data.pattern}
    db.commit()
    return job_out(job, db)


@router.patch("/{job_id}/drafts")
def edit_drafts(job_id: int, data: DraftsIn, db: Session = Depends(get_db)):
    job = _job(db, job_id)
    _editable(job)
    known = _duplicates(db)
    drafts = []
    for item in data.drafts:
        draft = item.model_dump()
        draft["duplicate_id"] = item.duplicate_id or known.get(_normalized(item.title))
        if any(len(tag) > 80 for tag in item.tags):
            raise HTTPException(422, "标签长度不能超过 80")
        drafts.append(draft)
    job.drafts = drafts
    db.commit()
    return job_out(job, db)


@router.post("/{job_id}/confirm")
def confirm_import(job_id: int, data: ReviewConfirm | ConfirmIn, db: Session = Depends(get_db)):
    from .content import create_content, update_content
    from .schemas import ContentIn, ContentPatch

    job = _job(db, job_id)
    if isinstance(data, ReviewConfirm):
        return confirm(db, job_id, data)
    from .v2_models import ImportReview

    if db.get(ImportReview, job_id):
        raise HTTPException(409, "此文件已有智能复核记录，请在智能复核中确认")
    if job.status == "imported":
        return {"id": job.id, "status": "imported", "result_ids": job.result_ids, "idempotent": True}
    _editable(job)
    if not job.drafts:
        raise HTTPException(422, "请先拆分并检查导入预览")
    claimed = db.execute(
        update(ImportJob)
        .where(ImportJob.id == job.id, ImportJob.status.in_(["ready", "failed", "cancelled"]))
        .values(status="importing")
    )
    if not claimed.rowcount:
        raise HTTPException(409, "该任务正在入库，请刷新")
    known = _duplicates(db)
    result_ids = []
    skipped = 0
    for raw in job.drafts:
        draft = DraftIn.model_validate(raw)
        if draft.action == "skip":
            skipped += 1
            continue
        category_id = draft.category_id or data.category_id
        if category_id is not None and not db.get(Category, category_id):
            raise HTTPException(422, "分类不存在，未写入任何题目")
        duplicate_id = draft.duplicate_id or known.get(_normalized(draft.title))
        if duplicate_id and draft.action != "update" and data.skip_duplicates:
            target = db.get(Content, duplicate_id)
            if not target or target.deleted_at is not None or _normalized(target.title) != _normalized(draft.title):
                raise HTTPException(409, "重复匹配已变化，请核对后取消‘跳过重复题目’再重试，或选择跳过该题")
            skipped += 1
            continue
        content = None
        if draft.action == "update":
            content = db.get(Content, duplicate_id) if duplicate_id else None
            if not content or content.deleted_at is not None or content.kind not in ("question", "note"):
                raise HTTPException(422, "更新目标不存在，未写入任何题目")
            if _normalized(content.title) != _normalized(draft.title):
                raise HTTPException(409, "更新目标与草稿不再同名，请选择跳过，或选择新建并取消‘跳过重复题目’")
            if content.visibility == "public" and content.status == "published":
                raise HTTPException(
                    409, "已发布的内容不能由导入草稿覆盖。请选择新建并关闭跳过重复项，或跳过该条。"
                )
        fields = {
            "title": draft.title,
            "body": draft.body,
            "answer": draft.answer,
            "category_id": category_id,
            "tags": list(dict.fromkeys(draft.tags + data.tags)),
            "difficulty": draft.difficulty,
            "source": f"导入附件 #{job.attachment_id}，第 {draft.source_page} 页",
            "extra": {
                "attachment_ids": [job.attachment_id],
                "source_page": draft.source_page,
                "import_job_id": job.id,
            },
            "attachment_ids": [job.attachment_id],
        }
        if content is None:
            content = create_content(
                db,
                ContentIn(
                    kind="note" if draft.kind == "note" or data.kind == "note" else "question",
                    visibility=draft.visibility,
                    status="draft",
                    **fields,
                ),
                reason="import",
            )
        else:
            fields["extra"] = {**content.extra, **fields["extra"]}
            fields["attachment_ids"] = list(
                set(fields["attachment_ids"])
                | set(
                    db.scalars(
                        select(AttachmentReference.attachment_id).where(
                            AttachmentReference.content_id == content.id
                        )
                    )
                )
            )
            update_content(db, content, ContentPatch(**fields), reason="import-update")
        existing_ref = db.scalar(
            select(AttachmentReference).where(
                AttachmentReference.attachment_id == job.attachment_id,
                AttachmentReference.content_id == content.id,
            )
        )
        if existing_ref is None:
            db.add(AttachmentReference(attachment_id=job.attachment_id, content_id=content.id, public=False))
        result_ids.append(content.id)
        known[_normalized(content.title)] = content.id
    job.status = "imported"
    job.result_ids = list(dict.fromkeys(result_ids))
    job.options = {**job.options, "skipped_count": skipped}
    audit(
        db,
        "import.confirm",
        "import",
        job.id,
        {"created_or_updated": len(job.result_ids), "skipped": skipped},
    )
    db.commit()
    return {
        "id": job.id,
        "status": job.status,
        "result_ids": job.result_ids,
        "skipped": skipped,
        "idempotent": False,
    }


@router.post("/{job_id}/cancel")
def cancel_import(job_id: int, db: Session = Depends(get_db)):
    job = _job(db, job_id)
    if job.status == "imported":
        raise HTTPException(409, "已入库任务不可取消")
    job.status = "cancelled"
    db.commit()
    return job_out(job, db)


@router.post("/{job_id}/retry")
def retry_import(job_id: int, data: RetryIn | None = None, db: Session = Depends(get_db)):
    from .ocr_replay import failed_in_scope
    from .scheduling import lock

    lock(db)
    job = _job(db, job_id)
    if job.status != "imported":
        _editable(job)
    if data and data.failed_version and (
        job.options.get("document_version") != data.failed_version or not job.options.get("failed_pages")
    ):
        raise HTTPException(409, "失败页已变化，请刷新后重试")
    plan = job.options.get("ocr_replay", {})
    defaults = failed_in_scope(job)
    if not defaults and plan and not plan.get("job_id"):
        defaults = plan["reidentify"]
    pages = sorted(set(data.pages)) if data and data.pages else defaults
    if any(page < 1 or page > MAX_PDF_PAGES for page in pages):
        raise HTTPException(422, "页码超出允许范围")
    if pages and job.pages and any(page > len(job.pages) for page in pages):
        raise HTTPException(422, "该页不存在")
    target = retry_recognition(db, job, pages)
    db.commit()
    return job_out(target, db)


class PageReplayIn(StrictModel):
    page: int = Field(ge=1, le=MAX_PDF_PAGES)
    expected: str = Field(pattern=r"^[0-9a-f]{64}$")


@v3.get("/{jid}/page-replay")
def preview_page_replay(jid: int, page: int = Query(ge=1, le=MAX_PDF_PAGES), db: Session = Depends(get_db)):
    from .ocr_replay import offer

    return offer(db, _job(db, jid), page)[0]


@v3.post("/{jid}/page-replay")
def confirm_page_replay(jid: int, data: PageReplayIn, db: Session = Depends(get_db)):
    from .ocr_replay import start
    from .scheduling import lock

    lock(db)
    receipt = start(db, _job(db, jid), data.page, data.expected)
    db.commit()
    return receipt


def retry_recognition(db, job, pages):
    if job.options.get("retry_job_id"):
        if job.options.get("retry_pages", []) != pages:
            raise HTTPException(409, "已创建其他范围的识别任务，请在新任务中选择页面")
        return _job(db, job.options["retry_job_id"])
    if needs_copy(db, job):
        child = _new_import(
            db,
            job.attachment_id,
            retry_source_id=job.id,
            force_pages=pages,
            embedded_images=job.options.get("embedded_images", []) if pages else [],
        )
        job.options = {**job.options, "retry_job_id": child.id, "retry_pages": pages}
        return child
    job.options = {
        **job.options,
        "force_pages": pages,
        "retry_count": int(job.options.get("retry_count", 0)) + 1,
    }
    job.options = {**job.options, "saved_pages": 0}
    job.status = "queued"
    job.progress = 0
    job.error = ""
    return job


def batch_files(db, batch, *, allow_empty=False):
    rows = list(
        db.scalars(
            select(ImportJob).where(ImportJob.options["batch"].as_string() == batch).order_by(ImportJob.id)
        )
    )
    if not rows and not allow_empty:
        raise HTTPException(404, "批次不存在")
    return rows


def batch_work(file):
    """Return whether file work is unfinished and whether dispatch can progress."""
    if file["status"] in ("queued", "processing", "importing"):
        return True, True
    extraction = file.get("extraction", {})
    if extraction.get("formatting") or extraction.get("waiting_answers"):
        return True, True
    unfinished = runnable = False
    for stage in (extraction, extraction.get("audit_progress") or {}):
        state = stage.get("status")
        if state in ("queued", "running", "paused", "interrupted"):
            unfinished = True
        if state in ("queued", "running") and (
            not stage.get("parallel_blocked") or stage.get("parallel_running") or stage.get("parallel_queued")
        ):
            runnable = True
    return unfinished, runnable


@v3.get("/batches/{batch}")
def batch_status(batch: str, db: Session = Depends(get_db)):
    from .import_monitor import scope
    from .intake import batch_uploads, view

    uploads = batch_uploads(db, batch)
    files = [job_out(j, db, detail=False) for j in batch_files(db, batch, allow_empty=True)]
    if not uploads and not files:
        raise HTTPException(404, "批次不存在")
    control = scope(db, f"batch:{batch}")
    remaining_uploads = sum(f.import_id is None for f in uploads)
    duplicates = sum(f.duplicate and f.import_id is not None for f in uploads)
    paused = stopped = running = unfinished = 0
    for file in files:
        file_state = file["scopes"][0]["state"]
        if file_state == "cancelled" or file["status"] == "cancelled":
            stopped += 1
            continue
        waiting, runnable = batch_work(file)
        unfinished += waiting
        paused += file_state == "paused" and waiting
        running += file_state == "active" and runnable
    active = control["state"] != "cancelled" and bool(remaining_uploads or unfinished)
    pending = sum(j.get("extraction", {}).get("pending", 0) + len(j["failed_pages"]) for j in files)
    created = sum(j.get("extraction", {}).get("automatic", 0) for j in files)
    if control["state"] == "cancelled":
        state = "已停止剩余处理"
    elif control["state"] == "paused":
        state = "暂停派发"
    elif running:
        state = "处理中"
    elif remaining_uploads:
        state = "等待上传"
    elif paused:
        state = "有文件暂停"
    elif not (pending or stopped) and all(
        f["status"] == "imported" and not f.get("extraction", {}).get("failed_answers") for f in files
    ):
        state = "已完成"
    elif duplicates or any(f["result_ids"] for f in files):
        state = "部分完成"
    elif stopped == len(files):
        state = "已停止剩余处理"
    else:
        state = "待处理"
    return dict(
        scope=control,
        uploads=[view(f) for f in uploads],
        remaining_uploads=remaining_uploads,
        duplicates=duplicates,
        files=files,
        paused_files=paused,
        stopped_files=stopped,
        active=active,
        pending=pending,
        created=created,
        state=state,
    )


@v3.post("/batches/{batch}/withdraw")
def withdraw_batch(batch: str, db: Session = Depends(get_db), preview: bool = False, expected: str = ""):
    from .auto_import import withdraw

    db.execute(
        update(ImportJob)
        .where(ImportJob.options["batch"].as_string() == batch)
        .values(updated_at=ImportJob.updated_at)
    )
    summary = batch_status(batch, db)
    if summary["active"]:
        raise HTTPException(409, "请先完成或取消批次中的任务")
    results = [
        withdraw(db, j["id"], commit=False, preview=preview)
        for j in sorted(summary["files"], key=lambda f: f["id"])
    ]
    return finish_withdraw(db, results, preview, expected, batch=True)


class Reanalyze(BaseModel):
    document_version: str = Field(pattern=r"^[a-f0-9]{32}$")
    expected_revision: int = Field(ge=1)
    first_page: int = Field(ge=1, le=MAX_PDF_PAGES)
    last_page: int = Field(ge=1, le=MAX_PDF_PAGES)
    model_id: str = Field(min_length=1, max_length=80)
    profile: str = Field(pattern=r"^[a-f0-9]{64}$")
    mode: Literal["fast", "standard", "precise"]
    operation: str = Field(min_length=8, max_length=80)


@v3.post("/{jid}/reanalyze")
def reanalyze(jid: int, data: Reanalyze, db: Session = Depends(get_db)):
    from .ai import profile_for
    from .ai_config import digest
    from .document_ir import fork_source
    from .ingestion import Analyze, queue_extraction
    from .scheduling import lock
    from .v2_models import ImportReview

    lock(db)
    original = _job(db, jid)
    review = db.get(ImportReview, jid)
    key = digest([jid, data.model_dump()])
    existing = db.scalar(select(ImportJob.id).where(ImportJob.options["analysis_copy"].as_string() == key))
    if existing:
        return {"import_id": existing}
    if (
        not review
        or review.version != data.expected_revision
        or original.status not in ("ready", "imported")
        or original.options.get("document_version") != data.document_version
    ):
        raise HTTPException(409, "文档或校对内容已变化，请刷新")
    if not data.first_page <= data.last_page <= len(original.pages):
        raise HTTPException(422, "请选择有效页码")
    if digest(profile_for(db, "text", data.model_id)) != data.profile:
        raise HTTPException(409, "模型配置已变化，请重新确认")
    child = fork_source(db, original, key=key)
    queue_extraction(
        db,
        child.id,
        Analyze(first_page=data.first_page, last_page=data.last_page, model_id=data.model_id, mode=data.mode),
    )
    audit(
        db,
        "import.reanalyze",
        "import",
        jid,
        {"copy": child.id, "first": data.first_page, "last": data.last_page},
    )
    db.commit()
    return {"import_id": child.id}
