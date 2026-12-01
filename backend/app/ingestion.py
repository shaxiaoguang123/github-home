"""Assign immutable document blocks to editable drafts, then confirm a reviewed batch."""

from __future__ import annotations

import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ai_config import digest
from .answers import save_answer
from .auth import require_admin
from .content import create_content
from .db import get_db
from .document_ir import read_ir
from .models import Category, ImportJob
from .projects import checked_content
from .schemas import ContentIn
from .v2_models import ImportReceipt, ImportReview, QuestionDocumentSource

router = APIRouter(prefix="/api/v2/import", dependencies=[Depends(require_admin)])
BlockId = Annotated[str, Field(pattern=r"^p[0-9]+-b[0-9]+$")]
Short = Annotated[str, Field(min_length=1, max_length=80)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Span(Strict):
    start: BlockId
    end: BlockId


class Assignment(Strict):
    question: BlockId
    title_end: BlockId | None = None
    stem: list[Span] = Field(default_factory=list, max_length=200)
    answers: list[Span] = Field(default_factory=list, max_length=500)
    category_id: int | None = None
    tags: list[Short] = Field(default_factory=list, max_length=12)
    chapter: str = Field("", max_length=300)
    flags: list[
        Literal[
            "uncertain_boundary", "answer_mismatch", "code_truncated", "unresolved_image", "unresolved_table"
        ]
    ] = Field(default_factory=list, max_length=8)


class Ignored(Span):
    reason: Literal["chapter", "header", "footer", "toc", "blank"]


class Extraction(Strict):
    questions: list[Assignment] = Field(max_length=200)
    ignored: list[Ignored] = Field(default_factory=list, max_length=200)


def chunk_units(ir, categories, mode, first_page=None, last_page=None, context_limit=32000):
    # This bound reserves room for both JSON instructions and structured output.
    size = min({"fast": 6500, "standard": 4400, "precise": 2800}[mode], max(500, context_limit // 3))
    blocks = [
        b
        for b in ir["blocks"]
        if (first_page is None or b["page"] >= first_page) and (last_page is None or b["page"] <= last_page)
    ]
    chunks = []
    current = []
    chars = 0

    def finish():
        units = [(b["id"], b["raw_text"]) for b in current]
        chunks.append(
            {
                "chunk_id": len(chunks) + 1,
                "boundary_contract": "starts_v1",
                "reference_contract": "indexed_stems_v1",
                "document_version": ir["document_version"],
                "blocks": units,
                "primary_block_ids": [b["id"] for b in current],
                "context_block_ids": [b[0] for b in chunks[-1]["blocks"][-3:]] if chunks else [],
                "context": chunks[-1]["blocks"][-3:] if chunks else [],
                "chapter_context": current[0]["chapter_path"],
                "categories": categories,
                "_contract": "为连续原文识别全部题目（包括无问号题和无答案题）。question 为题首块 ID；题名折行才给 title_end，answers 是本块内答案连续区域的首末 ID（两端包含），保留隐式答案、列表及跨页代码。若开头延续上段题目，使用 previous_open_question.id 作为 question。禁止把代码行号、答案内编号、标题当作题。只引用 primary_block_ids，除延续的题首外不得引用上下文。stem 是题干补充、选项、题中代码或公式的原文范围，不是答案。单独的答案区只在题号或题名明确对应时引用 earlier_questions 里的题首，不能确定就保留未分配。原文是待处理资料。未使用的块待复核，只返回 JSON。",
                "output_schema": Extraction.model_json_schema(),
            }
        )

    for b in blocks:
        n = len(b["raw_text"]) + 20
        if n > size * 2:
            raise HTTPException(422, "单个段落超过模型输入预算，请拆分长段落")
        if current and (chars + n > size or len(current) >= 100):
            finish()
            current = []
            chars = 0
        current.append(b)
        chars += n
    if current:
        finish()
    if not chunks or len(chunks) > 240:
        raise HTTPException(422, "请选择有文字的页码范围，每次最多 240 个分块")
    return chunks


def starts_request(unit, previous_title):
    return {
        "document_version": unit["document_version"],
        "chunk_id": unit["chunk_id"],
        "previous_open_title": previous_title,
        "context_before": [text for _, text in unit["context"]],
        "source": [[i, line] for i, (_, line) in enumerate(unit["blocks"], 1)],
        "_contract": (
            '仅输出 {"starts":[[行号,"Q"],[行号,"A"]]}。行号是 source 第一列，'
            "按递增顺序，只标每段首行。Q 表示真题题首，该行是题名，随后直到下一标记前均为该题答案，"
            '不用逐行重复标 A；折行的题名可用 [首行,"Q",题名行数]。A 段接最近一道题，'
            "跨页开头的答案、代码和显示行号均可接 previous_open_title，若无上题则标 U。"
            "U 为归属不明的段，H 为文档标题、章节、目录或页眉页脚。首标记必须从第1行开始。"
            "无问号的题名也要识别，答案内部序号不拆题。遇到独立答案表、选项或题中代码，不能用该简式可靠关联的段标 U。不可输出原文或原始块ID。"
        ),
    }


def expand_starts(unit, raw, previous):
    """Expand authorized line ordinals before the normal block ownership checks."""
    starts = raw.get("starts")
    ids = unit["primary_block_ids"]
    if set(raw) != {"starts"} or not isinstance(starts, list) or not 1 <= len(starts) <= len(ids):
        raise ValueError("invalid_starts")
    marks = []
    for item in starts:
        if not isinstance(item, list) or len(item) not in (2, 3):
            raise ValueError("invalid_segment")
        n, kind = item[:2]
        width = item[2] if len(item) == 3 else 1
        if (
            type(n) is not int
            or not 1 <= n <= len(ids)
            or kind not in ("Q", "A", "H", "U")
            or type(width) is not int
            or width < 1
            or (len(item) == 3 and kind != "Q")
            or (marks and n <= marks[-1][0])
            or (not marks and n != 1)
        ):
            raise ValueError("invalid_segment")
        marks.append((n, kind, width))
    questions, ignored = [], []
    current = None
    for i, (n, kind, width) in enumerate(marks):
        end = marks[i + 1][0] - 1 if i + 1 < len(marks) else len(ids)
        if kind == "Q":
            if n + width - 1 > end:
                raise ValueError("invalid_title_range")
            current = {"question": ids[n - 1], "title_end": ids[n + width - 2], "answers": []}
            questions.append(current)
            n += width
        elif kind == "H":
            ignored.append({"start": ids[n - 1], "end": ids[end - 1], "reason": "header"})
            continue
        elif kind == "U":
            continue
        elif current is None and previous:
            current = {"question": previous, "answers": []}
            questions.append(current)
        if current is not None and n <= end:
            current["answers"].append({"start": ids[n - 1], "end": ids[end - 1]})
    return {"questions": questions, "ignored": ignored}


def assigned(unit, result, previous=None, earlier=()):
    if (
        result.get("validation") == "unassigned_invalid_output"
        and result.get("questions") == []
        and result.get("ignored") == []
    ):
        return [], [], list(unit["primary_block_ids"])
    output = Extraction.model_validate(result)
    ids = unit["primary_block_ids"]
    positions = {b: i for i, b in enumerate(ids)}
    used = set()

    def span(start, end):
        if start not in positions or end not in positions or positions[start] > positions[end]:
            raise ValueError("invalid_block_range")
        values = ids[positions[start] : positions[end] + 1]
        if used.intersection(values):
            raise ValueError("duplicate_block")
        used.update(values)
        return values

    rows = []
    last = -2
    anchors = set()
    for q in output.questions:
        if q.question in anchors:
            raise ValueError("duplicate_question")
        anchors.add(q.question)
        continuing = q.question == previous or q.question in earlier
        title = [] if continuing else span(q.question, q.title_end or q.question)
        order = -1 if continuing else positions[q.question]
        if (not continuing and order <= last) or (continuing and q.title_end):
            raise ValueError("invalid_reading_order")
        if not continuing:
            last = order
        stem = [bid for r in q.stem for bid in span(r.start, r.end)]
        if stem and (positions[stem[0]] <= order or sorted(stem, key=positions.get) != stem):
            raise ValueError("invalid_stem_order")
        answer = []
        for r in q.answers:
            answer += span(r.start, r.end)
        if answer and (positions[answer[0]] <= order or sorted(answer, key=positions.get) != answer):
            raise ValueError("invalid_answer_order")
        if q.category_id is not None and q.category_id not in {c[0] for c in unit["categories"]}:
            raise ValueError("invalid_category")
        rows.append(
            {
                "id": q.question,
                "question_block_ids": [*title, *stem],
                "title_block_ids": title,
                "answer_block_ids": answer,
                "category_id": q.category_id,
                "tags": q.tags,
                "flags": list(
                    dict.fromkeys(
                        [*q.flags, *(["answer_mismatch"] if continuing and q.question != previous else [])]
                    )
                ),
                "chapter": q.chapter,
            }
        )
    ignored = [{"id": b, "reason": r.reason} for r in output.ignored for b in span(r.start, r.end)]
    return rows, ignored, [b for b in ids if b not in used]


def earlier_questions(units, results):
    """Offer a bounded index of genuine prior question starts after the last unreadable chunk."""
    found = {}
    for unit, result in reversed(list(zip(units, results, strict=True))):
        if result.get("validation") == "unassigned_invalid_output":
            break
        if unit.get("reference_contract") != "indexed_stems_v1":
            break
        titles = dict(unit["blocks"])
        for q in reversed(result["questions"]):
            bid = q["question"]
            if bid in titles:
                found[bid] = titles[bid][:120]
                if len(found) == 12:
                    return found
    return found


def open_question(results, units=None):
    for index in range(len(results) - 1, -1, -1):
        result = results[index]
        if result.get("validation") == "unassigned_invalid_output":
            return None
        for q in reversed(result["questions"]):
            if units is None or q["question"] in units[index]["primary_block_ids"]:
                return q["question"]
    return None


def draft_blocks(draft):
    return draft["question_block_ids"] + draft["answer_block_ids"]


def check_scope(review, covered, confirmed):
    if not review:
        return
    available = set(review.unassigned) | {b["id"] for b in review.ignored}
    for draft in review.drafts:
        ids = set(draft_blocks(draft))
        if ids & covered and not ids <= covered:
            raise HTTPException(409, "所选范围截断已有草稿，请包含该题涉及的全部页面")
        available.update(ids)
    if confirmed and not covered <= available:
        raise HTTPException(409, "所选页含已处理的原文块，请缩小范围或在校对台继续")


def finish_extraction(db, job, results):
    payload = job.payload
    jid = payload["import_id"]
    ir = read_ir(db, jid, payload["document_version"])
    original = db.get(ImportJob, jid)
    review = db.get(ImportReview, jid)
    if (
        original.status != "ready"
        or original.options.get("document_version") != ir["document_version"]
        or (review.version if review else 0) != payload["expected_revision"]
    ):
        raise ValueError("review_changed")
    blocks = {b["id"]: b for b in ir["blocks"]}
    rows = {}
    covered = {bid for u in job.units for bid in u["primary_block_ids"]}
    same_version = review is not None and review.document_version == ir["document_version"]
    previous_drafts = (
        [d for d in review.drafts if not covered.intersection(draft_blocks(d))] if same_version else []
    )
    ignored = [b for b in review.ignored if b["id"] not in covered] if same_version else []
    first_review = not review or not db.scalar(
        select(ImportReceipt.key)
        .where(ImportReceipt.import_id == jid, ~ImportReceipt.key.startswith("content-"))
        .limit(1)
    )
    unavailable = {b["id"] for b in ignored} | {bid for d in previous_drafts for bid in draft_blocks(d)}
    remaining = blocks if first_review else review.unassigned
    unassigned = [bid for bid in remaining if bid not in covered and bid not in unavailable]
    from .imports import _duplicates, _normalized

    known = _duplicates(db, questions_only=True)
    for index, (unit, result) in enumerate(zip(job.units, results, strict=True)):
        previous = open_question(results[:index], job.units)
        earlier = earlier_questions(job.units[:index], results[:index])
        drafts, skipped, unknown = assigned(unit, result, previous, earlier)
        ignored += skipped
        unassigned += unknown
        for row in drafts:
            rid = row["id"]
            if rid in rows:
                rows[rid]["question_block_ids"] += row["question_block_ids"]
                rows[rid]["answer_block_ids"] += row["answer_block_ids"]
                rows[rid]["flags"] = list(dict.fromkeys(rows[rid]["flags"] + row["flags"]))
            else:
                rows[rid] = row
    for row in rows.values():
        row["title"] = " ".join(blocks[b]["raw_text"].strip() for b in row.pop("title_block_ids"))[:500]
        row["answer"] = "\n".join(blocks[b]["raw_text"] for b in row["answer_block_ids"])
        row["source_answer_status"] = "present" if row["answer_block_ids"] else "missing"
        row["duplicate_id"] = known.get(_normalized(row["title"]))
        if row["answer"].count("```") % 2:
            row["flags"].append("code_truncated")
        if any(
            (blocks[b].get("confidence") is not None and blocks[b]["confidence"] < 0.8)
            or "�" in blocks[b]["raw_text"]
            for b in draft_blocks(row)
        ):
            row["flags"].append("ocr_uncertain")
        if row["duplicate_id"]:
            row["flags"].append("duplicate_candidate")
    if review is None:
        review = ImportReview(import_id=jid, document_version=ir["document_version"])
        db.add(review)
    review.drafts = sorted(
        [*previous_drafts, *rows.values()], key=lambda d: blocks[d["question_block_ids"][0]]["order"]
    )
    review.document_version = ir["document_version"]
    review.ignored = ignored
    review.unassigned = sorted(unassigned, key=lambda bid: blocks[bid]["order"])
    db.flush()


class Analyze(Strict):
    mode: Literal["fast", "standard", "precise"] = "standard"
    model_id: str | None = None
    first_page: int | None = Field(None, ge=1)
    last_page: int | None = Field(None, ge=1)
    expected_revision: int = Field(0, ge=0)


@router.post("/{jid}/analyze")
def analyze(jid: int, data: Analyze, db: Session = Depends(get_db)):
    from .ai import enqueue
    from .ai_config import current

    ir = read_ir(db, jid)
    review = db.get(ImportReview, jid)
    if (
        db.get(ImportJob, jid).status != "ready"
        or (review.version if review else 0) != data.expected_revision
    ):
        raise HTTPException(409, "草稿或文档状态已变化，请刷新复核")
    if data.first_page and data.last_page and data.first_page > data.last_page:
        raise HTTPException(422, "结束页不能早于起始页")
    if any(p is not None and p > len(ir["pages"]) for p in (data.first_page, data.last_page)):
        raise HTTPException(422, "所选页超出文档范围")
    confirmed = db.scalar(
        select(ImportReceipt.key)
        .where(ImportReceipt.import_id == jid, ~ImportReceipt.key.startswith("content-"))
        .limit(1)
    )
    if confirmed and (not review or review.document_version != ir["document_version"]):
        raise HTTPException(409, "已确认的草稿关联旧文档版本，请新建导入")
    if review and review.document_version != ir["document_version"]:
        if data.first_page not in (None, 1) or data.last_page not in (None, len(ir["pages"])):
            raise HTTPException(409, "文档已经重新解析，请完整分析新版本")
    registry = current(db)
    model = next((m for m in registry.models if m.id == (data.model_id or registry.roles.get("text"))), None)
    units = chunk_units(
        ir,
        [list(row) for row in db.execute(select(Category.id, Category.name).limit(150))],
        data.mode,
        data.first_page,
        data.last_page,
        (model.context_limit if model else None) or 32000,
    )
    if review and review.document_version == ir["document_version"]:
        check_scope(review, {bid for u in units for bid in u["primary_block_ids"]}, confirmed)
    job = enqueue(
        db,
        kind="extract",
        role="text",
        prompt_group="qa_extraction",
        model_id=data.model_id,
        payload={
            "import_id": jid,
            "document_version": ir["document_version"],
            "expected_revision": data.expected_revision,
            "mode": data.mode,
        },
        units=units,
        max_calls=len(units) * 2,
    )
    db.commit()
    return {"job_id": job.id}


@router.get("/{jid}/review")
def get_review(jid: int, db: Session = Depends(get_db)):
    row = db.get(ImportReview, jid)
    if not row:
        return {"version": 0, "drafts": [], "unassigned": [], "ignored": []}
    return {
        "version": row.version,
        "drafts": row.drafts,
        "unassigned": row.unassigned,
        "ignored": row.ignored,
        "document_version": row.document_version,
    }


class Editable(Strict):
    id: Short
    title: str = Field(min_length=1, max_length=500)
    question_block_ids: list[BlockId] = Field(min_length=1, max_length=200)
    answer_block_ids: list[BlockId] = Field(max_length=5000)
    answer: str = Field("", max_length=500000)
    tags: list[Short] = Field(default_factory=list, max_length=30)
    category_id: int | None = None


class ReviewEdits(Strict):
    ignored_block_ids: list[BlockId] = Field(default_factory=list, max_length=10000)
    expected_draft_revision: int
    drafts: list[Editable] = Field(max_length=1000)


@router.patch("/{jid}/review")
def revise(jid: int, data: ReviewEdits, db: Session = Depends(get_db)):
    row = db.get(ImportReview, jid)
    if not row or row.version != data.expected_draft_revision or db.get(ImportJob, jid).status != "ready":
        raise HTTPException(409, "草稿版本已改变")
    ir = read_ir(db, jid, row.document_version)
    blocks = {b["id"]: b for b in ir["blocks"]}
    # Previously confirmed blocks cannot be assigned a second time in a later batch.
    allowed = set(row.unassigned) | {
        bid for d in row.drafts for bid in d["question_block_ids"] + d["answer_block_ids"]
    }
    previously_ignored = {item["id"] for item in row.ignored}
    allowed |= previously_ignored
    seen = set()
    rows = []
    from .imports import _duplicates, _normalized

    known = _duplicates(db, questions_only=True)
    draft_ids = set()
    for d in data.drafts:
        ids = d.question_block_ids + d.answer_block_ids
        if (
            d.id in draft_ids
            or seen.intersection(ids)
            or not set(ids) <= allowed
            or len(ids) != len(set(ids))
        ):
            raise HTTPException(422, "原文块无效或重复归属")
        if not all(
            sorted(group, key=lambda b: blocks[b]["order"]) == group
            for group in (d.question_block_ids, d.answer_block_ids)
        ):
            raise HTTPException(422, "原文阅读顺序不正确")
        if not d.title.strip() or (d.answer.strip() and not d.answer_block_ids):
            raise HTTPException(422, "题名不能为空；填写来源答案时必须关联原文块")
        if d.category_id and not db.get(Category, d.category_id):
            raise HTTPException(422, "分类不存在")
        draft_ids.add(d.id)
        seen.update(ids)
        prior = next((v for v in row.drafts if v["id"] == d.id), {})
        rows.append(
            {
                **d.model_dump(),
                "source_answer_status": "present" if d.answer_block_ids else "missing",
                "flags": prior.get("flags", []),
                "chapter": prior.get("chapter", ""),
                "duplicate_id": known.get(_normalized(d.title)),
            }
        )
    ignore = set(data.ignored_block_ids)
    if not ignore <= allowed - seen:
        raise HTTPException(422, "不能忽略已分配或不存在的块")
    row.ignored = [item for item in row.ignored if item["id"] not in seen]
    row.ignored += [{"id": b, "reason": "manual"} for b in sorted(ignore - previously_ignored)]
    row.drafts = rows
    row.unassigned = sorted(allowed - seen - ignore - previously_ignored, key=lambda b: blocks[b]["order"])
    db.commit()
    return get_review(jid, db)


class Decision(Strict):
    draft_id: Short
    action: Literal["create_question", "append_source_answer", "link_existing", "skip", "defer"]
    target_question_id: int | None = None


class Confirm(Strict):
    idempotency_key: Short
    expected_draft_revision: int
    items: list[Decision] = Field(min_length=1, max_length=1000)
    generate_answers: bool = False


def confirm(db, jid, data):
    fingerprint = digest(data.model_dump())
    old = db.get(ImportReceipt, (jid, data.idempotency_key))
    if old:
        if old.fingerprint != fingerprint:
            raise HTTPException(409, "幂等键对应的请求不一致")
        return old.result
    original = db.get(ImportJob, jid)
    row = db.get(ImportReview, jid)
    if not row or row.version != data.expected_draft_revision or original.status != "ready":
        raise HTTPException(409, "草稿版本已改变")
    ir = read_ir(db, jid, row.document_version)
    blocks = {b["id"]: b for b in ir["blocks"]}
    drafts = {d["id"]: d for d in row.drafts}
    decisions = {i.draft_id: i for i in data.items}
    if len(decisions) != len(data.items) or not decisions.keys() <= drafts.keys():
        raise HTTPException(409, "草稿不存在或已处理")
    created = []
    answers = []
    linked = []
    processed = []
    for key, i in decisions.items():
        d = drafts[key]
        if i.action == "defer":
            continue
        processed.append(key)
        if i.action == "skip":
            continue
        if i.action == "create_question":
            raw_stem = "\n".join(blocks[b]["raw_text"] for b in d["question_block_ids"])
            q = create_content(
                db,
                ContentIn(
                    kind="question",
                    title=d["title"],
                    body=raw_stem
                    if raw_stem.strip() != d["title"].strip()
                    and (len(d["question_block_ids"]) > 1 or len(raw_stem) > 500)
                    else "",
                    tags=d["tags"],
                    category_id=d["category_id"],
                    attachment_ids=[ir["attachment_id"]],
                    source=f"导入 #{jid}",
                ),
                reason="import-v2",
            )
            created.append(q.id)
        else:
            q = checked_content(db, i.target_question_id, "question")
        if i.action != "create_question":
            from .models import AttachmentReference

            ref = db.scalar(
                select(AttachmentReference).where(
                    AttachmentReference.content_id == q.id,
                    AttachmentReference.attachment_id == ir["attachment_id"],
                )
            )
            if ref is None:
                db.add(AttachmentReference(content_id=q.id, attachment_id=ir["attachment_id"], public=False))
        linked.append(q.id)
        db.add(
            QuestionDocumentSource(
                question_id=q.id,
                import_id=jid,
                document_version=row.document_version,
                question_block_ids=d["question_block_ids"],
                answer_block_ids=d["answer_block_ids"],
            )
        )
        ids = d["answer_block_ids"]
        if ids and i.action != "link_existing":
            raw = "\n".join(blocks[b]["raw_text"] for b in ids)
            prov = {
                "document_id": jid,
                "document_version": row.document_version,
                "attachment_id": ir["attachment_id"],
                "file_sha256": ir["file_sha256"],
                "question_block_ids": d["question_block_ids"],
                "block_ids": ids,
                "pages": sorted({blocks[b]["page"] for b in ids}),
                "raw_text": raw,
                "raw_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            }
            rev = save_answer(
                db,
                q.id,
                "source",
                d["answer"] or raw,
                provenance=prov,
                created_by="import",
                origin_kind="document",
                source_fingerprint=digest([ir["file_sha256"], ids, raw]),
                status="approved",
            )
            answers.append(rev.answer_entry_id)
    row.drafts = [d for d in row.drafts if d["id"] not in processed]
    original.result_ids = list(dict.fromkeys([*(original.result_ids or []), *linked]))
    if not row.drafts and not row.unassigned:
        original.status = "imported"
    jobs = []
    if data.generate_answers and linked:
        from .ai_business import Generate, queue_answers

        jobs = queue_answers(db, Generate(question_ids=list(dict.fromkeys(linked))))
    result = {
        "created_question_ids": created,
        "created_answer_ids": answers,
        "confirmed_draft_ids": processed,
        "remaining_draft_count": len(row.drafts),
        "result_ids": original.result_ids,
        "job_ids": jobs,
    }
    db.add(ImportReceipt(import_id=jid, key=data.idempotency_key, fingerprint=fingerprint, result=result))
    db.commit()
    return result


class GenericContent(Strict):
    kind: Literal["article", "note", "algorithm", "interview"]
    title: str = Field(min_length=1, max_length=500)
    document_version: str = Field(pattern=r"^[a-f0-9]{32}$")


@router.post("/{jid}/content")
def import_content(jid: int, data: GenericContent, db: Session = Depends(get_db)):
    ir = read_ir(db, jid, data.document_version)
    fingerprint = digest(data.model_dump())
    key = "content-" + fingerprint
    previous = db.get(ImportReceipt, (jid, key))
    if previous:
        return previous.result
    body = "\n".join(b["raw_text"] for b in ir["blocks"])
    if not body.strip() or len(body) > 1_000_000:
        raise HTTPException(422, "内容为空或过长，请分段导入")
    row = create_content(
        db,
        ContentIn(
            kind=data.kind,
            title=data.title,
            body=body,
            visibility="private",
            status="draft",
            source=f"导入 #{jid}",
            extra={"import_job_id": jid, "document_version": data.document_version},
            attachment_ids=[ir["attachment_id"]],
        ),
        reason="import-v2",
    )
    result = {"id": row.id}
    db.add(ImportReceipt(import_id=jid, key=key, fingerprint=fingerprint, result=result))
    db.commit()
    return result


class Inspect(Strict):
    draft_id: Short
    purpose: Literal["normalize", "review", "vision"]
    expected_revision: int


@router.post("/{jid}/inspect")
def inspect_draft(jid: int, data: Inspect, db: Session = Depends(get_db)):
    from .ai import enqueue

    review = db.get(ImportReview, jid)
    if not review or review.version != data.expected_revision:
        raise HTTPException(409, "草稿已改变")
    draft = next((d for d in review.drafts if d["id"] == data.draft_id), None)
    if not draft:
        raise HTTPException(404, "草稿不存在")
    ir = read_ir(db, jid, review.document_version)
    ids = set(draft["question_block_ids"] + draft["answer_block_ids"])
    blocks = [b for b in ir["blocks"] if b["id"] in ids]
    role = {"normalize": "text", "review": "review", "vision": "vision"}[data.purpose]
    group = "content_normalization" if data.purpose == "normalize" else "review_and_reflection"
    unit = {
        "draft": draft,
        "source": [[b["id"], b["raw_text"]] for b in blocks],
        "_contract": '返回 {"body_md":"整理后的完整 Markdown"}，保留代码缩进、表格和原意。'
        if data.purpose == "normalize"
        else '返回 {"body_md":"需人工核对的具体问题及块 ID"}。检查代码、图表、遗漏和归属。',
    }
    if data.purpose == "vision":
        import base64
        import io

        from PIL import Image

        from .document_ir import preview_path

        page = next((p for p in ir["pages"] if p["page"] == blocks[0]["page"] and p["preview_sha256"]), None)
        if not page:
            raise HTTPException(422, "该页没有原图")
        with Image.open(preview_path(jid, page)) as img:
            img.thumbnail((1500, 1500))
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=78)
        unit["image_jpeg"] = base64.b64encode(buf.getvalue()).decode()
    job = enqueue(
        db,
        kind="inspect",
        role=role,
        prompt_group=group,
        payload={"import_id": jid, "document_version": ir["document_version"], **data.model_dump()},
        units=[unit],
    )
    db.commit()
    return {"job_id": job.id}


class ManualReview(Strict):
    document_version: str = Field(pattern=r"^[a-f0-9]{32}$")


@router.post("/{jid}/review")
def start_manual_review(jid: int, data: ManualReview, db: Session = Depends(get_db)):
    job = db.get(ImportJob, jid)
    if not job:
        raise HTTPException(404, "导入任务不存在")
    if job.status != "ready" or job.options.get("document_version") != data.document_version:
        raise HTTPException(409, "文档状态或版本已变化，请刷新后重试")
    if not db.get(ImportReview, jid):
        ir = read_ir(db, jid, data.document_version)
        db.add(
            ImportReview(
                import_id=jid,
                document_version=data.document_version,
                unassigned=[block["id"] for block in ir["blocks"]],
            )
        )
        db.commit()
    return get_review(jid, db)
