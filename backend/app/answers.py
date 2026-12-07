"""Private answer library and the legacy question editor adapter."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy import String, and_, cast, delete, func, select, update
from sqlalchemy.orm import Session

from .ai_models import AIJob
from .answer_models import AnswerEntry, AnswerRevision, ExtraProject, QuestionReflection
from .auth import require_admin
from .common import audit, serialize
from .db import get_db
from .file_usage import inline_ids, record_files
from .models import Attachment, AuditLog, Content, ImportJob, PracticeSession, ReviewLog
from .schemas import StrictModel
from .v2_models import QuestionDocumentSource

router = APIRouter(prefix="/api/answers", tags=["answers"], dependencies=[Depends(require_admin)])
v3 = APIRouter(prefix="/api/v3/answers", dependencies=[Depends(require_admin)])
AnswerType = Literal["source", "ai", "project", "personal"]
LABELS = {"source": "原始答案", "ai": "AI 参考答案", "project": "项目答案", "personal": "我的答案"}
LEGACY = {
    "body_md": "answer",
    "oral_md": "oral_answer",
    "explanation_md": "explanation",
    "pitfalls_md": "pitfalls",
}
PUBLIC = {"body_md": "answer", "oral_md": "oral_answer", "explanation_md": "explanation"}


def require_content(db, ident, kind):
    row = db.get(Content, ident) if ident else None
    if not row or row.kind != kind or row.deleted_at is not None:
        raise HTTPException(404, "题目或项目不存在")
    return row


def entries_stmt(qid):
    return (
        select(AnswerEntry, AnswerRevision)
        .join(
            AnswerRevision,
            and_(
                AnswerRevision.answer_entry_id == AnswerEntry.id,
                AnswerRevision.revision_number == AnswerEntry.current_revision,
            ),
        )
        .where(AnswerEntry.question_id == qid)
    )


@router.get("/{qid}/document-sources")
def document_sources(
    qid: int,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    require_content(db, qid, "question")
    source = QuestionDocumentSource
    rows = db.execute(
        select(source, Attachment)
        .join(ImportJob, ImportJob.id == source.import_id)
        .join(Attachment, Attachment.id == ImportJob.attachment_id)
        .where(source.question_id == qid)
        .order_by(source.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = [
        {
            "id": s.id,
            "citations": s.citations,
            "document_id": s.import_id,
            "document_version": s.document_version,
            "attachment_id": a.id,
            "file_sha256": a.sha256,
            "filename": a.name,
            "question_block_ids": s.question_block_ids,
            "answer_block_ids": s.answer_block_ids,
            "pages": sorted({int(b.split("-")[0][1:]) for b in s.question_block_ids + s.answer_block_ids}),
        }
        for s, a in rows
    ]
    total = db.scalar(select(func.count(source.id)).where(source.question_id == qid))
    return {"items": items, "total": total}


def get_entry(db, qid, ident):
    pair = db.execute(entries_stmt(qid).where(AnswerEntry.id == ident)).first()
    if not pair:
        raise HTTPException(404, "答案不存在")
    return pair


def followup_text(nodes):
    return "\n".join(x if isinstance(x, str) else str(x.get("question", "")) for x in nodes)


def public_answer(db, qid):
    row = db.execute(
        entries_stmt(qid).where(AnswerEntry.visibility == "public", AnswerEntry.status == "approved")
    ).first()
    rev = row[1] if row else None
    return {
        **{v: getattr(rev, k, "") for k, v in PUBLIC.items()},
        "followups": followup_text(rev.followups) if rev else "",
    }


def refresh_index(db, qid):
    from .content import index_content

    db.flush()
    index_content(db, db.get(Content, qid))


def save_answer(
    db,
    question_id,
    answer_type,
    body_md,
    *,
    entry_id=None,
    expected_revision=None,
    label="",
    oral_md="",
    explanation_md="",
    pitfalls_md="",
    followups=None,
    provenance=None,
    project_id=None,
    origin_kind="manual",
    created_by="user",
    ai_run_id=None,
    status="draft",
    source_fingerprint=None,
):
    question = require_content(db, question_id, "question")
    if answer_type not in LABELS or ((answer_type == "project") != (project_id is not None)):
        raise HTTPException(422, "答案类型或项目不匹配")
    if project_id is not None:
        require_content(db, project_id, "project")
    if created_by == "ai" and (answer_type not in ("ai", "project") or not ai_run_id or status != "draft"):
        raise HTTPException(422, "模型结果必须是可追溯的独立草稿")
    previous = None
    if entry_id is None and source_fingerprint:
        prior = db.execute(
            entries_stmt(question_id).where(AnswerEntry.source_fingerprint == source_fingerprint)
        ).first()
        if prior:
            if prior[0].answer_type != answer_type or prior[0].project_id != project_id:
                raise HTTPException(409, "来源标识冲突")
            return prior[1]
    if entry_id:
        entry, previous = get_entry(db, question_id, entry_id)
        if entry.answer_type != answer_type or entry.project_id != project_id:
            raise HTTPException(409, "不能改变答案类型或所属项目")
        if entry.locked or expected_revision != entry.current_revision:
            raise HTTPException(409, "答案已锁定或版本过期，请刷新后重试")
        if created_by == "ai" and (entry.status != "draft" or previous.created_by != "ai"):
            raise HTTPException(409, "人工维护的答案需要另存为草稿")
        # The uniqueness constraint also detects concurrent appends from the worker.
        entry.current_revision += 1
        if entry.visibility == "public":
            entry.visibility = "private"
    else:
        entry = AnswerEntry(
            question_id=question_id,
            answer_type=answer_type,
            project_id=project_id,
            label=label or LABELS[answer_type],
            origin_kind=origin_kind,
            source_fingerprint=source_fingerprint,
            current_revision=1,
            status=status,
        )
        db.add(entry)
        db.flush()
    rev = AnswerRevision(
        answer_entry_id=entry.id,
        revision_number=entry.current_revision,
        parent_revision_id=previous.id if previous else None,
        body_md=body_md,
        oral_md=oral_md,
        explanation_md=explanation_md,
        pitfalls_md=pitfalls_md,
        followups=followups or [],
        provenance=provenance or {},
        created_by=created_by,
        ai_run_id=str(ai_run_id) if ai_run_id is not None else None,
    )
    db.add(rev)
    record_files(
        db, rev, inline_ids([body_md, oral_md, explanation_md, pitfalls_md, followups or []]), answer=True
    )
    if entry.source_fingerprint == "legacy":
        for key, field in LEGACY.items():
            setattr(question, field, getattr(rev, key))
        question.followups = followup_text(rev.followups)
    refresh_index(db, question_id)
    return rev


def sync_legacy(db, c, *, create=False, reason="save"):
    if c.kind != "question":
        return
    values = {k: getattr(c, v) for k, v in LEGACY.items()}
    values["followups"] = [c.followups] if c.followups else []
    result = db.execute(entries_stmt(c.id).where(AnswerEntry.source_fingerprint == "legacy")).first()
    if result and all(getattr(result[1], k) == v for k, v in values.items()):
        return
    if not result and not any(values.values()):
        return
    provenance = {"origin": "legacy_editor", "content_id": c.id}
    if reason.startswith("import"):
        provenance.update(
            source=c.source,
            attachment_ids=(c.extra or {}).get("attachment_ids", []),
            page=(c.extra or {}).get("source_page"),
        )
    rev = save_answer(
        db,
        c.id,
        "source",
        **values,
        source_fingerprint="legacy",
        label="参考答案",
        origin_kind=provenance["origin"],
        provenance=provenance,
        status="approved",
        entry_id=result[0].id if result else None,
        expected_revision=result[0].current_revision if result else None,
    )
    if create and c.visibility == "public" and c.status == "published":
        db.get(AnswerEntry, rev.answer_entry_id).visibility = "public"


class NewPersonal(StrictModel):
    body_md: str = Field(min_length=1, max_length=1_000_000)
    label: str = Field(default="我的答案", max_length=200)


class EditBody(StrictModel):
    body_md: str = Field(min_length=1, max_length=1_000_000)
    expected_revision: int = Field(ge=1)


class Preference(StrictModel):
    expected_revision: int = Field(ge=1)
    visibility: Literal["private", "public"] | None = None
    status: Literal["draft", "approved", "archived"] | None = None
    stars: int | None = Field(None, ge=0, le=5, strict=True)
    project_ids: list[int] | None = Field(None, min_length=1, max_length=100)
    preferred: bool | None = None
    locked: bool | None = None


class RestoreRevision(StrictModel):
    expected_revision: int = Field(ge=1)
    revision_id: int = Field(ge=1)


class ReflectionIn(StrictModel):
    body_md: str = Field(min_length=1, max_length=100_000)
    practice_session_id: int | None = None
    review_log_id: int | None = None
    referenced_answer_revision_id: int | None = None


def revision_kwargs(rev):
    return {
        k: getattr(rev, k)
        for k in ("body_md", "oral_md", "explanation_md", "pitfalls_md", "followups", "provenance")
    }


@router.get("/{question_id}")
def library(question_id: int, db: Session = Depends(get_db)):
    require_content(db, question_id, "question")
    links = {}
    for eid, pid in db.execute(
        select(ExtraProject.entry_id, ExtraProject.project_id)
        .join(AnswerEntry)
        .where(AnswerEntry.question_id == question_id)
    ):
        links.setdefault(eid, []).append(pid)
    entries = [
        {
            **serialize(e),
            "project_ids": ([e.project_id] + links.get(e.id, []) if e.project_id else []),
            "current": serialize(r),
        }
        for e, r in db.execute(
            entries_stmt(question_id).order_by(
                AnswerEntry.stars.desc(), AnswerEntry.updated_at.desc(), AnswerEntry.id.desc()
            )
        )
    ]
    reflections = db.scalars(
        select(QuestionReflection)
        .where(QuestionReflection.question_id == question_id)
        .order_by(QuestionReflection.id.desc())
        .limit(250)
    )
    return {"entries": entries, "reflections": [serialize(r) for r in reflections]}


@router.get("/{question_id}/reflections")
def reflection_history(question_id: int, offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    require_content(db, question_id, "question")
    rows = db.scalars(
        select(QuestionReflection)
        .where(QuestionReflection.question_id == question_id)
        .order_by(QuestionReflection.id.desc())
        .offset(offset)
        .limit(250)
    )
    return [serialize(r) for r in rows]


@router.post("/{question_id}/personal", status_code=201)
def create_personal(question_id: int, data: NewPersonal, db: Session = Depends(get_db)):
    rev = save_answer(db, question_id, "personal", data.body_md, label=data.label, status="approved")
    db.commit()
    return serialize(rev)


@router.get("/{question_id}/entries/{entry_id}/history")
def history(question_id: int, entry_id: int, db: Session = Depends(get_db)):
    require_content(db, question_id, "question")
    get_entry(db, question_id, entry_id)
    return [
        serialize(r)
        for r in db.scalars(
            select(AnswerRevision)
            .where(AnswerRevision.answer_entry_id == entry_id)
            .order_by(AnswerRevision.revision_number.desc())
        )
    ]


def edit_revision(db, e, rev, expected, overrides):
    fields = {**revision_kwargs(rev), **overrides}
    return save_answer(
        db,
        e.question_id,
        e.answer_type,
        **fields,
        entry_id=e.id,
        project_id=e.project_id,
        expected_revision=expected,
        status=e.status,
    )


@router.post("/{question_id}/entries/{entry_id}/revisions")
def edit(question_id: int, entry_id: int, data: EditBody, db: Session = Depends(get_db)):
    e, rev = get_entry(db, question_id, entry_id)
    created = edit_revision(db, e, rev, data.expected_revision, {"body_md": data.body_md})
    db.commit()
    return serialize(created)


@router.post("/{question_id}/entries/{entry_id}/restore")
def restore(question_id: int, entry_id: int, data: RestoreRevision, db: Session = Depends(get_db)):
    e, _ = get_entry(db, question_id, entry_id)
    rev = db.get(AnswerRevision, data.revision_id)
    if not rev or rev.answer_entry_id != e.id:
        raise HTTPException(404, "版本不存在")
    created = edit_revision(
        db, e, rev, data.expected_revision, {"provenance": {**rev.provenance, "restored_revision_id": rev.id}}
    )
    db.commit()
    return serialize(created)


@router.patch("/{question_id}/entries/{entry_id}")
def preferences(question_id: int, entry_id: int, data: Preference, db: Session = Depends(get_db)):
    require_content(db, question_id, "question")
    e, _ = get_entry(db, question_id, entry_id)
    if e.current_revision != data.expected_revision:
        raise HTTPException(409, "答案已更新，请重新加载")
    if data.visibility == "public" and (
        e.answer_type == "project" or (data.status or e.status) != "approved"
    ):
        raise HTTPException(422, "仅可公开已确认的非项目答案")
    if data.stars is not None:
        e.stars = data.stars
    if data.project_ids is not None:
        if e.answer_type != "project" or e.project_id not in data.project_ids:
            raise HTTPException(422, "请保留原始关联项目")
        update_projects(db, e.id, e.project_id, data.project_ids)
    if data.preferred:
        db.execute(update(AnswerEntry).where(AnswerEntry.question_id == question_id).values(preferred=False))
    if data.visibility == "public":
        db.execute(
            update(AnswerEntry).where(AnswerEntry.question_id == question_id).values(visibility="private")
        )
    for key in ("preferred", "locked", "status", "visibility"):
        if (value := getattr(data, key)) is not None:
            setattr(e, key, value)
    if e.status != "approved":
        e.visibility = "private"
    if e.status == "archived":
        e.preferred = False
    refresh_index(db, question_id)
    db.commit()
    return serialize(e)


@router.post("/{question_id}/reflections", status_code=201)
def add_reflection(question_id: int, data: ReflectionIn, db: Session = Depends(get_db)):
    require_content(db, question_id, "question")
    if data.practice_session_id is not None:
        session = db.get(PracticeSession, data.practice_session_id)
        if not session or question_id not in session.question_ids:
            raise HTTPException(422, "练习不包含此题目")
    if data.review_log_id is not None:
        log = db.get(ReviewLog, data.review_log_id)
        if not log or log.content_id != question_id:
            raise HTTPException(422, "评价不属于此题目")
    if data.referenced_answer_revision_id is not None:
        rev = db.get(AnswerRevision, data.referenced_answer_revision_id)
        if not rev or db.get(AnswerEntry, rev.answer_entry_id).question_id != question_id:
            raise HTTPException(422, "答案版本不属于此题目")
    rec = QuestionReflection(question_id=question_id, **data.model_dump())
    db.add(rec)
    refresh_index(db, question_id)
    db.commit()
    return serialize(rec)


@router.get("/{question_id}/export")
def export(
    question_id: int,
    answer_type: AnswerType | Literal["reference"] | None = None,
    format: Literal["json", "markdown"] = "json",
    include_evidence: bool = False,
    db: Session = Depends(get_db),
):
    require_content(db, question_id, "question")
    stmt = entries_stmt(question_id)
    if answer_type == "reference":
        stmt = stmt.where(AnswerEntry.answer_type.in_(["source", "ai"]))
    elif answer_type:
        stmt = stmt.where(AnswerEntry.answer_type == answer_type)
    rows, chunks = [], []
    for e, _ in db.execute(stmt):
        versions = history(question_id, e.id, db)
        if not include_evidence:
            for r in versions:
                r.pop("provenance", None)
        rows.append({**serialize(e), "revisions": versions})
        chunks.append("## " + e.label)
        for r in versions:
            chunks.extend(
                [f"### v{r['revision_number']}", *[r[k] for k in LEGACY], followup_text(r["followups"])]
            )
    reflections = [
        serialize(r)
        for r in db.scalars(select(QuestionReflection).where(QuestionReflection.question_id == question_id))
    ]
    if format == "markdown":
        chunks.extend(["## 学习感悟", *(r["body_md"] for r in reflections)])
        return Response("\n\n".join(filter(None, chunks)), media_type="text/markdown; charset=utf-8")
    return {"question_id": question_id, "entries": rows, "reflections": reflections}


def rejection(job_id):
    return select(AuditLog.id).where(
        AuditLog.action == "suggestion.reject", AuditLog.entity_id == cast(job_id, String)
    )


def accepted_revision(job_id):
    return AnswerRevision.provenance["suggestion_job_id"].as_integer() == job_id


@router.get("/{question_id}/suggestions")
def pending_suggestions(question_id: int, offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    require_content(db, question_id, "question")
    # Historical jobs use the same revision provenance and rejection audit as new ones.
    accepted = select(AnswerRevision.id).where(accepted_revision(AIJob.id))
    rows = (
        db.execute(
            select(
                AIJob.id,
                AIJob.status,
                AIJob.created_at,
                AIJob.payload["entry_id"].as_integer().label("entry_id"),
                AIJob.payload["expected_revision"].as_integer().label("expected_revision"),
                AIJob.results[0]["body_md"].as_string().label("body_md"),
            )
            .where(
                AIJob.kind == "personal_suggestion",
                AIJob.payload["question_id"].as_integer() == question_id,
                AIJob.status.in_(("queued", "running", "paused", "interrupted", "completed")),
                ~accepted.exists(),
                ~rejection(AIJob.id).exists(),
            )
            .order_by(AIJob.id.desc())
            .offset(offset)
            .limit(2)
        )
        .mappings()
        .all()
    )
    return {"item": dict(rows[0]) if rows else None, "has_more": len(rows) > 1}


def suggestion_job(db, question_id, job_id):
    require_content(db, question_id, "question")
    job = db.get(AIJob, job_id)
    if not job or job.kind != "personal_suggestion" or job.payload.get("question_id") != question_id:
        raise HTTPException(404, "整理建议不存在")
    return job


@router.post("/{question_id}/suggestions/{job_id}/accept")
def accept_suggestion(question_id: int, job_id: int, db: Session = Depends(get_db)):
    job = suggestion_job(db, question_id, job_id)
    if db.scalar(rejection(job_id).limit(1)):
        raise HTTPException(409, "建议已拒绝")
    prior = db.scalar(
        select(AnswerRevision)
        .join(AnswerEntry)
        .where(
            AnswerEntry.question_id == question_id,
            AnswerEntry.answer_type == "personal",
            accepted_revision(job_id),
            AnswerRevision.provenance["restored_revision_id"].as_integer().is_(None),
        )
        .order_by(AnswerRevision.id)
    )
    if prior:
        return serialize(prior)
    if job.status != "completed" or not job.results or not job.results[0].get("body_md"):
        raise HTTPException(409, "建议尚未完成")
    entry_id = job.payload.get("entry_id")
    if not entry_id and db.scalar(
        select(AnswerEntry.id)
        .where(
            AnswerEntry.question_id == question_id,
            AnswerEntry.answer_type == "personal",
            AnswerEntry.status != "archived",
        )
        .limit(1)
    ):
        raise HTTPException(409, "生成建议后已新增个人答案，请重新生成")
    reflection_ids = set(job.payload.get("reflection_ids", []))
    refs = list(
        db.scalars(
            select(QuestionReflection).where(
                QuestionReflection.id.in_(reflection_ids), QuestionReflection.question_id == question_id
            )
        )
    )
    if len(refs) != len(reflection_ids) or any(r.incorporated_into_revision_id for r in refs):
        raise HTTPException(409, "所选感悟已变更或已采纳，请重新生成")
    rev = save_answer(
        db,
        question_id,
        "personal",
        job.results[0]["body_md"],
        entry_id=entry_id,
        expected_revision=job.payload.get("expected_revision"),
        status="approved",
        provenance={"suggestion_job_id": job_id, "reflection_ids": sorted(reflection_ids)},
    )
    for ref in refs:
        ref.incorporated_into_revision_id = rev.id
    db.commit()
    return serialize(rev)


@router.post("/{question_id}/suggestions/{job_id}/reject")
def reject_suggestion(question_id: int, job_id: int, db: Session = Depends(get_db)):
    suggestion_job(db, question_id, job_id)
    if db.scalar(select(AnswerRevision.id).where(accepted_revision(job_id)).limit(1)):
        raise HTTPException(409, "建议已采纳")
    if not db.scalar(rejection(job_id).limit(1)):
        audit(db, "suggestion.reject", "ai_job", job_id)
        db.commit()
    return {"status": "rejected"}


class ManualAnswer(NewPersonal):
    kind: Literal["source", "personal", "project"]
    project_ids: list[int] = Field(default_factory=list, max_length=100)


def update_projects(db, eid, primary, ids):
    extra = set(ids) - {primary}
    for pid in extra:
        require_content(db, pid, "project")
    db.execute(delete(ExtraProject).where(ExtraProject.entry_id == eid))
    db.add_all(ExtraProject(entry_id=eid, project_id=pid) for pid in extra)


@v3.post("/{question_id}", status_code=201)
def manual(question_id: int, data: ManualAnswer, db: Session = Depends(get_db)):
    if (
        (data.kind == "project") != bool(data.project_ids)
        or not data.body_md.strip()
        or not data.label.strip()
    ):
        raise HTTPException(422, "请填写答案、名称并为项目答案选择项目")
    primary = data.project_ids[0] if data.project_ids else None
    rev = save_answer(
        db, question_id, data.kind, data.body_md, label=data.label, project_id=primary, status="approved"
    )
    if primary:
        update_projects(db, rev.answer_entry_id, primary, data.project_ids)
    db.commit()
    return {"id": rev.answer_entry_id}
