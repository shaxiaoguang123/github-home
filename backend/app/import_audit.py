"""An independent reviewer may veto automatic writes but never rewrite source material."""

from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from .ai import enqueue, profile_for
from .ai_config import digest
from .ai_models import AIJob
from .auto_import import apply_safe
from .document_ir import read_ir
from .models import ImportJob
from .schemas import StrictModel
from .v2_models import ImportReview, QuestionDocumentSource


class Verdict(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    decision: Literal["accept", "review"]
    reason: str = Field(min_length=1, max_length=400)


class Audit(StrictModel):
    verdicts: list[Verdict] = Field(min_length=1, max_length=12)


def draft_fingerprint(draft):
    from .formatting import fingerprint

    return digest(
        [fingerprint(draft), draft.get("new_category"), draft.get("rationale"), draft.get("certainty")]
    )


def schedule(db, source, review, ir):
    request = source.payload["request"]
    model = request["audit_model"]
    if digest(profile_for(db, "review", model)) != request["audit_profile"]:
        raise HTTPException(409, "复核模型已变化")
    blocks = ir["blocks"]
    positions = {b["id"]: i for i, b in enumerate(blocks)}
    rows = []
    units = []
    starts = {d["id"] for d in review.drafts}
    following = {}
    for draft in review.drafts:
        ids = draft["question_block_ids"] + draft["answer_block_ids"]
        indexes = sorted(
            {
                j
                for bid in ids
                for j in range(max(0, positions[bid] - 1), min(len(blocks), positions[bid] + 2))
            }
        )
        raw = [[blocks[i]["id"], blocks[i]["raw_text"]] for i in indexes]
        if sum(len(b[1]) for b in raw) > 18000:
            continue
        end = max(positions[b] for b in ids) + 1
        after = blocks[end]["id"] if end < len(blocks) else None
        following[draft["id"]] = after
        rows.append(
            dict(
                id=draft["id"],
                stem=draft["question_block_ids"],
                answer=draft["answer_block_ids"],
                proposed_category=bool(draft.get("new_category")),
                rationale=draft.get("rationale", ""),
                category=draft.get("category_id") or draft.get("new_category"),
                tags=draft["tags"],
                blocks=raw,
                next_block_is_question=after in starts,
                reaches_end=end == len(blocks),
            )
        )
    for i in range(0, len(rows), 4):
        units.append(
            dict(
                candidates=rows[i : i + 4],
                categories=source.units[0]["categories"],
                output_schema=Audit.model_json_schema(),
            )
        )
    if not units:
        return
    job = enqueue(
        db,
        kind="import_audit",
        role="review",
        model_id=model,
        prompt_group="import_quality",
        payload=dict(
            source=source.id,
            import_id=review.import_id,
            version=review.version,
            document_version=review.document_version,
        ),
        units=units,
        token_budget=request.get("token_limit") if source.token_budget else None,
    )
    job.prompt_snapshot = {
        **job.prompt_snapshot,
        "audit_protocol": 1,
    }
    source.payload = {**source.payload, "audit_job": job.id}
    if request.get("parallel"):
        from .parallel_import import split

        split(db, job, [[u] for u in units])
        if job.payload.get("joining"):
            job.payload = {
                **job.payload,
                "publish_by_part": True,
                "candidate_states": {
                    d["id"]: dict(
                        title=d["title"],
                        question_block_ids=d["question_block_ids"],
                        declared_answer_boundary=d.get("declared_answer_boundary", False),
                        fingerprint=draft_fingerprint(d),
                        following=following.get(d["id"]),
                    )
                    for d in review.drafts
                },
            }


def publish_group(db, job, part):
    from .import_monitor import event

    p = job.payload
    jid = p["import_id"]
    version = p["document_version"]
    review = db.get(ImportReview, jid)
    original = db.get(ImportJob, jid)
    source = db.get(AIJob, p["source"])
    if (
        not review
        or not source
        or review.document_version != version
        or original.status != "ready"
        or original.options.get("document_version") != version
        or source.payload.get("audit_job") != job.id
    ):
        event(db, jid, "audit.superseded", job=part.id)
        return
    rows = {d["id"]: dict(d) for d in review.drafts}
    starts = rows.keys() | {
        ids[0]
        for ids in db.scalars(
            select(QuestionDocumentSource.question_block_ids).where(
                QuestionDocumentSource.import_id == jid,
                QuestionDocumentSource.document_version == version,
            )
        )
        if ids
    }
    matched = set()
    skipped = 0
    for unit, result in zip(part.units, part.results, strict=True):
        inputs = {r["id"]: r for r in unit["candidates"]}
        for verdict in result["verdicts"]:
            ident = verdict["id"]
            before = p["candidate_states"][ident]
            draft = rows.get(ident)
            if (
                not draft
                or before["fingerprint"] != draft_fingerprint(draft)
                or (before["following"] in starts) != inputs[ident]["next_block_is_question"]
            ):
                skipped += 1
                continue
            draft["audit"] = verdict
            if verdict["decision"] != "accept":
                draft["certainty"] = "review"
            matched.add(ident)
    if skipped:
        event(db, jid, "audit.superseded", job=part.id, candidates=skipped)
    if matched:
        review.drafts = list(rows.values())
        db.flush()
        apply_safe(db, source, review, candidate_ids=matched, receipt_suffix=f"audit-{part.id}")


def apply(db, job, index, result):
    checked = Audit.model_validate(result)
    expected = {r["id"] for r in job.units[index]["candidates"]}
    if len(checked.verdicts) != len(expected) or {r.id for r in checked.verdicts} != expected:
        raise ValueError("incomplete_audit")
    if job.kind == "import_audit_part" or index + 1 != len(job.units):
        return
    p = job.payload
    review = db.get(ImportReview, p["import_id"])
    original = db.get(ImportJob, p["import_id"])
    source = db.get(AIJob, p["source"])
    if (
        not review
        or review.version != p["version"]
        or original.status != "ready"
        or original.options.get("document_version") != p["document_version"]
        or source.payload.get("audit_job") != job.id
    ):
        result["validation"] = "superseded"
        return
    verdicts = {v["id"]: v for part in [*job.results, result] for v in part["verdicts"]}
    review.drafts = [
        {
            **d,
            "audit": verdicts.get(d["id"]),
            "certainty": d.get("certainty")
            if verdicts.get(d["id"], {}).get("decision") == "accept"
            else "review",
        }
        for d in review.drafts
    ]
    db.flush()
    apply_safe(db, source, review)


class Classification(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    category_id: int | None
    new_category: str = Field(max_length=80)
    rationale: str = Field(min_length=1, max_length=300)
    certainty: Literal["high", "review"]


class Corrections(StrictModel):
    corrections: list[Classification] = Field(min_length=1, max_length=16)


def retry_categories(job, review, ir):
    """Append one bounded repair pass for ambiguous classifications."""
    if (job.max_calls and len(job.runs) >= job.max_calls) or len(job.units) >= 1000:
        return False
    from .parallel_import import has_separate_answers
    from .question_extraction import text_question_sections

    blocks = ir["blocks"]
    indexes = {b["id"]: i for i, b in enumerate(blocks)}
    progressive = job.payload.get("publish_by_part")
    sections = None
    candidates = []
    remaining = 12000
    for d in review.drafts:
        if d.get("flags") or d.get("gap_suggestions"):
            continue
        if progressive and (
            not d.get("declared_answer_boundary")
            or "category_unclear" not in d.get("auto_hold", {}).get("reasons", [])
        ):
            continue
        ids = d["question_block_ids"] + d["answer_block_ids"]
        prior = (d.get("rationale") or "").strip()
        if prior:
            if d.get("certainty") == "high" and bool(d.get("category_id")) != bool(d.get("new_category")):
                continue
        elif not progressive:
            if sections is None:
                sections = {}
                if not ir.get("footnotes") and not has_separate_answers(blocks):
                    sections, _ = text_question_sections(blocks)
            if (
                d["question_block_ids"] != [d["id"]]
                or not d["answer_block_ids"]
                or blocks[indexes[d["id"]]].get("adoc_unverified")
                or sections.get(d["id"]) != set(ids)
                or ids != sorted(ids, key=indexes.get)
            ):
                continue
        if progressive:
            source = [blocks[indexes[b]] for b in sorted(ids, key=indexes.get)]
        else:
            lo = min(indexes[b] for b in ids)
            hi = max(indexes[b] for b in ids)
            source = blocks[max(0, lo - 1) : hi + 2]
        context = [[b["id"], b["raw_text"]] for b in source]
        size = sum(len(text) for _, text in context)
        if size > remaining:
            continue
        candidates.append(
            dict(
                id=d["id"],
                stem=d["question_block_ids"],
                answer=d["answer_block_ids"],
                blocks=context,
                prior=prior,
            )
        )
        remaining -= size
        if len(candidates) == 16:
            break
    if not candidates:
        return False
    job.units = [
        *job.units,
        dict(
            classification_retry=True,
            candidates=candidates,
            categories=job.units[0]["categories"],
            output_schema=Corrections.model_json_schema(),
        ),
    ]
    job.progress_total = len(job.units)
    job.payload = {**job.payload, "repair_revision": review.version}
    return True


def apply_categories(db, job, index, result):
    from .ingestion import finalize_automatic

    checked = Corrections.model_validate(result)
    unit = job.units[index]
    by_id = {c.id: c for c in checked.corrections}
    if len(by_id) != len(checked.corrections) or set(by_id) != {r["id"] for r in unit["candidates"]}:
        raise ValueError("invalid_corrections")
    if any(
        c.category_id is not None and c.category_id not in {k for k, _ in unit["categories"]}
        for c in by_id.values()
    ):
        raise ValueError("invalid_category")
    jid = job.payload["import_id"]
    review = db.get(ImportReview, jid)
    original = db.get(ImportJob, jid)
    if (
        not review
        or review.version != job.payload["repair_revision"]
        or original.status != "ready"
        or original.options.get("document_version") != job.payload["document_version"]
    ):
        result["validation"] = "superseded"
        return
    review.drafts = [{**d, **by_id[d["id"]].model_dump()} if d["id"] in by_id else d for d in review.drafts]
    db.flush()
    if job.payload.get("publish_by_part"):
        apply_safe(db, job, review, candidate_ids=by_id.keys(), receipt_suffix="categories")
    else:
        finalize_automatic(db, job, review, read_ir(db, jid, review.document_version))


class Suggestion(StrictModel):
    category_id: int | None
    new_category: str = Field(max_length=80)
    tags: list[str] = Field(max_length=12)
    certainty: Literal["high", "review"]
    rationale: str = Field(min_length=1, max_length=500)


def validate_suggestion(job, result):
    from .auto_import import clean

    s = Suggestion.model_validate(result)
    if s.category_id is not None and (
        s.new_category.strip() or s.category_id not in {c[0] for c in job.units[0]["categories"]}
    ):
        raise ValueError("invalid_category")
    if s.certainty == "high" and not (s.category_id or clean(s.new_category)):
        raise ValueError("missing_category")
    if any(not clean(t) or len(t) > 80 for t in s.tags):
        raise ValueError("invalid_tag")
    return s
