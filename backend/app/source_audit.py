"""Compare a saved question to one of its confirmed document sources."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ai_config import Strict, digest
from .ai_models import AIJob
from .answer_models import AnswerEntry, AnswerRevision
from .answers import entries_stmt
from .auth import require_admin
from .db import get_db
from .document_ir import read_ir
from .import_audit import (
    audit_input,
    confirmed_starts,
    enqueue_manual_audit,
    manual_audit_history,
    previous_manual_audit,
)
from .import_monitor import event
from .models import Category, Content
from .pdf_objective import INSTRUCTIONS_MARKER
from .scheduling import lock
from .v2_models import QuestionDocumentSource

router = APIRouter(prefix="/api/v3/answers", dependencies=[Depends(require_admin)])


def source_target(db, qid, sid):
    q = db.get(Content, qid)
    source = db.get(QuestionDocumentSource, sid)
    if not q or q.kind != "question" or q.deleted_at is not None or not source or source.question_id != qid:
        raise HTTPException(404, "题目来源不存在")
    answer = None
    if source.answer_block_ids:
        query = (
            entries_stmt(qid)
            .where(
                AnswerEntry.answer_type == "source",
                AnswerEntry.status != "archived",
                AnswerRevision.provenance["document_version"].as_string() == source.document_version,
            )
            .order_by(AnswerEntry.preferred.desc(), AnswerEntry.id.desc())
        )
        for _, revision in db.execute(query):
            evidence = revision.provenance
            if (
                evidence.get("document_id") in (source.import_id, str(source.import_id))
                and evidence.get("question_block_ids") == source.question_block_ids
                and evidence.get("block_ids") == source.answer_block_ids
            ):
                answer = revision
                break
    return q, source, answer, db.get(Category, q.category_id) if q.category_id else None


def source_versions(q, source, answer, category):
    versions = dict(
        question_version=q.version,
        document_version=source.document_version,
        answer_entry_id=answer.answer_entry_id if answer else None,
        answer_version=answer.revision_number if answer else None,
        has_original_answer=bool(source.answer_block_ids),
    )
    expected = digest(
        [
            q.id, source.id, source.import_id, source.question_block_ids, source.answer_block_ids,
            versions, [category.id, category.name, category.parent_id] if category else None,
        ]
    )
    return versions, expected


def source_audit_current(db, job):
    p = job.payload
    try:
        target = source_target(db, p["question_id"], p["document_source_id"])
    except HTTPException:
        return False
    _, expected = source_versions(*target)
    if p["fingerprint"] != expected:
        return False
    starts = confirmed_starts(db, p["document_id"], p["document_version"])
    return (p["following"] in starts) == job.units[0]["candidates"][0]["next_block_is_question"]


def source_jobs(qid, sid):
    return select(AIJob).where(
        AIJob.kind == "import_audit",
        AIJob.payload["question_id"].as_integer() == qid,
        AIJob.payload["document_source_id"].as_integer() == sid,
    ).order_by(AIJob.id.desc())


@router.get("/{qid}/document-sources/{sid}/audit")
def source_history(qid: int, sid: int, db: Session = Depends(get_db)):
    versions, expected = source_versions(*source_target(db, qid, sid))
    return dict(versions=versions, expected=expected, jobs=manual_audit_history(db, source_jobs(qid, sid)))


class ReviewSource(Strict):
    expected: str = Field(pattern=r"^[0-9a-f]{64}$")
    profile: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation: str = Field(min_length=8, max_length=80)


@router.post("/{qid}/document-sources/{sid}/audit")
def queue_source_audit(qid: int, sid: int, data: ReviewSource, db: Session = Depends(get_db)):
    lock(db)
    q, source, answer, category = source_target(db, qid, sid)
    operation = digest([qid, sid, data.model_dump()])
    if previous := previous_manual_audit(db, source_jobs(qid, sid), operation):
        return {"job_id": previous.id}
    versions, expected = source_versions(q, source, answer, category)
    if expected != data.expected:
        raise HTTPException(409, "题目、来源或答案版本已变化，请重新查看准备发送的内容")
    blocks = read_ir(db, source.import_id, source.document_version)["blocks"]
    positions = {b["id"]: i for i, b in enumerate(blocks)}
    instructions = [
        bid for note in source.citations if note["marker"] == INSTRUCTIONS_MARKER for bid in note["block_ids"]
    ]
    owned = source.question_block_ids + source.answer_block_ids + instructions
    if not source.question_block_ids or not set(owned) <= positions.keys():
        raise HTTPException(409, "原文范围无法定位，请核对所选来源")
    row = dict(
        id=str(sid),
        question_block_ids=source.question_block_ids,
        answer_block_ids=source.answer_block_ids,
        source_instruction_ids=instructions,
        inline_verdict=answer.provenance.get("inline_verdict") if answer else None,
        category_id=q.category_id,
        tags=q.tags,
    )
    item, after = audit_input(row, blocks, positions, confirmed_starts(db, source.import_id, source.document_version))
    if item is not None:
        item["has_linked_answer"] = bool(answer)
    job = enqueue_manual_audit(
        db,
        profile=data.profile,
        payload=dict(
            question_id=qid,
            document_source_id=sid,
            document_id=source.import_id,
            document_version=source.document_version,
            source_versions=versions,
            fingerprint=expected,
            following=after,
            operation=operation,
        ),
        item=item,
        saved=dict(title=q.title, stem=q.body, answer=answer.body_md if answer else ""),
        category=category,
        contract=(
            "核对 saved 里记录的已入库题目与选定原文。has_linked_answer 为假时，saved.answer 为空。"
            "若原文有答案但此来源尚未绑定参考答案，指出该缺口。若原文无答案，允许留空。"
            "只复核来源归属和题意、答案版本、分类标签一致性，保留作者的表达和故意错误。"
            "禁止改写或补写，禁止推断其他来源或当前题目之外的答案。"
        ),
    )
    event(db, source.import_id, "audit.source_queued", job=job.id, question=qid, source=sid)
    db.commit()
    return {"job_id": job.id}
