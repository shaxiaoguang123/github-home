"""Queue a diagnostic review of one saved audit unit."""

from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from .ai_config import Strict, current, digest
from .ai_models import AIJob
from .auth import require_admin
from .db import get_db
from .models import Category, ImportJob
from .v2_models import ImportReview, QuestionDocumentSource

router = APIRouter(dependencies=[Depends(require_admin)])
ACTIVE = ("queued", "running", "paused", "interrupted")
CONTRACT = (
    "复核本分片列出的当前题目，只返回复核意见。saved 是当前保存的题名、题干和答案。"
    "kind=stored 表示已入库，只评估其所列文档来源与绑定答案；"
    "has_linked_answer 为假时，禁止把其他参考答案、个人答案或项目答案当作来源答案。"
    "原文有答案却未绑定时指出该缺口，原文无答案时允许留空。"
    "kind=draft 表示当前校对稿。分别检查题意、题答归属和分类标签。禁止改写或补写。"
)


def replayable(job, index):
    return (
        job.kind in ("import_audit", "import_audit_part")
        and bool(job.payload.get("document_version"))
        and not job.payload.keys() & {"manual_candidate", "document_source_id", "audit_replay_of"}
        and 0 <= index < len(job.units)
        and index < len(job.results)
        and bool(job.units[index].get("candidates"))
        and bool(job.results[index].get("verdicts"))
    )


def original_job(db, jid, job_id, index):
    job = db.get(AIJob, job_id)
    if not job or job.payload.get("import_id") != jid:
        raise HTTPException(404, "复核分片不存在")
    if not replayable(job, index):
        raise HTTPException(409, "此分片没有已保存的独立复核结果")
    return job


def owned(row):
    return (
        row["question_block_ids"]
        + row["answer_block_ids"]
        + row.get("source_instruction_ids", [])
        + row.get("source_dependency_ids", [])
    )


def stored_candidate(db, source, ident):
    from .pdf_objective import DEPENDENCY_MARKER, INSTRUCTIONS_MARKER
    from .source_audit import source_target, source_versions

    q, _, answer, category = source_target(db, source.question_id, source.id)
    versions, fingerprint = source_versions(q, source, answer, category)

    def references(marker):
        return [bid for note in source.citations if note.get("marker") == marker for bid in note["block_ids"]]

    row = dict(
        id=ident,
        question_block_ids=source.question_block_ids,
        answer_block_ids=source.answer_block_ids,
        source_instruction_ids=references(INSTRUCTIONS_MARKER),
        source_dependency_ids=references(DEPENDENCY_MARKER),
        inline_verdict=answer.provenance.get("inline_verdict") if answer else None,
        category_id=q.category_id,
        tags=q.tags,
    )
    saved = dict(title=q.title, stem=q.body, answer=answer.body_md if answer else "")
    meta = dict(kind="stored", question=q.id, source=source.id, versions=versions)
    return row, saved, category, meta, fingerprint


def draft_candidate(db, row, blocks):
    from .import_audit import draft_fingerprint
    from .markdown_checks import source_of

    saved = dict(
        title=row["title"],
        stem=row["formatted_stem"] if "formatted_stem" in row else source_of(row, blocks)["stem"],
        answer=row["answer"],
    )
    category = db.get(Category, row["category_id"]) if row.get("category_id") else None
    return row, saved, category, {"kind": "draft"}, draft_fingerprint(row)


def inputs(db, old, index):
    from .document_ir import read_ir
    from .import_audit import AuthoredAudit, audit_input

    jid, version = old.payload["import_id"], old.payload["document_version"]
    f = db.get(ImportJob, jid)
    if not f or f.options.get("document_version") != version or f.status not in ("ready", "imported"):
        return None
    review = db.get(ImportReview, jid)
    drafts = {d["id"]: d for d in review.drafts} if review and review.document_version == version else {}
    sources = defaultdict(list)
    for row in db.scalars(
        select(QuestionDocumentSource).where(
            QuestionDocumentSource.import_id == jid, QuestionDocumentSource.document_version == version
        )
    ):
        if row.question_block_ids:
            sources[row.question_block_ids[0]].append(row)
    blocks = read_ir(db, jid, version)["blocks"]
    by_id = {b["id"]: b for b in blocks}
    positions = {bid: i for i, bid in enumerate(by_id)}
    starts = drafts.keys() | sources.keys()
    items, skipped, recorded, taxonomy = [], [], [], {}

    for previous in old.units[index]["candidates"]:
        ident = previous["id"]
        row = drafts.get(ident)
        allowed = set(
            previous["stem"]
            + previous["answer"]
            + previous.get("instructions", [])
            + previous.get("prerequisite_parts", [])
        ) | {bid for bid, _ in previous["blocks"]}
        if row and row.get("format_state") == "waiting":
            skipped.append(dict(id=ident, title=row["title"], reason="format_waiting"))
            continue
        if row:
            if not set(owned(row)) <= positions.keys() & allowed:
                skipped.append(dict(id=ident, title=row["title"], reason="scope_changed"))
                continue
            row, saved, category, meta, base = draft_candidate(db, row, by_id)
        else:
            candidates = sources.get(ident, [])
            if len(candidates) != 1:
                skipped.append(dict(id=ident, reason="source_ambiguous" if candidates else "source_missing"))
                continue
            try:
                row, saved, category, meta, base = stored_candidate(db, candidates[0], ident)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                skipped.append(dict(id=ident, reason="source_missing"))
                continue
            if not set(owned(row)) <= positions.keys() & allowed:
                skipped.append(dict(id=ident, title=saved["title"], reason="scope_changed"))
                continue
        item, _ = audit_input(row, blocks, positions, starts, allowed=allowed)
        if item is None or sum(map(len, saved.values())) + sum(len(raw) for _, raw in item["blocks"]) > 30000:
            skipped.append(dict(id=ident, title=saved["title"], reason="source_too_long"))
            continue
        cat = [category.id, category.name, category.parent_id] if category else None
        if cat:
            taxonomy[cat[0]] = cat
        item.update(kind=meta["kind"], saved=saved)
        if meta["kind"] == "stored":
            item["has_linked_answer"] = bool(meta["versions"]["answer_entry_id"])
        else:
            item["authored_pair"] = bool(row.get("declared_answer_boundary"))
        items.append(item)
        recorded.append(
            dict(
                id=ident,
                title=saved["title"],
                **meta,
                fingerprint=digest([base, cat, item]),
                pages=sorted({by_id[bid]["page"] for bid, _ in item["blocks"]}),
            )
        )

    return (
        dict(
            candidates=items,
            categories=list(taxonomy.values()),
            output_schema=AuthoredAudit.model_json_schema(),
            _contract=CONTRACT,
        ),
        recorded,
        skipped,
    )


def history_query(jid, group):
    return (
        select(AIJob)
        .where(
            AIJob.kind == "import_audit",
            AIJob.payload["import_id"].as_integer() == jid,
            AIJob.payload["audit_replay_group"].as_string() == group,
        )
        .order_by(AIJob.id.desc())
    )


def group_key(old, index):
    return digest([old.payload["document_version"], sorted(c["id"] for c in old.units[index]["candidates"])])


def plan_for(db, old, index):
    from .ai import profile_for
    from .ai_prompts import active_ids

    scope = inputs(db, old, index)
    if not scope:
        raise HTTPException(409, "原分片所用的文档版本已变化，请从当前题目重新复核")
    unit, recorded, skipped = scope
    if not recorded:
        return dict(plan=None, skipped=skipped), None
    roles = current(db).roles
    profile = profile_for(db, "review", roles.get("review") or roles.get("text"))
    prompt = active_ids(db)["import_quality"]
    result = dict(
        expected=digest([old.id, index, recorded, skipped, unit, profile, prompt]),
        destination=profile["provider"]["base_url"],
        model=profile["model_id"],
        prompt=prompt,
        blocks=len({bid for item in unit["candidates"] for bid, _ in item["blocks"]}),
        questions=[display(r) for r in recorded],
    )
    return dict(plan=result, skipped=skipped), (unit, recorded, profile["id"], prompt)


def display(record):
    return {k: v for k, v in record.items() if k != "fingerprint"}


@router.get("/{jid}/units/{job_id}/{index}/audit-replay")
def preview(jid: int, job_id: int, index: int, db: Session = Depends(get_db)):
    old = original_job(db, jid, job_id, index)
    result, _ = plan_for(db, old, index)
    return result


class ReplayAudit(Strict):
    expected: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation: str = Field(min_length=8, max_length=80)


@router.post("/{jid}/units/{job_id}/{index}/audit-replay")
def replay(jid: int, job_id: int, index: int, data: ReplayAudit, db: Session = Depends(get_db)):
    from .ai import enqueue
    from .import_audit import AUTHORED_POLICY
    from .import_monitor import event
    from .scheduling import lock

    lock(db)
    old = original_job(db, jid, job_id, index)
    key = digest([jid, job_id, index, data.model_dump()])
    group = group_key(old, index)
    history = history_query(jid, group)
    if previous := db.scalar(history.where(AIJob.payload["audit_replay_key"].as_string() == key).limit(1)):
        return {"job_id": previous.id}
    if db.scalar(history.where(AIJob.status.in_(ACTIVE)).limit(1)):
        raise HTTPException(409, "这组还有未结束的复核，请先处理该次任务")
    scope, prepared = plan_for(db, old, index)
    if not prepared or scope["plan"]["expected"] != data.expected:
        raise HTTPException(409, "原文、题目版本或模型已变化，请刷新后重新确认")
    unit, recorded, model, prompt = prepared
    job = enqueue(
        db,
        kind="import_audit",
        role="review",
        model_id=model,
        prompt_group="import_quality",
        prompt_version_id=prompt,
        payload=dict(
            import_id=jid,
            document_version=old.payload["document_version"],
            audit_replay_of=[job_id, index],
            audit_replay_key=key,
            audit_replay_group=group,
            audit_replay_items=recorded,
        ),
        units=[unit],
    )
    job.prompt_snapshot = {
        **job.prompt_snapshot,
        "audit_protocol": 2,
        "system_prompt": job.prompt_snapshot["system_prompt"] + "\n" + AUTHORED_POLICY,
    }
    event(
        db, jid, "audit.group_queued", job=job.id, previous=job_id, unit=index + 1, candidates=len(recorded)
    )
    db.commit()
    return {"job_id": job.id}


def stale_candidates(db, job):
    old_id, index = job.payload["audit_replay_of"]
    old = db.get(AIJob, old_id)
    try:
        scope = inputs(db, old, index) if old and replayable(old, index) else None
    except (HTTPException, OSError):
        scope = None
    now = {r["id"]: r["fingerprint"] for r in scope[1]} if scope else {}
    return [
        row["id"] for row in job.payload["audit_replay_items"] if now.get(row["id"]) != row["fingerprint"]
    ]


def replay_result(db, job):
    old_id, index = job.payload["audit_replay_of"]
    old = db.get(AIJob, old_id)
    before = old.results[index].get("verdicts", []) if old and index < len(old.results) else []
    result = job.results[0] if job.results else {}
    return dict(
        previous_job=old_id,
        previous_unit=index,
        previous=before,
        verdicts=result.get("verdicts", []),
        stale=sorted(set(result.get("stale_candidates", [])) | set(stale_candidates(db, job)))
        if result
        else [],
        questions=[display(r) for r in job.payload["audit_replay_items"]],
    )


def unit_details(db, job, index):
    if job.payload.get("audit_replay_of"):
        return {"audit_replay_result": replay_result(db, job)}
    if replayable(job, index):
        query = history_query(job.payload["import_id"], group_key(job, index)).limit(12)
        jobs = db.scalars(query.options(load_only(AIJob.status, AIJob.updated_at)))
        return {"audit_replays": [dict(id=j.id, status=j.status, updated=j.updated_at) for j in jobs]}
    return {}
