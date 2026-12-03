"""Build private text samples from confirmed source ranges and score answer ownership."""

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import get_db
from .document_ir import read_ir
from .models import Attachment, Content, ImportJob
from .v2_models import QuestionDocumentSource as Source

router = APIRouter(prefix="/evaluation")
MAX_EVALUATION_CHARS = 150_000
CONTRACT = (
    "按原文顺序返回 JSON 对象，只有 questions 数组。每题只含 question（题首块 ID）和 "
    "answers（按顺序列出属于该题的所有答案块 ID）。题干续行和选项不算答案。"
    "注意跨页与分离答案。没有来源答案时返回空数组，勿补写。"
)


def confirmed_sources():
    return (
        select(Source)
        .join(Content, Source.question_id == Content.id)
        .where(Content.deleted_at.is_(None), Content.kind == "question")
    )


@router.get("/sources")
def sources(
    offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100), db: Session = Depends(get_db)
):
    groups = (
        confirmed_sources()
        .join(ImportJob, Source.import_id == ImportJob.id)
        .join(Attachment, ImportJob.attachment_id == Attachment.id)
        .with_only_columns(
            Source.import_id,
            Source.document_version,
            Attachment.name.label("filename"),
            func.count().label("questions"),
        )
        .group_by(Source.import_id, Source.document_version, Attachment.name)
    )
    rows = db.execute(
        groups.order_by(Source.import_id.desc(), Source.document_version).offset(offset).limit(limit)
    )
    return {
        "items": rows.mappings().all(),
        "total": db.scalar(select(func.count()).select_from(groups.subquery())),
    }


@router.get("/sample")
def sample(
    import_id: int = Query(gt=0),
    document_version: str = Query(pattern="^[a-f0-9]{32}$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(5, ge=1, le=20),
    db: Session = Depends(get_db),
):
    query = confirmed_sources().where(
        Source.import_id == import_id, Source.document_version == document_version
    )
    rows = db.scalars(query.order_by(Source.id).offset(offset).limit(limit)).all()
    if not rows:
        raise HTTPException(404, "该范围内没有已确认的题目来源")
    ir = read_ir(db, import_id, document_version)
    ids = set()
    expected = []
    for row in rows:
        owned = row.question_block_ids + row.answer_block_ids
        if not row.question_block_ids or len(owned) != len(set(owned)) or ids.intersection(owned):
            raise HTTPException(409, "来源块缺失或重复归属，请缩小取样范围")
        ids.update(owned)
        expected.append({"question": row.question_block_ids[0], "answers": row.answer_block_ids})
    blocks = [[b["id"], b["raw_text"]] for b in ir["blocks"] if b["id"] in ids]
    order = {bid: i for i, (bid, _) in enumerate(blocks)}
    if ids != order.keys():
        raise HTTPException(409, "部分已确认原文块无法定位，请核对来源版本")
    expected.sort(key=lambda q: order[q["question"]])
    result = {"inputs": {"blocks": blocks, "output_contract": CONTRACT}, "expected": {"questions": expected}}
    if len(json.dumps(result, ensure_ascii=False)) > MAX_EVALUATION_CHARS:
        raise HTTPException(422, "原文过长，请减少取样题数")
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    return {"sample": result, "offset": offset, "count": len(rows), "total": total}


def answer_map(data):
    """Other templates and unstructured outputs retain the ordinary field comparison."""
    if not isinstance(data.get("questions"), list):
        return None
    by_question = {}
    for item in data["questions"]:
        if not isinstance(item, dict):
            return None
        question, answers = item.get("question"), item.get("answers")
        if not isinstance(question, str) or not isinstance(answers, list):
            return None
        if question in by_question or any(not isinstance(b, str) for b in answers):
            return None
        by_question[question] = answers
    return by_question


def ownership_metrics(expected, result):
    gold, predicted = answer_map(expected), answer_map(result)
    if not gold or predicted is None:
        return None
    owners = {}
    cross = set()
    for question, answers in gold.items():
        for bid in [question, *answers]:
            if not re.fullmatch(r"p[0-9]+-b[0-9]+", bid):
                return None
        for bid in answers:
            if bid in owners or bid in gold:
                return None
            owners[bid] = question
            if bid.split("-")[0] != question.split("-")[0]:
                cross.add(question)
    matched = sum(len(set(predicted.get(q, ())).intersection(ids)) for q, ids in gold.items())
    wrong = {bid for q, ids in predicted.items() for bid in ids if bid in owners and owners[bid] != q}
    return {
        "matched_questions": len(gold.keys() & predicted.keys()),
        "expected_questions": len(gold),
        "extra_questions": len(predicted.keys() - gold.keys()),
        "missing_answers": len(owners) - matched,
        "extra_answers": sum(map(len, predicted.values())) - matched,
        "misassigned_blocks": len(wrong),
        "cross_complete": sum(predicted.get(q) == gold[q] for q in cross),
        "cross_total": len(cross),
    }
