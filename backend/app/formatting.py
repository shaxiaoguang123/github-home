"""Per-question Markdown revisions and source-preserving automatic repairs."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import markdown_checks as md
from .ai_config import Strict, digest
from .ai_models import AIJob
from .auth import require_admin
from .db import get_db
from .import_monitor import event
from .models import ImportJob
from .scheduling import lock
from .v2_models import FormatRevision as Revision
from .v2_models import ImportReview

router = APIRouter(prefix="/api/v3/imports", dependencies=[Depends(require_admin)])


class Edit(Strict):
    field: Literal["stem", "answer"]
    start: int = Field(ge=1, le=500000)
    end: int = Field(ge=1, le=500000)
    operation: Literal["wrap_code", "close_fence", "suggest"]
    language: str = Field(default="text", pattern=r"^[a-zA-Z0-9+#.-]{0,32}$")
    replacement: str = Field("", max_length=100000)


class Verdict(Strict):
    decision: Literal["pass", "repair", "review"]
    edits: list[Edit] = Field(default_factory=list, max_length=24)
    reason: str = Field(max_length=500)


def revise(db, review, row, source, draft, issues, actor, state, job=None):
    r = Revision(
        import_id=review.import_id,
        document_version=review.document_version,
        candidate=row["id"],
        parent_id=row.get("format_id"),
        job_id=job,
        actor=actor,
        state=state,
        source=source,
        draft=draft,
        issues=issues,
    )
    db.add(r)
    db.flush()
    row.update(format_id=r.id, format_state=state)
    if state == "passed":
        row.update(formatted_stem=draft["stem"], answer=draft["answer"])
        row["flags"] = [x for x in row.get("flags", []) if x not in ("format_review", "code_truncated")]
    else:
        row["flags"] = list(dict.fromkeys([*row.get("flags", []), "format_review"]))
    event(db, review.import_id, "format." + state, candidate=row["id"], revision=r.id)
    return r


def prepare(db, review, rows, blocks):
    sources = [md.source_of(row, blocks) for row in rows]
    drafts = [{k: md.local(src[k]) for k in ("stem", "answer")} for src in sources]
    for row, source, draft, issues in zip(rows, sources, drafts, md.check_many(drafts), strict=True):
        if "code_truncated" in row.get("flags", []) and not any(i["code"] == "open_fence" for i in issues):
            issues.append(dict(field="answer", code="source_truncated", line=1))
        revise(db, review, row, source, draft, issues, "local", "review" if issues else "passed")


def fingerprint(row):
    return digest(
        {
            k: row.get(k)
            for k in (
                "id",
                "title",
                "question_block_ids",
                "answer_block_ids",
                "answer",
                "format_id",
                "category_id",
                "tags",
            )
        }
    )


def queue(db, source, review, row, round_no=1):
    from .ai import enqueue, profile_for

    r = db.get(Revision, row["format_id"])
    if not r or round_no > 2 or any(i["code"] in md.HARD for i in r.issues):
        return
    if sum(map(len, r.draft.values())) > 60000:
        return
    model = source.model_snapshot["id"]
    if digest(profile_for(db, "text", model)) != digest(source.model_snapshot):
        raise HTTPException(409, "整理模型已变化")
    unit = dict(
        title=r.source["title"], fields=r.draft, issues=r.issues, output_schema=Verdict.model_json_schema()
    )
    job = enqueue(
        db,
        kind="format",
        role="text",
        prompt_group="markdown_repair",
        model_id=model,
        import_unlimited=True,
        payload=dict(
            import_id=review.import_id,
            document_version=review.document_version,
            source=source.id,
            candidate=row["id"],
            base=r.id,
            round=round_no,
        ),
        units=[unit],
    )
    row["format_state"] = "waiting"
    row["format_job"] = job.id
    row["flags"] = list(dict.fromkeys([*row.get("flags", []), "format_review"]))
    job.payload = {**job.payload, "fingerprint": fingerprint(row)}
    return job.id


def queue_needed(db, source, review):
    if not source.payload.get("request", {}).get("format_ai"):
        return
    rows = [dict(d) for d in review.drafts]
    for row in rows:
        if row.get("format_job") or not row.get("format_id"):
            continue
        r = db.get(Revision, row["format_id"])
        complex_content = any(md.COMPLEX.search(v) for v in r.draft.values())
        if not r.issues and not complex_content:
            continue
        try:
            with db.begin_nested():
                queue(db, source, review, row)
        except (HTTPException, ValueError):
            row["format_state"] = "review"
            row["flags"] = list(dict.fromkeys([*row.get("flags", []), "format_review"]))
    review.drafts = rows
    db.flush()


def edit_fields(draft, edits):
    """Only add delimiters automatically. Free-form model text always requires explicit adoption."""
    out = dict(draft)
    manual = False
    for field in out:
        lines = out[field].split("\n")
        boundary = len(lines) + 1
        for e in sorted((x for x in edits if x.field == field), key=lambda x: -x.start):
            if e.end >= boundary or e.start > e.end or not out[field]:
                raise ValueError("invalid_range")
            original = "\n".join(lines[e.start - 1 : e.end])
            if e.operation == "wrap_code":
                replacement = md.wrap(original, e.language or "text")
                if not md.CODE.search(original.split("\n")[0]):
                    manual = True
            elif e.operation == "close_fence":
                match = md.FENCE.match(lines[e.start - 1])
                if not match or e.end != len(lines):
                    raise ValueError("invalid_fence")
                replacement = original + "\n" + match[1]
                # End-of-source may itself be truncated. Require evidence from the owner.
                manual = True
            else:
                replacement = e.replacement
                manual = True
            lines[e.start - 1 : e.end] = [replacement]
            boundary = e.start
        out[field] = "\n".join(lines)
    return out, manual


def apply(db, job, result):
    from .auto_import import apply_safe

    p = job.payload
    review = db.get(ImportReview, p["import_id"])
    f = db.get(ImportJob, p["import_id"])
    if (
        not review
        or review.document_version != p["document_version"]
        or f.options.get("document_version") != review.document_version
        or f.status != "ready"
    ):
        result["validation"] = "superseded"
        return
    rows = [dict(d) for d in review.drafts]
    row = next((d for d in rows if d["id"] == p["candidate"]), None)
    if not row or row.get("format_job") != job.id or fingerprint(row) != p["fingerprint"]:
        result["validation"] = "superseded"
        return
    prior = db.get(Revision, p["base"])
    verdict = Verdict.model_validate(result)
    if bool(verdict.edits) != (verdict.decision == "repair"):
        raise ValueError("unexpected_edits")
    draft, manual = edit_fields(prior.draft, verdict.edits)
    issues = md.check_many([draft])[0]
    protected = {
        "indent_evidence",
        "source_truncated",
        "open_fence",
        "manual_difference",
        "unsupported_layout",
    }
    manual = manual or any(i["code"] in protected for i in prior.issues)
    if manual or verdict.decision == "review":
        issues.append(dict(field="both", code="manual_difference", line=1))
    source = db.get(AIJob, p["source"])
    revise(db, review, row, prior.source, draft, issues, "model", "review" if issues else "passed", job.id)
    if issues and not manual and verdict.decision == "repair" and draft != prior.draft and p["round"] < 2:
        try:
            with db.begin_nested():
                queue(db, source, review, row, p["round"] + 1)
        except (HTTPException, ValueError):
            pass
    review.drafts = rows
    db.flush()
    if row["format_state"] == "passed":
        apply_safe(db, source, review, only=row["id"], receipt_suffix=str(job.id))


def encode(r, detail=False):
    data = dict(
        id=r.id,
        candidate=r.candidate,
        parent=r.parent_id,
        actor=r.actor,
        state=r.state,
        issues=r.issues,
        title=r.source["title"],
        pages=r.source["pages"],
        job_id=r.job_id,
        question_id=r.question_id,
        version=r.document_version,
        rules=r.rules,
        created=r.created_at,
    )
    if detail:
        data.update(source=r.source, draft=r.draft)
    return data


@router.get("/{jid}/format")
def listing(
    jid: int,
    offset: int = Query(0, ge=0),
    state: Literal["all", "review", "passed", "waiting"] = "all",
    db: Session = Depends(get_db),
):
    f = db.get(ImportJob, jid)
    if not f:
        raise HTTPException(404, "文件不存在")
    review = db.get(ImportReview, jid)
    active = (
        {d.get("format_id"): d.get("format_job") for d in review.drafts if d.get("format_state") == "waiting"}
        if review
        else {}
    )
    waiting = set(
        db.scalars(
            select(AIJob.id).where(
                AIJob.id.in_(list(active.values())), AIJob.status.in_(["queued", "running", "paused"])
            )
        )
    )
    latest = (
        select(func.max(Revision.id))
        .where(Revision.import_id == jid, Revision.document_version == f.options.get("document_version"))
        .group_by(Revision.candidate)
    )
    counts = {"review": 0, "passed": 0, "waiting": 0}
    items = []
    for r in db.scalars(select(Revision).where(Revision.id.in_(latest)).order_by(Revision.id.desc())):
        status = ("waiting" if active[r.id] in waiting else "review") if r.id in active else r.state
        counts[status] += 1
        if state in ("all", status):
            items.append({**encode(r), "state": status, "pending_job": active.get(r.id)})
    return dict(counts=counts, total=len(items), items=items[offset : offset + 40])


@router.get("/{jid}/format/{rid}")
def detail(jid: int, rid: int, db: Session = Depends(get_db)):
    r = db.get(Revision, rid)
    if not r or r.import_id != jid:
        raise HTTPException(404, "整理版本不存在")
    review = db.get(ImportReview, jid)
    current = (
        next((d for d in review.drafts if d["id"] == r.candidate), None)
        if review and review.document_version == r.document_version
        else None
    )
    history = list(
        db.scalars(
            select(Revision.id)
            .where(
                Revision.import_id == jid,
                Revision.document_version == r.document_version,
                Revision.candidate == r.candidate,
            )
            .order_by(Revision.id.desc())
        )
    )
    return {
        **encode(r, True),
        "history": history,
        "expected_revision": review.version if current else None,
        "current": current.get("format_id") if current else None,
    }


class Adopt(Strict):
    expected_revision: int
    current: int
    stem: str = Field(max_length=500000)
    answer: str = Field(max_length=500000)
    acknowledge: bool = False


@router.post("/{jid}/format/{rid}/adopt")
def adopt(jid: int, rid: int, data: Adopt, db: Session = Depends(get_db)):
    lock(db)
    r = db.get(Revision, rid)
    review = db.get(ImportReview, jid)
    f = db.get(ImportJob, jid)
    if (
        not r
        or r.import_id != jid
        or not review
        or f.status != "ready"
        or review.version != data.expected_revision
        or review.document_version != r.document_version
        or f.options.get("document_version") != r.document_version
    ):
        raise HTTPException(409, "原文或校对稿已更新，请刷新后比较")
    rows = [dict(d) for d in review.drafts]
    row = next((d for d in rows if d["id"] == r.candidate), None)
    if (
        not row
        or row.get("format_id") != data.current
        or row["question_block_ids"] != r.source["question_blocks"]
        or row["answer_block_ids"] != r.source["answer_blocks"]
    ):
        raise HTTPException(409, "题目归属已更新")
    if data.answer and not row["answer_block_ids"]:
        raise HTTPException(422, "没有来源答案，请在入库后另写参考答案")
    draft = dict(stem=data.stem, answer=data.answer)
    issues = md.check_many([draft])[0]
    if any(i["code"] in md.HARD for i in issues):
        raise HTTPException(422, "请先修复不安全的引用或无法渲染的内容")
    if not data.acknowledge:
        raise HTTPException(422, "请核对原文并确认改动")
    rev = revise(db, review, row, r.source, draft, issues, "owner", "passed")
    row.pop("format_job", None)
    row["certainty"] = "review"
    review.drafts = rows
    db.commit()
    return dict(id=rev.id)


def prepare_manual(db, review, rows, blocks):
    for row in rows:
        if row.get("format_id"):
            continue
        source = md.source_of(row, blocks)
        draft = dict(stem=md.local(source["stem"]), answer=row["answer"])
        issues = md.check_many([draft])[0]
        revise(db, review, row, source, draft, issues, "owner", "review" if issues else "passed")
