"""Private scope controls, actionable checkpoints and an ordered event feed."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from .ai_config import Strict, digest
from .ai_models import AIJob, Dispatch, ImportScope
from .auth import require_admin
from .common import audit
from .db import get_db
from .models import AuditLog, ImportJob
from .scheduling import POOL, Capacity, lock

router = APIRouter(prefix="/api/v3/imports", dependencies=[Depends(require_admin)])


def event(db, jid, action, **details):
    if jid:
        audit(db, action, "import_stage", jid, details)


def scope(db, key):
    r = db.get(ImportScope, key)
    return (
        dict(key=key, revision=r.revision, state=r.state, limit=r.limit)
        if r
        else dict(key=key, revision=0, state="active", limit=0)
    )


def scopes(db, j):
    rows = [scope(db, f"file:{j.id}")]
    if j.options.get("batch"):
        rows.append(scope(db, "batch:" + j.options["batch"]))
    return rows


def held(db, j):
    return any(r["state"] != "active" for r in scopes(db, j))


def blocked(db, jid, *, local=False):
    if not jid:
        return False
    j = db.get(ImportJob, jid, options=[load_only(ImportJob.options, ImportJob.status)])
    if not j or j.status == "cancelled" or held(db, j):
        return True
    if local:
        return False
    for row in scopes(db, j):
        if not row["limit"]:
            continue
        ids = (
            [jid]
            if row["key"].startswith("file:")
            else select(ImportJob.id).where(ImportJob.options["batch"].as_string() == j.options["batch"])
        )
        live = db.scalar(
            select(func.count(Dispatch.id))
            .join(AIJob, AIJob.id == Dispatch.job_id)
            .where(Dispatch.state == "sent", AIJob.payload["import_id"].as_integer().in_(ids))
        )
        if live >= row["limit"]:
            return True
    return False


def jobs(db, ids):
    return db.scalars(
        select(AIJob).where(AIJob.payload["import_id"].as_integer().in_(ids)).order_by(AIJob.id)
    ).all()


def files(db, key):
    kind, _, value = key.partition(":")
    if kind == "file" and value.isdecimal() and len(value) < 19:
        j = db.get(ImportJob, int(value))
        if j:
            return [j]
    if kind == "batch":
        rows = db.scalars(select(ImportJob).where(ImportJob.options["batch"].as_string() == value)).all()
        from .v2_models import IntakeFile

        if rows or db.scalar(select(IntakeFile.id).where(IntakeFile.batch == value).limit(1)):
            return rows
    raise HTTPException(404, "导入范围不存在")


class Command(Strict):
    key: str = Field(pattern=r"^(file:[0-9]{1,18}|batch:[a-f0-9-]{36})$")
    action: Literal["pause", "resume_safe", "cancel", "retry_failed", "limit"]
    limit: int = Field(default=0, ge=0, le=POOL)
    expected_revision: int = Field(ge=0)
    idempotency_key: str = Field(min_length=8, max_length=80)
    preview_hash: str = ""


def preview(db, key):
    rows = files(db, key)
    work = jobs(db, [j.id for j in rows])
    current = scope(db, key)
    states = [(j.id, j.attempt, j.status, j.error_code, j.progress_done) for j in work]
    return dict(
        **current,
        files=len(rows),
        saved_pages=sum(len(j.pages) for j in rows),
        stored=sum(len(j.result_ids) for j in rows),
        failed=[j.id for j in work if j.status == "failed"],
        unknown=[j.id for j in work if j.error_code == "result_unknown"],
        paused_jobs=sum(j.status == "paused" for j in work),
        active=sum(j.status == "running" for j in work),
        preview_hash=digest([current, states, [(j.id, j.status, j.attempt, j.progress) for j in rows]]),
    )


@router.get("/control/preview")
def preview_action(key: str = Query(max_length=90), db: Session = Depends(get_db)):
    return preview(db, key)


@router.post("/control")
def command(data: Command, db: Session = Depends(get_db)):
    lock(db)
    signature = digest(data.model_dump())
    old = db.scalar(
        select(AuditLog).where(
            AuditLog.entity == "import_command", AuditLog.entity_id == data.idempotency_key
        )
    )
    if old:
        if old.details["signature"] != signature:
            raise HTTPException(409, "操作编号已使用")
        return old.details["result"]
    before = preview(db, data.key)
    if before["revision"] != data.expected_revision or (
        data.action in ("cancel", "retry_failed") and data.preview_hash != before["preview_hash"]
    ):
        raise HTTPException(409, "任务范围已有变化，请刷新后重新确认")
    r = db.get(ImportScope, data.key)
    if not r:
        r = ImportScope(key=data.key)
        db.add(r)
        db.flush()
    rows = files(db, data.key)
    work = jobs(db, [j.id for j in rows])
    if data.action == "limit":
        r.limit = data.limit
    elif data.action == "pause":
        r.state = "paused"
    elif data.action == "cancel":
        r.state = "cancelled"
        for j in work:
            if j.status not in ("running", "queued", "paused"):
                continue
            # Pausing a job does not recall a request already in transit.
            d = db.scalar(select(Dispatch).where(Dispatch.job_id == j.id, Dispatch.attempt == j.attempt))
            if d and d.state == "saved":
                if j.status == "running":
                    j.status = "queued"
            elif j.status == "running" or (d and d.state == "sent"):
                j.attempt += 1
                j.status, j.error_code = "interrupted", "result_unknown"
                if d:
                    d.state = "unknown"
        for f in rows:
            if f.status == "processing":
                f.attempt += 1
                f.status = "queued"
    elif data.action == "retry_failed":
        for j in work:
            if j.status == "failed":
                j.status, j.error_code = "queued", ""
        for f in rows:
            if f.status == "failed":
                f.status, f.error = "queued", ""
    else:
        r.state = "active"
        for j in work:
            if j.status == "interrupted" and j.error_code != "result_unknown":
                last = db.scalar(select(Dispatch).where(Dispatch.job_id == j.id).order_by(Dispatch.id.desc()))
                if last and last.state == "saved":
                    j.status, j.error_code = "queued", ""
                elif not j.runs:
                    j.status, j.error_code = "queued", ""
    r.revision += 1
    for f in rows:
        event(db, f.id, "scope." + data.action, scope=data.key, revision=r.revision)
    result = scope(db, data.key)
    audit(
        db, "import.control", "import_command", data.idempotency_key, dict(signature=signature, result=result)
    )
    db.commit()
    return result


@router.get("/{jid}/events")
def events(jid: int, after: int = Query(0, ge=0), db: Session = Depends(get_db)):
    files(db, f"file:{jid}")
    stmt = select(AuditLog).where(
        AuditLog.entity == "import_stage", AuditLog.entity_id == str(jid), AuditLog.id > after
    )
    rows = db.scalars(stmt.order_by(AuditLog.id).limit(101)).all()
    return dict(
        items=[dict(id=r.id, time=r.created_at, action=r.action, details=r.details) for r in rows[:100]],
        more=len(rows) > 100,
    )


@router.get("/{jid}/stages")
def stages(jid: int, db: Session = Depends(get_db)):
    f = files(db, f"file:{jid}")[0]
    work = db.scalars(
        select(AIJob)
        .where(AIJob.payload["import_id"].as_integer() == jid)
        .order_by(AIJob.id)
        .options(
            load_only(
                AIJob.id,
                AIJob.kind,
                AIJob.payload,
                AIJob.status,
                AIJob.error_code,
                AIJob.attempt,
                AIJob.model_snapshot,
                AIJob.progress_done,
                AIJob.progress_total,
                AIJob.prompt_snapshot,
                AIJob.updated_at,
                AIJob.runs,
            )
        )
    ).all()
    controls = scopes(db, f)
    cap = Capacity(db)
    calls = {}
    for call in db.execute(
        select(
            Dispatch.job_id,
            Dispatch.started,
            Dispatch.finished,
            Dispatch.state,
            Dispatch.retry_at,
            Dispatch.attempt,
        )
        .join(AIJob, AIJob.id == Dispatch.job_id)
        .where(AIJob.payload["import_id"].as_integer() == jid)
        .order_by(Dispatch.id)
    ):
        calls.setdefault(call.job_id, []).append(call)
    limited = any(r["limit"] for r in controls) and blocked(db, jid)
    by_id = {j.id: j for j in work}

    def activity(j):
        attempts = calls.get(j.id, [])
        last = attempts[-1] if attempts and attempts[-1].attempt == j.attempt else None
        seconds = sum(
            max(0, (a.finished or cap.now) - a.started) for a in attempts if a.finished or a.state == "sent"
        )
        reason = ""
        if j.status == "queued":
            parent = by_id.get(j.payload.get("parent"))
            if any(r["state"] != "active" for r in controls):
                reason = "文件或批次已停止派发"
            elif parent and parent.status != "queued":
                reason = "等待上级任务恢复"
            elif j.payload.get("joining"):
                reason = "等待分组完成后按原文顺序合并"
            elif last and last.state == "saved":
                reason = "响应已保存，等待本地处理"
            elif last and last.state == "sent":
                reason = "正在等待已发送请求返回"
            elif last and last.retry_at and last.retry_at > cap.now:
                reason = f"退避重试，约 {int(last.retry_at - cap.now) + 1} 秒后再尝试"
            elif limited:
                reason = "文件或批次已达并发上限"
            else:
                reason = cap.view(j.model_snapshot["provider"], j.kind)["reason"] or "等待执行槽"
        return dict(
            wait=reason, request_seconds=round(seconds, 1) if attempts else None, requests=len(attempts)
        )

    return dict(
        scopes=controls,
        pages=[
            dict(
                page=p["number"],
                method=p.get("method"),
                preview=bool(p.get("preview_sha256")),
                text=p.get("text", "")[:240],
            )
            for p in f.pages
        ],
        jobs=[
            dict(
                id=j.id,
                kind=j.kind,
                **activity(j),
                joining=bool(j.payload.get("joining")),
                parent=j.payload.get("parent"),
                status=j.status,
                error=j.error_code,
                attempt=j.attempt,
                model=j.model_snapshot["model_id"],
                provider=j.model_snapshot["provider"]["id"],
                done=j.progress_done,
                total=j.progress_total,
                prompt=j.prompt_snapshot["version"],
                updated=j.updated_at,
                runs=[
                    {
                        k: r.get(k)
                        for k in ("index", "status", "attempt", "tokens", "latency_ms", "error_code")
                    }
                    for r in j.runs
                ],
            )
            for j in work
        ],
    )


def extracted_questions(job, index):
    from .question_extraction import assigned, earlier_questions, open_question

    if job.kind not in ("extract", "extract_part") or index >= len(job.results):
        return None
    item = job.units[index]
    if "primary_block_ids" not in item:
        return None
    units, results = job.units[:index], job.results[:index]
    try:
        earlier = earlier_questions(units, results)
        rows, ignored, unassigned = assigned(item, job.results[index], open_question(results, units), earlier)
    except (ValueError, KeyError, TypeError):
        return None
    text = dict(item["blocks"])
    names = dict(item.get("categories", []))

    def join(ids):
        return "\n".join(text.get(k, k) for k in ids)

    return dict(
        ignored=len(ignored),
        unassigned=len(unassigned),
        items=[
            dict(
                id=r["id"],
                title=join(r["title_block_ids"]) or "续接 " + earlier.get(r["id"], r["id"]),
                stem=join(r["question_block_ids"][len(r["title_block_ids"]) :]),
                answer=join(r["answer_block_ids"]),
                category=names.get(r["category_id"]) or r.get("new_category", ""),
                tags=r["tags"],
                reason=r.get("rationale", ""),
            )
            for r in rows
        ],
    )


@router.get("/{jid}/units/{job_id}/{index}")
def unit(jid: int, job_id: int, index: int, db: Session = Depends(get_db)):
    job = db.get(AIJob, job_id)
    if not job or job.payload.get("import_id") != jid or not 0 <= index < len(job.units):
        raise HTTPException(404, "分片不存在")
    item = job.units[index]
    blocks = item.get("blocks", [])
    result = job.results[index] if index < len(job.results) else None
    return dict(
        replay=replay_scope(db, job, index),
        questions=extracted_questions(job, index),
        blocks=blocks,
        version=job.payload.get("document_version"),
        result=result,
        context=item.get("context_block_ids", []),
        question_id=job.payload.get("question_id"),
        attempts=[
            dict(
                id=d.id,
                started=d.started,
                finished=d.finished,
                state=d.state,
                reason=d.error,
                retry_at=d.retry_at,
            )
            for d in db.scalars(
                select(Dispatch)
                .where(Dispatch.job_id == job_id, Dispatch.unit == index)
                .order_by(Dispatch.id)
            )
        ],
    )


@router.get("/issues")
def issues(db: Session = Depends(get_db)):
    """Group actionable failures without exposing model payloads or source text."""
    from .v2_models import ImportReview

    groups = {}

    def add(code, jid, **details):
        group = groups.setdefault(code, dict(code=code, count=0, items=[]))
        group["count"] += 1
        if len(group["items"]) < 100:
            group["items"].append(dict(file=jid, **details))

    for f in db.scalars(select(ImportJob).where(ImportJob.status == "failed")):
        add("parse_failed", f.id)
    for j in db.scalars(
        select(AIJob).where(AIJob.status.in_(["failed", "interrupted", "paused", "budget_exceeded"]))
    ):
        jid = j.payload.get("import_id")
        if jid and j.error_code:
            add(
                j.error_code,
                jid,
                job=j.id,
                attempt=j.attempt,
                unit=j.progress_done + 1,
                provider=j.model_snapshot["provider"]["id"],
                updated=j.updated_at,
            )
    for review in db.scalars(
        select(ImportReview)
        .join(ImportJob, ImportJob.id == ImportReview.import_id)
        .where(ImportJob.status == "ready")
    ):
        for d in review.drafts:
            if d.get("format_state") == "waiting":
                continue
            code = next(iter(d.get("flags", [])), "candidate_review")
            add(code, review.import_id, candidate=d["id"])
        if review.unassigned:
            add("unassigned", review.import_id, blocks=len(review.unassigned))
    return list(groups.values())


class Skip(Strict):
    attempt: int = Field(ge=0)
    index: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=200)


@router.post("/{jid}/units/{job_id}/defer")
def defer(jid: int, job_id: int, data: Skip, db: Session = Depends(get_db)):
    """Let other work finish while retaining the unverified source for manual review."""
    from . import import_audit, ingestion, parallel_import

    lock(db)
    j = db.get(AIJob, job_id)
    if not j or j.payload.get("import_id") != jid:
        raise HTTPException(404, "任务不存在")
    if (
        j.attempt != data.attempt
        or len(j.results) != data.index
        or j.status not in ("interrupted", "failed", "paused", "cancelled")
        or j.payload.get("joining")
        or not parallel_import.parent_ready(db, j)
        or blocked(db, jid, local=True)
    ):
        raise HTTPException(409, "任务状态已变化，或上级任务尚未恢复")
    unit = j.units[data.index]
    if j.kind in ("extract", "extract_part") and not unit.get("classification_retry"):
        result = dict(questions=[], ignored=[], validation="unassigned_invalid_output")
        if j.kind == "extract" and data.index + 1 == len(j.units):
            ingestion.finish_extraction(db, j, [*j.results, result])
    elif j.kind in ("import_audit", "import_audit_part"):
        result = dict(
            verdicts=[dict(id=c["id"], decision="review", reason=data.reason) for c in unit["candidates"]]
        )
        import_audit.apply(db, j, data.index, result)
    else:
        raise HTTPException(409, "该步骤请在题目或整理稿中人工处理")
    j.results = [*j.results, result]
    j.progress_done = len(j.results)
    j.status = "completed" if j.progress_done == len(j.units) else "queued"
    j.error_code = ""
    j.attempt += 1
    if j.payload.get("parent"):
        parallel_import.collect(db, j)
    event(db, jid, "unit.deferred", job=j.id, unit=data.index + 1, reason=data.reason)
    db.commit()
    return {"status": j.status}


def replay_scope(db, job, index):
    from .v2_models import ImportReview

    if job.kind not in ("extract", "extract_part") or index >= len(job.results):
        return None
    item = job.units[index]
    ids = set(item.get("primary_block_ids", []))
    jid = job.payload["import_id"]
    review = db.get(ImportReview, jid)
    if not ids or not review or review.document_version != job.payload.get("document_version"):
        return None
    # Never replace a linked, confirmed or manually edited candidate in a replay.
    if not ids <= set(review.unassigned):
        return None
    p = job.model_snapshot
    return dict(
        expected=digest([job.id, index, job.attempt, review.version, p, item]),
        destination=p["provider"]["base_url"],
        model=p["model_id"],
        blocks=len(ids),
        context=len(item.get("context_block_ids", [])),
    )


class Replay(Strict):
    expected: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/{jid}/units/{job_id}/{index}/replay")
def replay(jid: int, job_id: int, index: int, data: Replay, db: Session = Depends(get_db)):
    from .ai import enqueue, profile_for
    from .ingestion import extraction_jobs
    from .v2_models import ImportReview

    lock(db)
    old = db.get(AIJob, job_id)
    if not old or old.payload.get("import_id") != jid or not 0 <= index < len(old.units):
        raise HTTPException(404, "分片不存在")
    scope = replay_scope(db, old, index)
    f = db.get(ImportJob, jid)
    version = f.options.get("document_version")
    if (
        not scope
        or scope["expected"] != data.expected
        or f.status != "ready"
        or version != old.payload.get("document_version")
    ):
        raise HTTPException(409, "原文或归属已改变，只允许重跑尚未分配的完整片段")
    model = old.model_snapshot["id"]
    if profile_for(db, "text", model) != old.model_snapshot:
        raise HTTPException(409, "原模型配置已变化，请重新选择页面分析")
    active = db.scalar(
        extraction_jobs(jid, version)
        .where(AIJob.status.in_(("queued", "running", "interrupted", "paused")))
        .limit(1)
    )
    if active:
        task = db.get(AIJob, active)
        if task.payload.get("replay_key") == data.expected:
            return {"job": active}
        raise HTTPException(409, "请先处理现有拆题任务")
    job = enqueue(
        db,
        kind="extract",
        role="text",
        model_id=model,
        prompt_group="qa_extraction",
        prompt_version_id=old.prompt_version_id,
        units=[old.units[index]],
        payload=dict(
            import_id=jid,
            document_version=version,
            expected_revision=db.get(ImportReview, jid).version,
            request={"automatic": False},
            replay_key=data.expected,
            replay_of=[job_id, index],
        ),
    )
    job.prompt_snapshot = old.prompt_snapshot
    event(db, jid, "unit.replay", job=job.id, unit=index + 1, previous=job_id)
    db.commit()
    return {"job": job.id}
