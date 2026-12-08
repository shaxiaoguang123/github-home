"""Bounded private question snapshots and conservative duplicate-review clearance."""

from sqlalchemy import select

from .ai_config import digest
from .models import Content

MAX_STEM = 6000


def draft_digest(draft):
    return digest({k: draft.get(k) for k in (
        "id", "title", "question_block_ids", "answer_block_ids", "answer", "formatted_stem",
        "source_instruction_ids", "source_dependency_ids",
    )})


def snapshot(db, drafts, *, same_batch_ids=()):
    from .ingestion import mark_duplicates

    matched = mark_duplicates(db, [dict(d) for d in drafts], same_batch_ids=same_batch_ids)
    ids = {q["id"] for row in matched for q in row["similar_questions"]}
    questions = {
        q.id: q for q in db.execute(
            select(Content.id, Content.version, Content.title, Content.body).where(
                Content.id.in_(ids), Content.kind == "question", Content.deleted_at.is_(None)
            )
        )
    } if ids else {}
    result = {}
    for row in matched:
        targets = [questions.get(q["id"]) for q in row["similar_questions"]]
        if (row["duplicate_id"] or row["similar_overflow"] or not targets
                or any(q is None or len(q.body) > MAX_STEM for q in targets)):
            continue
        result[row["id"]] = [
            dict(id=q.id, version=q.version, title=q.title, stem=q.body, fingerprint=digest([q.title, q.body]))
            for q in targets
        ]
    return result


def record(draft, item, verdict):
    targets = item.get("related_questions", [])
    if not targets:
        return
    draft["duplicate_assessment"] = dict(
        draft=draft_digest(draft),
        targets=[{k: row[k] for k in ("id", "version", "fingerprint")} for row in targets],
        comparisons=verdict.get("duplicate_comparisons", []),
    )


def distinct(db, draft):
    assessment = draft.get("duplicate_assessment") or {}
    targets = assessment.get("targets") or []
    comparisons = assessment.get("comparisons") or []
    ids = {q["id"] for q in targets}
    if (
        draft.get("duplicate_id") or draft.get("similar_overflow") or not ids
        or assessment.get("draft") != draft_digest(draft)
        or ids != {q["id"] for q in draft.get("similar_questions", [])}
        or len(comparisons) != len(ids)
        or {c.get("question_id") for c in comparisons} != ids
        or any(c.get("relation") != "different" or not c.get("reason", "").strip() for c in comparisons)
    ):
        return False
    current = {
        q.id: q for q in db.execute(
            select(Content.id, Content.version, Content.title, Content.body).where(
                Content.id.in_(ids), Content.kind == "question", Content.deleted_at.is_(None)
            )
        )
    }
    return len(current) == len(ids) and all(
        (q := current[target["id"]]).version == target["version"]
        and digest([q.title, q.body]) == target["fingerprint"]
        for target in targets
    )
