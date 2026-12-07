"""Private scope controls, actionable checkpoints and an ordered event feed."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, load_only

from . import audit_replay
from .ai_config import Strict, digest
from .ai_models import AIJob, Dispatch, ImportScope
from .auth import require_admin
from .common import audit
from .db import get_db
from .models import AuditLog, ImportJob
from .question_extraction import UNASSIGNED_OUTPUT
from .scheduling import POOL, Capacity, lock

router = APIRouter(prefix="/api/v3/imports", dependencies=[Depends(require_admin)])
router.include_router(audit_replay.router)
SPLIT_ERRORS = {"context_limit", "output_truncated"}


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


def page_retry_targets(db, rows):
    from .imports import needs_copy
    from .ocr_replay import failed_in_scope

    targets, protected = [], 0
    for f in rows:
        pages = failed_in_scope(f)
        if not pages or f.status not in ("failed", "ready", "imported") or f.options.get("retry_job_id"):
            continue
        if needs_copy(db, f):
            protected += len(pages)
        else:
            targets.append((f, pages))
    return targets, protected


def preview(db, key):
    rows = files(db, key)
    work = jobs(db, [j.id for j in rows])
    current = scope(db, key)
    states = [(j.id, j.attempt, j.status, j.error_code, j.progress_done) for j in work]
    page_targets, protected = page_retry_targets(db, rows)
    retries = [(f.id, pages) for f, pages in page_targets]
    return dict(
        **current,
        files=len(rows),
        saved_pages=sum(len(f.pages) - len(f.options.get("failed_pages", [])) for f in rows),
        retry_pages=sum(len(pages) for _, pages in retries),
        protected_pages=protected,
        stored=sum(len(j.result_ids) for j in rows),
        failed=[j.id for j in work if j.status == "failed" and j.error_code not in SPLIT_ERRORS],
        resize=[j.id for j in work if j.status == "failed" and j.error_code in SPLIT_ERRORS],
        unknown=[j.id for j in work if j.error_code == "result_unknown"],
        paused_jobs=sum(j.status == "paused" for j in work),
        active=sum(j.status == "running" for j in work),
        preview_hash=digest([current, states, [(j.id, j.status, j.attempt, j.progress) for j in rows], retries, protected]),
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
        from .imports import retry_recognition

        for j in work:
            if j.status == "failed" and j.error_code not in SPLIT_ERRORS:
                j.status, j.error_code = "queued", ""
        for f, pages in page_retry_targets(db, rows)[0]:
            retry_recognition(db, f, pages)
        for f in rows:
            if f.status == "failed" and not f.options.get("failed_pages"):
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


def unassigned_sources(db, jid, version):
    from .v2_models import ImportReview

    review = db.get(
        ImportReview, jid, options=[load_only(ImportReview.document_version, ImportReview.unassigned)]
    )
    return set(review.unassigned) if review and review.document_version == version else None


def held_units(job, unassigned):
    """Project retained extraction results onto the current review, including old jobs."""
    if job.kind not in ("extract", "extract_part") or not job.progress_done:
        return
    rejected = {r["index"] for r in job.runs if r.get("status") == "needs_review"}
    for index, result in enumerate(job.results):
        if result.get("validation") == UNASSIGNED_OUTPUT:
            ids = set(job.units[index]["primary_block_ids"])
            reason = "invalid_result" if index in rejected else "source_deferred"
            yield index, reason, ids if unassigned is None else ids & unassigned


@router.get("/{jid}/stages")
def stages(jid: int, db: Session = Depends(get_db)):
    f = files(db, f"file:{jid}")[0]
    version = f.options.get("document_version")
    unassigned = unassigned_sources(db, jid, version) if version else None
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
        if j.status == "running" and last:
            if last.state == "sent":
                reason = f"等待模型返回，已用 {int(max(0, cap.now - last.started))} 秒"
            elif last.state == "saved":
                reason = "响应已保存，正在本地校验与提交"
        if j.status == "queued":
            parent = by_id.get(j.payload.get("parent"))
            source = by_id.get(j.payload.get("source"))
            if any(r["state"] != "active" for r in controls):
                reason = "文件或批次已停止派发"
            elif parent and parent.status != "queued":
                reason = "等待上级任务恢复"
            elif j.payload.get("source_stream") and source and source.status not in ("completed", "cancelled"):
                reason = "等待后续拆题分组，已通过复核的题可先入库"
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

    def attention(j):
        if unassigned == set() or not version or j.payload.get("document_version") != version:
            return []
        return [
            dict(index=index, reason=reason, blocks=len(ids))
            for index, reason, ids in held_units(j, unassigned)
            if ids
        ]

    return dict(
        scopes=controls,
        pages=[
            dict(
                page=p["number"],
                method=p.get("method"),
                failed=p.get("method") == "failed",
                preview=bool(p.get("preview_sha256")),
                text=p.get("text", "")[:240],
            )
            for p in f.pages
        ],
        jobs=[
            dict(
                id=j.id,
                kind=j.kind,
                send_tables=bool(j.payload.get("send_tables")),
                format_field=j.payload.get("field") if j.kind == "format" else None,
                manual_audit=j.payload.get("manual_candidate"),
                audit_replay=bool(j.payload.get("audit_replay_of")),
                classification_unit=j.progress_total - 1 if "repair_revision" in j.payload else None,
                **activity(j),
                review_units=attention(j),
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
                        for k in (
                            "index",
                            "status",
                            "attempt",
                            "tokens",
                            "latency_ms",
                            "error_code",
                            "before_split",
                        )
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


def unit_classification(item, result):
    if not item.get("classification_retry"):
        return None
    result = result or {}
    labels = dict(item["categories"])
    suggestions = {c["id"]: c for c in result.get("corrections", [])}
    unresolved = set(result.get("unresolved_categories", []))
    review = []
    for candidate in item["candidates"]:
        ident = candidate["id"]
        suggestion = suggestions.get(ident, {})
        if result.get("validation") == "superseded":
            status = "superseded"
        elif not suggestion:
            status = "pending"
        elif ident in unresolved or suggestion.get("certainty") == "review":
            status = "review"
        else:
            status = "suggested"
        review.append(
            dict(
                id=ident,
                title=dict(candidate["blocks"]).get(ident, ident),
                previous=candidate.get("category_name", ""),
                proposed=labels.get(suggestion.get("category_id")) or suggestion.get("new_category", ""),
                reason=suggestion.get("rationale", ""),
                status=status,
            )
        )
    return review


@router.get("/{jid}/units/{job_id}/{index}")
def unit(jid: int, job_id: int, index: int, db: Session = Depends(get_db)):
    from .import_audit import source_notes

    job = db.get(AIJob, job_id)
    if not job or job.payload.get("import_id") != jid or not 0 <= index < len(job.units):
        raise HTTPException(404, "分片不存在")
    item = job.units[index]
    blocks = (
        list({bid: raw for candidate in item["candidates"] for bid, raw in candidate["blocks"]}.items())
        if item.get("classification_retry") or job.kind in ("import_audit", "import_audit_part")
        else item.get("blocks", [])
    )
    result = job.results[index] if index < len(job.results) else None
    recovery = split_scope(db, job, index)
    retired = {r["attempt"] for r in job.runs if r.get("before_split")}
    retained = None
    if result and result.get("validation") == UNASSIGNED_OUTPUT:
        f = db.get(ImportJob, jid, options=[load_only(ImportJob.options)])
        version = job.payload.get("document_version")
        current = f and f.options.get("document_version") == version
        unassigned = unassigned_sources(db, jid, version) if current else None
        retained = next(
            (
                dict(reason=reason, blocks=len(ids) if current else None)
                for i, reason, ids in held_units(job, unassigned)
                if i == index
            ),
            None,
        )
    replay = replay_scope(db, job, index)
    if replay:
        replay["followup"] = replay_followup(db, job, replay)[0]
    return dict(
        replay=replay,
        **audit_replay.unit_details(db, job, index),
        review=retained,
        split=recovery[0] if recovery else None,
        split_needed=(
            job.kind in ("extract", "extract_part")
            and not item.get("classification_retry")
            and job.status == "failed"
            and job.error_code in SPLIT_ERRORS
            and index == len(job.results)
        ),
        questions=extracted_questions(job, index),
        classification=unit_classification(item, result),
        source_notes=source_notes(item, result),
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
                before_split=d.attempt in retired,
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

    for f in db.scalars(
        select(ImportJob)
        .where(
            ImportJob.status.in_(("failed", "ready", "imported")),
            or_(
                ImportJob.status == "failed",
                ImportJob.options["failed_pages"][0].as_integer().is_not(None),
            ),
        )
        .options(load_only(ImportJob.options, ImportJob.status))
    ):
        if f.options.get("retry_job_id"):
            continue
        failed_pages = f.options.get("failed_pages", [])
        if failed_pages:
            for page in failed_pages:
                add("recognition_failed", f.id, page=page)
        else:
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
        .where(
            ImportJob.status == "ready",
            ImportJob.options["document_version"].as_string() == ImportReview.document_version,
        )
    ):
        for d in review.drafts:
            if d.get("format_state") == "waiting":
                continue
            hold = d.get("auto_hold", {})
            reasons = list(dict.fromkeys([*d.get("flags", []), *hold.get("reasons", [])]))
            add(
                reasons[0] if reasons else "candidate_review",
                review.import_id,
                candidate=d["id"],
                title=d["title"],
                reasons=reasons,
                pages=hold.get("pages", []),
            )
        if review.unassigned:
            remaining = set(review.unassigned)
            for j in db.scalars(
                select(AIJob)
                .where(
                    AIJob.kind == "extract",
                    AIJob.progress_done > 0,
                    AIJob.payload["import_id"].as_integer() == review.import_id,
                    AIJob.payload["document_version"].as_string() == review.document_version,
                )
                .order_by(AIJob.id.desc())
            ):
                for index, reason, ids in held_units(j, remaining):
                    if ids:
                        add(reason, review.import_id, job=j.id, unit=index + 1, blocks=len(ids))
                        remaining.difference_update(ids)
                if not remaining:
                    break
            if remaining:
                add("unassigned", review.import_id, blocks=len(remaining))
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
        result = dict(questions=[], ignored=[], validation=UNASSIGNED_OUTPUT)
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
    from .ingestion import draft_blocks, source_claims
    from .v2_models import ImportReview

    if job.kind not in ("extract", "extract_part") or index >= len(job.results):
        return None
    if not job.units[index].get("primary_block_ids"):
        return None
    jid = job.payload["import_id"]
    f = db.get(ImportJob, jid, options=[load_only(ImportJob.options, ImportJob.status)])
    review = db.get(ImportReview, jid)
    version = job.payload.get("document_version")
    if (
        not f
        or f.status not in ("ready", "imported")
        or f.options.get("document_version") != version
        or not review
        or review.document_version != version
    ):
        return None
    owner = {bid: i for i, u in enumerate(job.units) for bid in u.get("primary_block_ids", [])}
    claims = source_claims(db, jid, version)
    drafts = [draft_blocks(d) for d in review.drafts]
    dependencies = []
    for i, result in enumerate(job.results):
        for q in result.get("questions", []):
            if q["question"] in owner:
                dependencies.append((min(i, owner[q["question"]]), max(i, owner[q["question"]]), True))
    for group in [*drafts, *(blocks for _, blocks in claims)]:
        positions = {owner[b] for b in group if b in owner}
        if positions:
            dependencies.append((min(positions), max(positions), all(b in owner for b in group)))

    first = last = index
    while True:
        lo, hi = first, last
        for left, right, inside in dependencies:
            if left <= last and right >= first:
                if not inside:
                    return None
                first, last = min(left, first), max(right, last)
        if (lo, hi) == (first, last):
            break
    items = job.units[first : last + 1]
    if last >= len(job.results) or any(not item.get("primary_block_ids") for item in items):
        return None
    ids = {bid for item in items for bid in item["primary_block_ids"]}
    protected = sorted({qid for qid, blocks in claims if ids.intersection(blocks)})
    separate = bool(protected) or not ids <= set(review.unassigned)
    p = job.model_snapshot
    return dict(
        separate=separate,
        expected=digest([job.id, index, job.attempt, review.version, p, items, separate, protected]),
        destination=p["provider"]["base_url"],
        model=p["model_id"],
        first=first,
        last=last,
        locked=len(protected),
        drafts=sum(bool(ids.intersection(blocks)) for blocks in drafts),
        blocks=len(ids),
        context=len({bid for item in items for bid in item.get("context_block_ids", [])} - ids),
    )


class Replay(Strict):
    expected: str = Field(pattern=r"^[0-9a-f]{64}$")
    followup: bool = False


def replay_followup(db, job, scope):
    from .ai import profile_for
    from .ai_config import current, read_private

    original = (db.get(AIJob, job.payload["parent"]) or job) if job.payload.get("parent") else job
    review_model = original.payload.get("request", {}).get("audit_model") or current(db).roles.get("review")
    try:
        reviewer = profile_for(db, "review", review_model or job.model_snapshot["id"])
    except HTTPException:
        return None, None
    active = read_private(db, "ai_prompt_active", {})
    if not {"import_quality", "markdown_repair"} <= active.keys():
        return None, None
    prompts = {group: active[group] for group in ("import_quality", "markdown_repair")}
    request = {
        "automatic": False,
        "audit_model": reviewer["id"],
        "audit_profile": digest(reviewer),
        "format_ai": True,
    }
    preview = dict(
        expected=digest([scope["expected"], reviewer, prompts]),
        destination=reviewer["provider"]["base_url"],
        model=reviewer["model_id"],
    )
    return preview, dict(request=request, replay_prompts=prompts)


def split_scope(db, job, index):
    from .ai import profile_for
    from .document_ir import read_ir
    from .ingestion import extraction_jobs
    from .parallel_import import parent_ready, smaller_unit
    from .v2_models import ImportReview

    if (
        job.status != "failed"
        or job.error_code not in SPLIT_ERRORS
        or job.kind not in ("extract", "extract_part")
        or index != len(job.results)
        or job.token_budget
        or job.max_calls
        or job.units[index].get("classification_retry")
        or not parent_ready(db, job)
    ):
        return None
    jid = job.payload["import_id"]
    parent = db.get(AIJob, job.payload["parent"]) if job.payload.get("parent") else job
    f = db.get(ImportJob, jid)
    revision = parent.payload.get("expected_revision")
    version = job.payload.get("document_version")
    review = db.get(ImportReview, jid)
    if (
        not f
        or f.status != "ready"
        or f.options.get("document_version") != version
        or (review.version if review else 0) != revision
        or blocked(db, jid, local=True)
        or db.scalar(
            select(Dispatch.id)
            .where(Dispatch.job_id == job.id, Dispatch.state.in_(("sent", "saved")))
            .limit(1)
        )
        or db.scalar(
            extraction_jobs(jid, version)
            .where(AIJob.id != parent.id, AIJob.status.in_(("queued", "running", "interrupted", "paused")))
            .limit(1)
        )
    ):
        return None
    profile = job.model_snapshot
    try:
        if profile_for(db, job.role, profile["id"]) != profile:
            return None
        ir = read_ir(db, jid, version)
    except HTTPException:
        return None
    parts = smaller_unit(job.units[index], ir)
    if not parts or len(parent.units) >= 240:
        return None
    offset = index
    if parent.id != job.id:
        for child_id in parent.payload["children"]:
            if child_id == job.id:
                break
            offset += db.get(AIJob, child_id).progress_total
        else:
            return None
    if parent.units[offset] != job.units[index]:
        return None
    pages = {b["id"]: b["page"] for b in ir["blocks"]}
    return (
        dict(
            expected=digest([job.id, job.attempt, index, version, revision, profile, parts]),
            destination=profile["provider"]["base_url"],
            model=profile["model_id"],
            prompt=job.prompt_snapshot["version"],
            kept=parent.progress_done,
            parts=[
                dict(
                    blocks=len(piece["blocks"]),
                    first=piece["blocks"][0][0],
                    last=piece["blocks"][-1][0],
                    pages=sorted({pages[b] for b in piece["primary_block_ids"]}),
                    context=piece["context_block_ids"],
                )
                for piece in parts
            ],
        ),
        parent,
        offset,
        parts,
    )


@router.post("/{jid}/units/{job_id}/{index}/split")
def split_failed(jid: int, job_id: int, index: int, data: Replay, db: Session = Depends(get_db)):
    lock(db)
    job = db.get(AIJob, job_id)
    if not job or job.payload.get("import_id") != jid or not 0 <= index < len(job.units):
        raise HTTPException(404, "分片不存在")
    splits = job.payload.get("splits", {})
    if splits.get(data.expected) == index:
        return {"job": job.id, "index": index}
    recovery = split_scope(db, job, index)
    if not recovery or recovery[0]["expected"] != data.expected:
        raise HTTPException(409, "分片或发送配置已变化，请刷新后核对")
    preview, parent, offset, parts = recovery
    for target, pos in [(job, index)] + ([(parent, offset)] if parent.id != job.id else []):
        target.units = [*target.units[:pos], *parts, *target.units[pos + 1 :]]
        target.progress_total = len(target.units)
    job.runs = [{**r, "before_split": True} if r["index"] == index else r for r in job.runs]
    job.payload = {**job.payload, "splits": {**splits, data.expected: index}}
    job.attempt += 1
    job.status, job.error_code = "queued", ""
    event(db, jid, "unit.split", job=job.id, unit=index + 1, kept=preview["kept"], parts=preview["parts"])
    db.commit()
    return {"job": job.id, "index": index}


@router.post("/{jid}/units/{job_id}/{index}/replay")
def replay(jid: int, job_id: int, index: int, data: Replay, db: Session = Depends(get_db)):
    from .ai import enqueue, profile_for
    from .ingestion import extraction_jobs
    from .v2_models import ImportReview

    lock(db)
    old = db.get(AIJob, job_id)
    f = db.get(ImportJob, jid)
    if not f or not old or old.payload.get("import_id") != jid or not 0 <= index < len(old.units):
        raise HTTPException(404, "分片不存在")
    scope = replay_scope(db, old, index)
    version = f.options.get("document_version")
    approved = scope
    followup = None
    if scope and data.followup:
        approved, followup = replay_followup(db, old, scope)
    if (
        not approved
        or approved["expected"] != data.expected
        or f.status not in ("ready", "imported")
        or version != old.payload.get("document_version")
    ):
        raise HTTPException(409, "原文、归属或模型已经改变，请刷新后重新确认范围")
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
            return {"job": active, "import_id": jid}
        raise HTTPException(409, "请先处理现有拆题任务")
    target = f
    separate = scope["separate"] or data.followup
    if separate:
        from .document_ir import fork_source

        previous = db.scalar(select(AIJob).where(AIJob.payload["replay_key"].as_string() == data.expected))
        if previous:
            return {"job": previous.id, "import_id": previous.payload["import_id"]}
        target = fork_source(db, f, key=data.expected)
        version = target.options["document_version"]
    job = enqueue(
        db,
        kind="extract",
        role="text",
        model_id=model,
        prompt_group="qa_extraction",
        prompt_version_id=old.prompt_version_id,
        units=[{**u, "document_version": version} for u in old.units[scope["first"] : scope["last"] + 1]],
        payload=dict(
            import_id=target.id,
            document_version=version,
            expected_revision=0 if separate else db.get(ImportReview, jid).version,
            replay_key=data.expected,
            replay_of=[job_id, index],
            **(followup or {"request": {"automatic": False}}),
        ),
    )
    job.prompt_snapshot = old.prompt_snapshot
    event(
        db,
        jid,
        "unit.replay",
        job=job.id,
        unit=index + 1,
        previous=job_id,
        from_unit=scope["first"] + 1,
        to_unit=scope["last"] + 1,
        locked=scope["locked"],
        followup=data.followup,
    )
    db.commit()
    return {"job": job.id, "import_id": target.id}


class CandidateRequest(Strict):
    candidate: str = Field(min_length=1, max_length=80)
    revision: int = Field(ge=1)
    profile: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation: str = Field(min_length=8, max_length=80)


def candidate_for(db, jid, revision, candidate):
    from .v2_models import ImportReview

    f = db.get(ImportJob, jid)
    review = db.get(ImportReview, jid)
    if (
        not f
        or not review
        or f.status != "ready"
        or review.version != revision
        or review.document_version != f.options.get("document_version")
    ):
        raise HTTPException(409, "校对内容已变化，请刷新")
    row = next((r for r in review.drafts if r["id"] == candidate), None)
    if not row or row.get("format_state") == "waiting":
        raise HTTPException(409, "候选已变化或格式整理还未结束")
    return review, row


@router.post("/{jid}/classify")
def classify(jid: int, data: CandidateRequest, db: Session = Depends(get_db)):
    from .ai import enqueue, profile_for
    from .document_ir import read_ir
    from .import_audit import Suggestion
    from .markdown_checks import source_of
    from .models import Category, CategoryAlias, Tag

    lock(db)
    key = digest([jid, data.model_dump()])
    existing = db.scalar(
        select(AIJob.id).where(AIJob.kind == "classify", AIJob.payload["operation"].as_string() == key)
    )
    if existing:
        return {"job_id": existing}
    review, row = candidate_for(db, jid, data.revision, data.candidate)
    if digest(profile_for(db, "text")) != data.profile:
        raise HTTPException(409, "发送配置已变化")
    blocks = {b["id"]: b for b in read_ir(db, jid, review.document_version)["blocks"]}
    unit = dict(
        title=row["title"],
        stem=row.get("formatted_stem", source_of(row, blocks)["stem"]),
        answer=row["answer"],
        categories=[
            list(t) for t in db.execute(select(Category.id, Category.name, Category.parent_id).limit(500))
        ],
        aliases=[
            list(t) for t in db.execute(select(CategoryAlias.name, CategoryAlias.category_id).limit(1000))
        ],
        tags=[[t.name, t.aliases[:5]] for t in db.scalars(select(Tag).limit(500))],
        output_schema=Suggestion.model_json_schema(),
    )
    job = enqueue(
        db,
        kind="classify",
        role="text",
        prompt_group="single_taxonomy",
        import_unlimited=True,
        payload=dict(
            import_id=jid,
            document_version=review.document_version,
            revision=review.version,
            candidate=row["id"],
            operation=key,
        ),
        units=[unit],
    )
    db.commit()
    return {"job_id": job.id}


@router.post("/{jid}/classify/{job_id}/adopt")
def adopt_classification(jid: int, job_id: int, db: Session = Depends(get_db)):
    from .auto_import import clean, key, resolve_taxonomy, taxonomy
    from .import_audit import validate_suggestion

    lock(db)
    job = db.get(AIJob, job_id)
    if not job or job.kind != "classify" or job.payload.get("import_id") != jid or job.status != "completed":
        raise HTTPException(409, "没有可采用的分类建议")
    p = job.payload
    if p.get("adopted"):
        return p["adopted"]
    review, row = candidate_for(db, jid, p["revision"], p["candidate"])
    if review.document_version != p["document_version"]:
        raise HTTPException(409, "原文版本已变化")
    s = validate_suggestion(job, job.results[0])
    names, valid, tags = taxonomy(db)
    if (
        (not s.category_id and not clean(s.new_category))
        or (s.category_id and s.category_id not in valid)
        or len(names[key(s.new_category)]) > 1
        or any(len(tags[key(t)]) > 1 for t in s.tags)
    ):
        raise HTTPException(409, "分类缺失或别名冲突，请手动选择")
    updated = {**row, **s.model_dump(), "certainty": "review"}
    resolve_taxonomy(db, updated, names, tags)
    updated["new_category"] = ""
    updated.pop("auto_hold", None)
    review.drafts = [updated if d["id"] == row["id"] else d for d in review.drafts]
    result = dict(category_id=updated["category_id"], tags=updated["tags"])
    job.payload = {**p, "adopted": result}
    event(
        db,
        jid,
        "classification.adopted",
        job=job.id,
        candidate=row["id"],
        previous_category=row.get("category_id"),
        previous_tags=row.get("tags", []),
    )
    db.commit()
    return result


def manual_audits(jid, candidate):
    return (
        select(AIJob)
        .where(
            AIJob.kind == "import_audit",
            AIJob.payload["import_id"].as_integer() == jid,
            AIJob.payload["manual_candidate"].as_string() == candidate,
        )
        .order_by(AIJob.id.desc())
    )


@router.get("/{jid}/candidate-audit")
def candidate_audit_history(
    jid: int, candidate: str = Query(min_length=1, max_length=80), db: Session = Depends(get_db)
):
    from .import_audit import manual_audit_history

    if not db.get(ImportJob, jid):
        raise HTTPException(404, "导入文件不存在")
    return manual_audit_history(db, manual_audits(jid, candidate))


@router.post("/{jid}/candidate-audit")
def audit_candidate(jid: int, data: CandidateRequest, db: Session = Depends(get_db)):
    from .document_ir import read_ir
    from .import_audit import (
        audit_input,
        draft_fingerprint,
        enqueue_manual_audit,
        known_starts,
        previous_manual_audit,
    )
    from .markdown_checks import source_of
    from .models import Category

    lock(db)
    query = manual_audits(jid, data.candidate)
    operation = digest([jid, data.model_dump()])
    existing = previous_manual_audit(db, query, operation)
    if existing:
        return {"job_id": existing.id}
    review, row = candidate_for(db, jid, data.revision, data.candidate)
    blocks = read_ir(db, jid, review.document_version)["blocks"]
    by_id = {b["id"]: b for b in blocks}
    item, after = audit_input(row, blocks, {bid: i for i, bid in enumerate(by_id)}, known_starts(db, review))
    saved = {
        "title": row["title"],
        "stem": row["formatted_stem"] if "formatted_stem" in row else source_of(row, by_id)["stem"],
        "answer": row["answer"],
    }
    if item is not None:
        item["authored_pair"] = bool(row.get("declared_answer_boundary"))
    category = db.get(Category, row["category_id"]) if row.get("category_id") else None
    job = enqueue_manual_audit(
        db,
        profile=data.profile,
        payload=dict(
            import_id=jid,
            document_version=review.document_version,
            manual_candidate=row["id"],
            fingerprint=draft_fingerprint(row),
            following=after,
            operation=operation,
        ),
        item=item,
        saved=saved,
        category=category,
        contract="saved 是当前已保存的候选题。核对它和原文块的归属与内容是否一致，只提交本题的复核意见。",
    )
    event(db, jid, "audit.candidate_queued", job=job.id, candidate=row["id"])
    db.commit()
    return {"job_id": job.id}


@router.post("/{jid}/candidate-audit/{job_id}/adopt")
def adopt_candidate_audit(jid: int, job_id: int, db: Session = Depends(get_db)):
    from .import_audit import draft_fingerprint, manual_target

    lock(db)
    job = db.get(AIJob, job_id)
    if (
        not job
        or job.kind != "import_audit"
        or job.payload.get("import_id") != jid
        or not job.payload.get("manual_candidate")
        or job.status != "completed"
        or not job.results
    ):
        raise HTTPException(409, "没有可采用的单题复核结果")
    if "adopted_fingerprint" in job.payload:
        return {"job_id": job.id}
    target = manual_target(db, job)
    if not target or job.results[0].get("validation") == "superseded":
        raise HTTPException(409, "题目或原文归属已改变，请复核当前版本")
    review, row = target
    verdict = job.results[0]["verdicts"][0]
    updated = {**row, "audit": verdict, "manual_audit_job": job.id, "certainty": "review"}
    review.drafts = [updated if d["id"] == row["id"] else d for d in review.drafts]
    job.payload = {**job.payload, "adopted_fingerprint": draft_fingerprint(updated)}
    event(db, jid, "audit.candidate_adopted", job=job.id, candidate=row["id"], decision=verdict["decision"])
    db.commit()
    return {"job_id": job.id}
