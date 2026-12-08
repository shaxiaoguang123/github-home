"""Recover the optional answer stage from its original import record."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from .ai_config import Strict, digest
from .ai_models import AIJob, Dispatch
from .answer_models import AnswerEntry, AnswerRevision
from .auth import require_admin
from .db import get_db
from .models import Content, ImportJob
from .scheduling import CONFIG_ERRORS, Capacity

router = APIRouter(dependencies=[Depends(require_admin)])
REAUTHORIZE = CONFIG_ERRORS | {"profile_changed"}


def reference_questions(db, ids):
    if not ids:
        return set()
    legacy = {
        qid
        for qid, answer in db.execute(select(Content.id, Content.answer).where(Content.id.in_(ids)))
        if answer.strip()
    }
    saved = db.execute(
        select(AnswerEntry.question_id, AnswerRevision.body_md)
        .join(
            AnswerRevision,
            (AnswerRevision.answer_entry_id == AnswerEntry.id)
            & (AnswerRevision.revision_number == AnswerEntry.current_revision),
        )
        .where(
            AnswerEntry.question_id.in_(ids),
            AnswerEntry.answer_type.in_(("source", "ai")),
            AnswerEntry.status != "archived",
        )
    )
    return legacy | {qid for qid, body in saved if body.strip()}


def still_missing(db, job):
    q = db.get(Content, job.payload["question_id"])
    return bool(
        q
        and not q.deleted_at
        and q.kind == "question"
        and q.version == job.payload["content_version"]
        and not reference_questions(db, [q.id])
    )


def automatic_run(db, jid, version):
    return db.scalar(
        select(AIJob)
        .where(
            AIJob.kind == "extract",
            AIJob.payload["import_id"].as_integer() == jid,
            AIJob.payload["document_version"].as_string() == version,
            AIJob.payload["request"]["automatic"].as_boolean().is_(True),
        )
        .order_by(AIJob.id.desc())
        .options(load_only(AIJob.payload))
        .limit(1)
    )


def answer_progress(db, automatic):
    recorded = automatic.get("answer_jobs", [])
    failures = {
        qid: dict(question=qid, reason="not_queued") for qid in automatic.get("answer_queue_failed", [])
    }
    latest = {}
    if recorded:
        attempts = db.execute(
            select(
                AIJob.id,
                AIJob.status,
                AIJob.error_code,
                AIJob.payload["question_id"].as_integer().label("question"),
                AIJob.payload["format_hold"].as_boolean().label("format_hold"),
                AIJob.payload["answer_skipped"].as_boolean().label("answer_skipped"),
            )
            .where(AIJob.id.in_(recorded))
            .order_by(AIJob.id)
        )
        latest = {j.question: j for j in attempts}
    waiting = running = completed = 0
    for qid, job in latest.items():
        failures.pop(qid, None)
        if job.status in ("queued", "running"):
            waiting += 1
            running += job.status == "running"
            continue
        if job.status == "completed" and not (job.format_hold or job.answer_skipped):
            completed += 1
            continue
        reason = (
            "format_review"
            if job.format_hold
            else "result_unknown"
            if job.error_code == "result_unknown"
            else "source_changed"
            if job.answer_skipped
            else job.error_code or job.status
        )
        failures[qid] = dict(question=qid, job=job.id, reason=reason)
    existing = reference_questions(db, list(failures))
    if failures:
        visible = set(
            db.scalars(
                select(Content.id).where(
                    Content.id.in_(failures), Content.kind == "question", Content.deleted_at.is_(None)
                )
            )
        )
        failures = {qid: f for qid, f in failures.items() if qid in visible - existing}
    uncertain = (
        set(
            db.scalars(
                select(Dispatch.job_id)
                .join(AIJob, AIJob.id == Dispatch.job_id)
                .where(
                    Dispatch.job_id.in_(
                        [
                            j.id
                            for qid, j in latest.items()
                            if qid in failures and j.status in ("failed", "paused")
                        ]
                    ),
                    Dispatch.attempt == AIJob.attempt,
                    Dispatch.state.in_(("sent", "unknown", "saved", "resend_authorized")),
                )
            )
        )
        if failures and latest
        else set()
    )
    for qid, item in failures.items():
        job = latest.get(qid)
        if job and job.id in uncertain:
            item["reason"] = "result_unknown"
        item["retryable"] = not job or (
            item["reason"] not in ("format_review", "result_unknown")
            and (
                job.status == "failed"
                or (job.status == "paused" and job.error_code in REAUTHORIZE)
                or bool(job.answer_skipped)
            )
        )
    return dict(
        waiting_answers=waiting,
        running_answers=running,
        completed_answers=completed,
        existing_answers=len(existing),
        failed_answers=list(failures),
        answer_recovery=list(failures.values()),
    )


def recovery_plan(db, f, question):
    from .ai import profile_for
    from .ai_prompts import active_ids

    version = f.options.get("document_version")
    source = automatic_run(db, f.id, version) if version and f.status in ("ready", "imported") else None
    if not source:
        return None, None
    automatic = source.payload.get("automatic_result", {})
    rows = [
        a
        for a in answer_progress(db, automatic)["answer_recovery"]
        if a["retryable"] and (question is None or a["question"] == question)
    ]
    if not rows:
        return None, source
    qids = {a["question"] for a in rows}
    previous = {a["question"]: a.get("job") for a in rows}
    active = set(
        db.scalars(
            select(AIJob.payload["question_id"].as_integer()).where(
                AIJob.kind == "ai",
                AIJob.id.not_in([ident for ident in previous.values() if ident]),
                AIJob.payload["question_id"].as_integer().in_(qids),
                AIJob.status.in_(("queued", "running", "paused", "interrupted")),
            )
        )
    )
    questions = db.execute(
        select(Content.id, Content.title, Content.version)
        .where(Content.id.in_(qids - active), Content.deleted_at.is_(None))
        .order_by(Content.id)
        .limit(200)
    ).all()
    if not questions:
        return None, source
    profile = profile_for(db, "answer")
    repair = bool(source.payload["request"].get("format_ai"))
    active_prompts = active_ids(db)
    prompts = [
        active_prompts.get(group)
        for group in (
            ("knowledge_enrichment", "answer_writing", "markdown_repair")
            if repair
            else ("knowledge_enrichment", "answer_writing")
        )
    ]
    ids = {qid for qid, _, _ in questions}
    return dict(
        expected=digest(
            [
                f.id,
                version,
                source.id,
                question,
                [list(q) for q in questions],
                [a for a in rows if a["question"] in ids],
                profile,
                repair,
                prompts,
            ]
        ),
        destination=profile["provider"]["base_url"],
        model=profile["model_id"],
        model_id=profile["id"],
        waiting_reason=Capacity(db).view(profile["provider"], kind="ai")["reason"],
        repair=repair,
        questions=[dict(id=qid, title=title, previous=previous[qid]) for qid, title, _ in questions],
        remaining=len(qids - active) - len(questions),
    ), source


def import_file(db, jid):
    f = db.get(ImportJob, jid, options=[load_only(ImportJob.options, ImportJob.status)])
    if not f:
        raise HTTPException(404, "资料不存在")
    return f


@router.get("/{jid}/answer-recovery")
def preview(jid: int, question: int | None = Query(None, ge=1), db: Session = Depends(get_db)):
    plan, _ = recovery_plan(db, import_file(db, jid), question)
    return {"plan": plan}


class Recover(Strict):
    question: int | None = Field(None, ge=1)
    expected: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/{jid}/answer-recovery")
def recover(jid: int, data: Recover, db: Session = Depends(get_db)):
    from .ai_business import Generate, queue_answers
    from .import_monitor import event
    from .scheduling import lock

    lock(db)
    f = import_file(db, jid)
    operation = digest([data.expected, data.question])
    prior = list(
        db.scalars(
            select(AIJob.id)
            .where(
                AIJob.kind == "ai",
                AIJob.payload["import_id"].as_integer() == jid,
                AIJob.payload["answer_recovery"].as_string() == operation,
            )
            .order_by(AIJob.id)
        )
    )
    if prior:
        return {"jobs": prior}
    plan, source = recovery_plan(db, f, data.question)
    if not plan or not source or plan["expected"] != data.expected:
        raise HTTPException(409, "题目、答案或模型配置已变化，请重新核对")
    automatic = source.payload["automatic_result"]
    ids = queue_answers(
        db,
        Generate(question_ids=[q["id"] for q in plan["questions"]], model_id=plan["model_id"]),
        from_import=jid,
        repair_generated=plan["repair"],
        missing_only=True,
    )
    for item, ident in zip(plan["questions"], ids, strict=True):
        job = db.get(AIJob, ident)
        job.payload = {**job.payload, "answer_recovery": operation}
        if item["previous"]:
            old = db.get(AIJob, item["previous"])
            if old.status in ("failed", "paused"):
                old.status = "cancelled"
                old.payload = {**old.payload, "replaced_by": ident}
    source.payload = {
        **source.payload,
        "automatic_result": {**automatic, "answer_jobs": [*automatic.get("answer_jobs", []), *ids]},
    }
    event(db, jid, "answer.recovery_queued", count=len(ids))
    db.commit()
    return {"jobs": ids}
