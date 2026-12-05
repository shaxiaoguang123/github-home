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
from .scheduling import POOL, lock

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
        if rows:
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
            if j.status == "running":
                # Fence late output. A sent request cannot safely be replayed without confirmation.
                d = db.scalar(select(Dispatch).where(Dispatch.job_id == j.id, Dispatch.attempt == j.attempt))
                if d and d.state == "saved":
                    j.status = "queued"
                else:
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
    work = jobs(db, [jid])
    return dict(
        scopes=scopes(db, f),
        pages=[dict(page=p["number"], method=p.get("method")) for p in f.pages],
        jobs=[
            dict(
                id=j.id,
                kind=j.kind,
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


@router.get("/{jid}/units/{job_id}/{index}")
def unit(jid:int,job_id:int,index:int,db:Session=Depends(get_db)):
    job=db.get(AIJob,job_id)
    if not job or job.payload.get("import_id")!=jid or not 0<=index<len(job.units):
        raise HTTPException(404,"分片不存在")
    item=job.units[index]
    blocks=item.get("blocks",[])
    result=job.results[index] if index<len(job.results) else None
    return dict(blocks=blocks,version=job.payload.get("document_version"),result=result,
        context=item.get("context_block_ids",[]),question_id=job.payload.get("question_id"),
        attempts=[dict(id=d.id,started=d.started,finished=d.finished,state=d.state,reason=d.error,retry_at=d.retry_at) for d in db.scalars(select(Dispatch).where(Dispatch.job_id==job_id,Dispatch.unit==index).order_by(Dispatch.id))])
