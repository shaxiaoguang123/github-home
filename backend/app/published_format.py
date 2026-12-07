"""Recheck a confirmed import field without writing to the question library."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import markdown_checks as md
from .ai import enqueue, profile_for
from .ai_config import Strict, digest
from .ai_models import AIJob
from .auth import require_admin
from .db import get_db
from .formatting import FormatField, Verdict, allowed_images, edit_fields, existing_field
from .import_monitor import event
from .scheduling import lock
from .source_audit import source_target
from .v2_models import FormatRevision, QuestionDocumentSource

router = APIRouter(prefix="/api/v3/imports", dependencies=[Depends(require_admin)])
path = "/{jid}/format/{rid}/published-recheck"
ACTIVE = {"queued", "running", "paused", "interrupted"}


def target(db, jid, rid, field):
    r = db.get(FormatRevision, rid)
    if not r or r.import_id != jid or not r.question_id or r.source.get("generated") or r.state != "passed":
        raise HTTPException(404, "已入库的整理记录不存在")
    sources = db.scalars(
        select(QuestionDocumentSource).where(
            QuestionDocumentSource.question_id == r.question_id,
            QuestionDocumentSource.import_id == jid,
            QuestionDocumentSource.document_version == r.document_version,
        )
    )
    link = next(
        (
            s
            for s in sources
            if s.question_block_ids == r.source["question_blocks"]
            and s.answer_block_ids == r.source["answer_blocks"]
        ),
        None,
    )
    if not link:
        raise HTTPException(409, "已入库题的原文关联已变化")
    q, _, answer, _ = source_target(db, r.question_id, link.id)
    if field == "answer" and not answer:
        raise HTTPException(409, "当前题没有与该资料绑定的来源答案")
    entry = answer.answer_entry_id if field == "answer" else 0
    q, owner, current, saved = existing_field(db, q.id, entry)
    expected = digest([rid, link.id, field, q.title, q.version, entry, saved])
    return q, owner, current, saved, expected


def jobs(jid, rid, field):
    return (
        select(AIJob)
        .where(
            AIJob.kind == "format",
            AIJob.payload["import_id"].as_integer() == jid,
            AIJob.payload["published_revision"].as_integer() == rid,
            AIJob.payload["field"].as_string() == field,
        )
        .order_by(AIJob.id.desc())
    )


def current(db, job):
    p = job.payload
    try:
        return target(db, p["import_id"], p["published_revision"], p["field"])[-1] == p["expected"]
    except HTTPException:
        return False


@router.get(path)
def preview(jid: int, rid: int, field: FormatField = "stem", db: Session = Depends(get_db)):
    q, _, _, saved, expected = target(db, jid, rid, field)
    try:
        profile = profile_for(db, "text")
    except HTTPException as exc:
        if exc.status_code not in (409, 422):
            raise
        profile = None
    history = []
    for job in db.scalars(jobs(jid, rid, field).limit(8)):
        proposal = job.results[0].get("proposal") if job.results else None
        superseded = job.payload["expected"] != expected
        history.append(
            dict(
                id=job.id,
                status=job.status,
                error=job.error_code,
                previous=job.units[0]["fields"][field],
                proposal=proposal,
                superseded=superseded,
                applied=bool(job.payload.get("format_adopted")),
            )
        )
    return dict(
        title=q.title,
        saved=saved,
        expected=expected,
        history=history,
        model=dict(
            id=profile["model_id"], destination=profile["provider"]["base_url"], profile=digest(profile)
        )
        if profile
        else None,
        available=0 < len(saved["source"]) <= 60000 and bool(saved["source"].strip()),
    )


class RequestCheck(Strict):
    field: FormatField
    expected: str = Field(pattern=r"^[a-f0-9]{64}$")
    profile: str = Field(pattern=r"^[a-f0-9]{64}$")
    operation: str = Field(min_length=8, max_length=80)


@router.post(path)
def request_check(jid: int, rid: int, data: RequestCheck, db: Session = Depends(get_db)):
    lock(db)
    operation = digest([jid, rid, data.model_dump()])
    query = jobs(jid, rid, data.field)
    previous = db.scalar(query.where(AIJob.payload["operation"].as_string() == operation))
    if previous:
        return {"job_id": previous.id}
    q, _, _, saved, expected = target(db, jid, rid, data.field)
    if expected != data.expected:
        raise HTTPException(409, "题目或答案版本已变化，请重新确认发送内容")
    profile = profile_for(db, "text")
    if data.profile != digest(profile):
        raise HTTPException(409, "模型配置已变化，请重新确认")
    if db.scalar(query.where(AIJob.status.in_(ACTIVE)).limit(1)):
        raise HTTPException(409, "已有未结束的复查，请先处理该任务")
    source = saved["source"]
    if not source.strip() or len(source) > 60000:
        raise HTTPException(422, "所选字段为空或过长，请在编辑器处理")
    schema = Verdict.model_json_schema()
    schema["$defs"]["Edit"]["properties"]["field"]["enum"] = [data.field]
    job = enqueue(
        db,
        kind="format",
        role="text",
        model_id=profile["id"],
        prompt_group="markdown_repair",
        import_unlimited=True,
        units=[
            dict(
                title=q.title,
                fields={data.field: source},
                issues=[],
                output_schema=schema,
                _contract="仅复查发送的一个 Markdown 字段。保留已保存的表述、代码、公式、图片及出处。"
                "不得推断未提供的资料。只能返回该字段的排版操作；内容差异标记待审。",
            )
        ],
        payload=dict(
            import_id=jid,
            published_revision=rid,
            field=data.field,
            expected=expected,
            operation=operation,
        ),
    )
    event(db, jid, "format.published_queued", job=job.id, revision=rid, field=data.field)
    db.commit()
    return {"job_id": job.id}


def apply(db, job, result):
    if "proposal" in result or "validation" in result:
        raise ValueError("reserved_result_field")
    verdict = Verdict.model_validate(result)
    field = job.payload["field"]
    if any(edit.field != field for edit in verdict.edits) or bool(verdict.edits) != (
        verdict.decision == "repair"
    ):
        raise ValueError("unexpected_edits")
    source = job.units[0]["fields"][field]
    draft, manual = edit_fields(dict(stem="", answer="") | {field: source}, verdict.edits)
    if len(draft[field]) > 64000:
        raise ValueError("proposal_too_large")
    issues = md.check_many([draft], allowed_images(db, None, draft))[0]
    result["proposal"] = dict(
        draft=draft[field],
        reason=verdict.reason,
        issues=issues,
        decision=verdict.decision,
        applicable=not manual and not issues and verdict.decision == "repair" and source != draft[field],
    )
    if not current(db, job):
        result["validation"] = "superseded"


@router.post(path + "/{job_id}/adopt")
def adopt(jid: int, rid: int, job_id: int, db: Session = Depends(get_db)):
    from .answers import edit_revision
    from .content import update_content
    from .schemas import ContentPatch

    lock(db)
    job = db.get(AIJob, job_id)
    if (
        not job
        or job.kind != "format"
        or (job.payload.get("import_id"), job.payload.get("published_revision")) != (jid, rid)
    ):
        raise HTTPException(404, "复查记录不存在")
    if job.payload.get("format_adopted"):
        return {"saved": True}
    proposal = job.results[0].get("proposal") if job.status == "completed" and job.results else None
    if not proposal or not proposal["applicable"] or job.results[0].get("validation") == "superseded":
        raise HTTPException(409, "当前建议需人工核对或没有可采用的排版")
    q, entry, revision, saved, expected = target(db, jid, rid, job.payload["field"])
    if expected != job.payload["expected"] or saved["locked"]:
        raise HTTPException(409, "正文或答案已变化或锁定，请重新复查")
    if entry:
        edit_revision(db, entry, revision, saved["version"], dict(body_md=proposal["draft"]))
    else:
        update_content(db, q, ContentPatch(body=proposal["draft"], version=saved["version"]), reason="format")
    job.payload = {**job.payload, "format_adopted": True}
    event(db, jid, "format.published_adopted", job=job.id, revision=rid, field=job.payload["field"])
    db.commit()
    return {"saved": True}
