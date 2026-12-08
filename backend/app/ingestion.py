"""Assign immutable document blocks to editable drafts, then confirm a reviewed batch."""

from __future__ import annotations

import hashlib
import heapq
import re
from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .ai_config import digest
from .ai_models import AIJob
from .answers import save_answer
from .auth import require_admin
from .content import create_content
from .db import get_db
from .document_ir import read_ir
from .import_vision import router as vision_router
from .import_vision import vision_unit
from .models import Category, Content, ImportJob
from .projects import checked_content
from .question_extraction import (
    BlockId,
    Short,
    assigned,
    chunk_units,
    collect_citations,
    detached_prose,
    disputed_footnote_answers,
    earlier_questions,
    open_question,
    separate_references,
    suggest_answer_gaps,
    verified_margin,
    worked_example_title,
)
from .question_extraction import expand_starts as expand_starts
from .schemas import ContentIn, StrictModel
from .v2_models import ImportReceipt, ImportReview, QuestionDocumentSource

router = APIRouter(prefix="/api/v2/import", dependencies=[Depends(require_admin)])
router.include_router(vision_router)

AUTOMATIC_AUTH_EXPIRED = "模型授权已失效。原文已保存，请在「智能拆题与复核」重新确认发送范围。"
AUTOMATIC_START_FAILED = "自动拆题未启动，请核对模型配置和文档后手动提交。原文已保留。"
ANSWER_LABEL = re.compile(r"^\s*\*{0,2}(?:参考答案|答(?:案)?|解答|a(?:nswer)?|solution)\s*[:：]", re.I)


def has_confirmed_review(db, jid):
    return (
        db.scalar(
            select(ImportReceipt.key)
            .where(ImportReceipt.import_id == jid, ~ImportReceipt.key.startswith("content-"))
            .limit(1)
        )
        is not None
    )


def snapshot_matches(db, drafts, matches=None):
    """Keep the exact match reviewed by clients that only send the draft revision."""
    from .imports import _duplicates, _normalized

    if not drafts:
        return []
    if matches is None:
        matches = _duplicates(db, questions_only=True)
    return [{**d, "duplicate_id": matches.get(_normalized(d["title"]))} for d in drafts]


def mark_duplicates(db, drafts, *, same_batch_ids=()):
    """Surface lexical neighbours for review. Only exact normalized titles have a default target."""
    from .imports import _normalized
    from .question_extraction import ATX_HEADING

    if not drafts:
        return drafts

    def fuzzy_title(title):
        return _normalized(re.sub(r"^\s{0,3}#{1,6}\s+", "", title))

    def visible_title(title):
        heading = ATX_HEADING.fullmatch(title)
        return _normalized(heading[2] if heading else title)

    def grams(title):
        return {title[i : i + 3] for i in range(len(title) - 2)} if len(title) >= 7 else set()

    def pairs(title):
        title = title.replace("\x1f", "")
        return {title[i : i + 2] for i in range(len(title) - 1)} if len(title) >= 7 else set()

    exact, titles, normalized_titles, fingerprints, gram_ids = {}, {}, {}, {}, {}
    postings = defaultdict(list)
    visible = defaultdict(list)
    for cid, title in db.execute(
        select(Content.id, Content.title)
        .where(Content.kind == "question", Content.deleted_at.is_(None))
        .order_by(Content.id)
    ):
        exact.setdefault(_normalized(title), cid)
        if cid not in same_batch_ids:
            key = fuzzy_title(title)
            titles[cid] = title
            if visible_key := visible_title(title):
                visible[visible_key].append(cid)
            normalized_titles[cid] = key
            fingerprints[cid] = set()
            for gram in grams(key):
                ident = gram_ids.setdefault(gram, len(gram_ids))
                fingerprints[cid].add(ident)
                postings[gram].append(cid)
    for draft in drafts:
        key = fuzzy_title(draft["title"])
        duplicate = exact.get(_normalized(draft["title"]))
        tokens = grams(key)
        # Include several shared terms even when a closer question monopolizes the rarest grams.
        rare = sorted((g for g in tokens if postings.get(g)), key=lambda g: (len(postings[g]), g))[:32]
        candidates = set()
        for gram in rare:
            candidates.update(postings[gram])
        visible_matches = set(visible.get(visible_title(draft["title"]), ()))
        candidates.update(visible_matches)
        candidates.discard(duplicate)
        known_tokens = {gram_ids[gram] for gram in tokens if gram in gram_ids}
        query_pairs = pairs(key)

        def qualifying():
            for cid in candidates:
                if cid in visible_matches:
                    yield -1, -1.0, cid
                    continue
                other = fingerprints[cid]
                similarity = 2 * len(known_tokens & other) / (len(tokens) + len(other))
                if similarity >= 0.72:
                    yield 0, -similarity, cid
                else:
                    candidate_pairs = pairs(normalized_titles[cid])
                    if query_pairs and candidate_pairs:
                        overlap = 2 * len(query_pairs & candidate_pairs) / (len(query_pairs) + len(candidate_pairs))
                        if overlap >= 0.5:
                            yield 1, -overlap, cid

        ranked = heapq.nsmallest(4, qualifying())
        draft["similar_questions"] = [{"id": cid, "title": titles[cid]} for _, _, cid in ranked[:3]]
        draft["similar_overflow"] = len(ranked) > 3
        draft["duplicate_id"] = duplicate
        flags = [f for f in draft.get("flags", []) if f != "duplicate_candidate"]
        draft["flags"] = [*flags, "duplicate_candidate"] if duplicate or ranked else flags
    return drafts


def draft_blocks(draft):
    return draft["question_block_ids"] + draft["answer_block_ids"]


def source_claims(db, jid, version):
    return [
        (source.question_id, [
            *source.question_block_ids,
            *source.answer_block_ids,
            *(bid for citation in source.citations for bid in citation["block_ids"]),
        ])
        for source in db.scalars(select(QuestionDocumentSource).where(
            QuestionDocumentSource.import_id == jid, QuestionDocumentSource.document_version == version
        ))
    ]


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


def finish_extraction(db, job, results, *, part=None):
    payload = job.payload
    jid = payload["import_id"]
    ir = read_ir(db, jid, payload["document_version"])
    original = db.get(ImportJob, jid)
    review = db.get(ImportReview, jid)
    same_version = review is not None and review.document_version == ir["document_version"]
    statuses = ("ready", "imported") if part is not None and same_version else ("ready",)
    review_changed = (
        (review.version if review else 0) != payload["expected_revision"]
        if part is None
        else review is not None and not same_version
    )
    if (
        original.status not in statuses
        or original.options.get("document_version") != ir["document_version"]
        or review_changed
    ):
        raise HTTPException(409, "原文或候选已变化，保留响应供核对")
    units = job.units if part is None else part.units
    if part is not None and review:
        # Another group or the owner may have updated the review while this request ran.
        available = set(review.unassigned)
        ready = [
            (u, r)
            for u, r in zip(units, results, strict=True)
            if available.issuperset(u["primary_block_ids"])
        ]
        if len(ready) != len(units):
            from .import_monitor import event
            from .parallel_import import authored_group

            if not authored_group(units):
                ready = []
            event(db, jid, "parts.held", job=part.id, units=len(units) - len(ready))
        if not ready:
            return False
        units, results = zip(*ready, strict=True)
    blocks = {b["id"]: b for b in ir["blocks"]}
    rows = {}
    covered = {bid for u in units for bid in u["primary_block_ids"]}
    source_heads = {bid for u in units for bid in u.get("source_question_ids", [])}
    previous_drafts = []
    if same_version:
        for draft in review.drafts:
            if not covered.intersection(draft_blocks(draft)):
                suggestions = [
                    g for g in draft.get("gap_suggestions", []) if not covered.intersection(g["block_ids"])
                ]
                previous_drafts.append({**draft, "gap_suggestions": suggestions})
    ignored = [b for b in review.ignored if b["id"] not in covered] if same_version else []
    if original.options.get("analysis_copy") and not review:
        ignored.extend({"id": bid, "reason": "outside_replay"} for bid in blocks if bid not in covered)
    first_review = not review or (part is None and not has_confirmed_review(db, jid))
    unavailable = {b["id"] for b in ignored} | {bid for d in previous_drafts for bid in draft_blocks(d)}
    remaining = blocks if first_review else review.unassigned
    unassigned = [bid for bid in remaining if bid not in covered and bid not in unavailable]
    for index, (unit, result) in enumerate(zip(units, results, strict=True)):
        previous = open_question(results[:index], units)
        earlier = earlier_questions(units[:index], results[:index])
        drafts, skipped, unknown = assigned(unit, result, previous, earlier)
        for item in skipped:
            if verified_margin(blocks[item["id"]], item["reason"]):
                ignored.append(item)
            else:
                unassigned.append(item["id"])
        unassigned += unknown
        for row in drafts:
            rid = row["id"]
            if rid in rows:
                rows[rid]["question_block_ids"] += row["question_block_ids"]
                rows[rid]["answer_block_ids"] += row["answer_block_ids"]
                rows[rid]["flags"] = list(dict.fromkeys(rows[rid]["flags"] + row["flags"]))
            else:
                rows[rid] = row
    from .markdown_checks import pdf_exponent, question_title, unresolved_source_glyph

    notes = ir.get("footnotes", [])
    citations = collect_citations(list(rows.values()), blocks, notes, covered)
    archived = {item["id"] for item in citations}
    ignored = [item for item in ignored if item["id"] not in archived] + citations
    unassigned = [bid for bid in unassigned if bid not in archived]
    unassigned.extend(sorted(separate_references(rows.values(), blocks, notes)))
    unassigned.extend(disputed_footnote_answers(rows.values(), notes))
    by_ref = {n["reference"]: n for n in notes}
    frames = {frame["stem"][0]: frame for frame in ir.get("worked_examples", [])}
    detached = {}
    next_start = len(blocks) + 1
    for row in reversed(rows.values()):
        ref = row["question_block_ids"][-1]
        if ref in by_ref and len(blocks[ref].get("note_refs", [])) == 1:
            extra = detached_prose(row, by_ref[ref], blocks, next_start)
            if extra:
                row["answer_block_ids"] = row["answer_block_ids"][len(extra) :]
                detached[row["id"]] = extra
        next_start = blocks[row["question_block_ids"][0]]["order"]
        row["source_title_ids"] = list(row["title_block_ids"])
        del row["title_block_ids"]
        prefix = row["question_block_ids"][:3]
        if (
            len(row["source_title_ids"]) == 1
            and len(prefix) == 3
            and pdf_exponent(*(blocks[bid] for bid in prefix))
        ):
            row["source_title_ids"] = prefix
        row["title"] = (row.pop("display_title", None) or question_title(row["source_title_ids"], blocks))[:500]
        frame = frames.get(row["id"])
        if frame and row["question_block_ids"] == frame["stem"]:
            row["title"] = worked_example_title(frame, blocks) or row["title"]
        answer = row["answer_block_ids"]
        row["answer"] = "\n".join(blocks[b]["raw_text"] for b in answer)
        row["source_answer_status"] = "present" if answer else "missing"
        stem = [blocks[b] for b in row["question_block_ids"][1:] if blocks[b]["raw_text"].strip()]
        first_answer = blocks[answer[0]] if answer else None
        if (
            row["id"] in source_heads
            and not row.get("declared_answer_boundary")
            and row["source_title_ids"] == [row["id"]]
            and any(block["kind"] == "code" for block in stem)
            and (
                (first_answer and (first_answer["kind"] == "code" or not ANSWER_LABEL.match(first_answer["raw_text"])))
                or (not answer and stem[0]["kind"] == "paragraph")
            )
        ):
            # A prose explanation followed by code can be the entire answer.
            row["flags"].append("uncertain_boundary")
        if row["answer"].count("```") % 2:
            row["flags"].append("code_truncated")
        if any(
            (blocks[b].get("confidence") is not None and blocks[b]["confidence"] < 0.8)
            or unresolved_source_glyph(blocks[b])
            for b in draft_blocks(row)
        ):
            row["flags"].append("ocr_uncertain")
    suggest_answer_gaps(
        list(rows.values()),
        [b for b in ir["blocks"] if b["id"] in covered],
        set(unassigned),
        notes,
        ir.get("worked_examples", []),
    )
    for rid, ids in detached.items():
        unassigned.extend(ids)
        page = blocks[ids[0]]["page"]
        rows[rid].setdefault("gap_suggestions", []).append(
            {"block_ids": ids, "first_page": page, "last_page": page, "reason": "detached_prose"}
        )
    if review is None:
        review = ImportReview(import_id=jid, document_version=ir["document_version"])
        db.add(review)
    ordered = sorted(
        [*previous_drafts, *rows.values()], key=lambda d: blocks[d["question_block_ids"][0]]["order"]
    )
    from .formatting import prepare

    prepare(db, review, list(rows.values()), blocks)
    review.drafts = snapshot_matches(db, ordered)
    review.document_version = ir["document_version"]
    review.ignored = ignored
    review.unassigned = sorted(unassigned, key=lambda bid: blocks[bid]["order"])
    db.flush()
    if payload.get("replay_prompts"):
        from .import_audit import schedule
        from .import_monitor import event

        try:
            with db.begin_nested():
                schedule(db, job, review, ir, candidate_ids=rows.keys())
        except (HTTPException, ValueError):
            original.error = "独立复核未启动，本次重拆的草稿可继续校对"
            event(db, jid, "replay.audit_unavailable", job=job.id)
    elif payload.get("request", {}).get("automatic"):
        if part is not None:
            finalize_automatic(
                db, job, review, ir, candidate_ids=rows.keys(), receipt_suffix=f"part-{part.id}"
            )
            return True
        from .import_audit import retry_categories

        if not (job.prompt_snapshot.get("category_repair") and retry_categories(job, review, ir)):
            finalize_automatic(db, job, review, ir)
    return True


def finalize_automatic(db, job, review, ir, *, candidate_ids=None, receipt_suffix=""):
    from .auto_import import apply_safe

    if job.payload["request"].get("audit_model"):
        from .import_audit import schedule

        try:
            with db.begin_nested():
                schedule(db, job, review, ir, candidate_ids=candidate_ids)
        except (HTTPException, ValueError):
            db.get(ImportJob, review.import_id).error = "独立复核未启动，草稿已保留，请手动校对"
    else:
        apply_safe(db, job, review, candidate_ids=candidate_ids, receipt_suffix=receipt_suffix)


class Analyze(StrictModel):
    parallel: bool = False
    format_ai: bool = False
    table_model: Short | None = Field(None, exclude_if=lambda v: v is None)
    table_profile: str | None = Field(None, max_length=64, exclude_if=lambda v: v is None)
    audit_model: str | None = Field(None, max_length=80)
    audit_profile: str | None = Field(None, max_length=64)
    semantic_duplicates: bool = Field(default=False, exclude_if=lambda v: not v)
    automatic: bool = False
    generate_missing: bool = False
    answer_model: str | None = Field(None, max_length=120)
    token_limit: int | None = Field(None, ge=1000, le=20_000_000)
    mode: Literal["fast", "standard", "precise"] = "standard"
    model_id: str | None = None
    model_profile: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")
    answer_profile: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")
    first_page: int | None = Field(None, ge=1)
    last_page: int | None = Field(None, ge=1)
    expected_revision: int = Field(0, ge=0)


def extraction_jobs(jid, version):
    return (
        select(AIJob.id)
        .where(
            AIJob.kind == "extract",
            AIJob.payload["import_id"].as_integer() == jid,
            AIJob.payload["document_version"].as_string() == version,
        )
        .order_by(AIJob.id.desc())
    )


@router.post("/{jid}/analyze")
def analyze(jid: int, data: Analyze, db: Session = Depends(get_db)):
    result = queue_extraction(db, jid, data)
    db.commit()
    return result


def queue_extraction(db, jid, data, *, replay_prompts=None):
    from .ai import enqueue, profile_for
    from .ai_config import current

    # Serialize launch decisions for the same document before checking for an existing paid run.
    db.execute(update(ImportJob).where(ImportJob.id == jid).values(updated_at=ImportJob.updated_at))
    ir = read_ir(db, jid)
    source = db.get(ImportJob, jid)
    review = db.get(ImportReview, jid)
    if source.status != "ready" or (review.version if review else 0) != data.expected_revision:
        raise HTTPException(409, "草稿或文档状态已变化，请刷新复核")
    if data.first_page and data.last_page and data.first_page > data.last_page:
        raise HTTPException(422, "结束页不能早于起始页")
    if any(p is not None and p > len(ir["pages"]) for p in (data.first_page, data.last_page)):
        raise HTTPException(422, "所选页超出文档范围")
    from .intake import table_permission

    table_permission(db, data.automatic and data.format_ai, data.table_model, data.table_profile)
    if data.semantic_duplicates and (not data.automatic or not data.audit_model or not data.audit_profile):
        raise HTTPException(422, "语义查重需要自动导入并明确授权复核模型")
    if source.error == AUTOMATIC_AUTH_EXPIRED and (
        not data.model_profile or (data.generate_missing and not data.answer_profile)
    ):
        raise HTTPException(409, "请核对当前模型和发送范围后重新授权")
    if data.model_profile and digest(profile_for(db, "text", data.model_id)) != data.model_profile:
        raise HTTPException(409, "拆题服务已变化，请刷新后重新授权")
    request = {
        **data.model_dump(exclude={"model_profile", "answer_profile"}),
        "first_page": data.first_page or 1,
        "last_page": data.last_page or len(ir["pages"]),
    }
    if any(
        page.get("recognition_failed") and request["first_page"] <= page["page"] <= request["last_page"]
        for page in ir["pages"]
    ):
        raise HTTPException(409, "所选范围含识别失败的页面，请先重试失败页或选择完整的识别范围")
    if data.generate_missing:
        answer_profile = digest(profile_for(db, "answer", data.answer_model))
        if data.answer_profile and answer_profile != data.answer_profile:
            raise HTTPException(409, "答案服务已变化，请刷新后重新授权")
        request["answer_profile"] = answer_profile
    active = db.scalar(
        extraction_jobs(jid, ir["document_version"])
        .where(AIJob.status.in_(["running", "queued", "paused", "interrupted"]))
        .limit(1)
    )
    if active:
        running = db.get(AIJob, active).payload
        if running.get("request") == request and running.get("replay_prompts") == replay_prompts:
            return {"job_id": active}
        raise HTTPException(409, "已有提取任务，请先完成或取消后再更改分析范围")
    confirmed = has_confirmed_review(db, jid)
    if confirmed and (not review or review.document_version != ir["document_version"]):
        raise HTTPException(409, "已确认的草稿关联旧文档版本，请在页面顶部打开新任务或新建识别任务")
    if review and review.document_version != ir["document_version"]:
        if data.first_page not in (None, 1) or data.last_page not in (None, len(ir["pages"])):
            raise HTTPException(409, "文档已经重新解析，请完整分析新版本")
    if data.automatic and (
        review or confirmed or request["first_page"] != 1 or request["last_page"] != len(ir["pages"])
    ):
        raise HTTPException(409, "自动入库只适用于首次完整分析，已有草稿请手动确认")
    registry = current(db)
    if data.generate_missing and (
        not data.automatic or not any(m.id == data.answer_model for m in registry.models)
    ):
        raise HTTPException(422, "请指定生成缺失答案的模型")
    model = next((m for m in registry.models if m.id == (data.model_id or registry.roles.get("text"))), None)
    if replay_prompts:
        from .pdf_objective import objective_frames

        approved = [
            {**block, "chapter_path": []}
            for block in ir["blocks"]
            if request["first_page"] <= block["page"] <= request["last_page"]
        ]
        ids = {block["id"] for block in approved}
        ir = {
            **ir,
            "objective_frames": objective_frames(ir["blocks"]),
            "blocks": approved,
            "footnotes": [
                note for note in ir.get("footnotes", [])
                if {note["reference"], note["label"], *note["nearby_note_blocks"]} <= ids
            ],
        }
    units = chunk_units(
        ir,
        [
            list(row)
            for row in db.execute(
                select(Category.id, Category.name)
                .order_by(Category.parent_id.is_not(None), Category.id)
                .limit(150)
            )
        ],
        data.mode,
        data.first_page,
        data.last_page,
        (model.context_limit if model else None) or 32000,
        align_questions=data.parallel,
    )
    if replay_prompts:
        for unit in units:
            unit["_contract"] += (
                "跨页题目先按语义确认题设，再找解答。题名后要求假设、给定输入或约束的句子仍属于 stem，"
                "不能仅因为出现在问号后就算答案。例：题名问函数返回值，下一行 Assume that the function only "
                "executes return 1. 是题干条件，后页 The function returns the integer one. 才是来源答案。"
                "若题名之前或之后缺少关键题设，保持未分配或降低确定性。"
            )
    if data.automatic:
        from . import ai_prompts
        from .ai_models import PromptVersion
        from .models import Tag

        known = [[t.name, t.aliases[:5]] for t in db.scalars(select(Tag).order_by(Tag.id).limit(150))]
        parents = (
            dict(
                db.execute(
                    select(Category.id, Category.parent_id).where(
                        Category.id.in_([c[0] for c in units[0]["categories"]])
                    )
                ).all()
            )
            if units
            else {}
        )
        from .models import CategoryAlias

        aliases = [
            [name, cid]
            for name, cid in db.execute(
                select(CategoryAlias.name, CategoryAlias.category_id)
                .where(CategoryAlias.category_id.in_(parents))
                .order_by(CategoryAlias.key)
                .limit(150)
            )
        ]
        for unit in units:
            if aliases:
                unit["category_aliases"] = aliases
            fields = unit["output_schema"]["$defs"]["Assignment"]
            fields["required"] = ["question", "category_id", "new_category", "tags", "rationale", "certainty"]
            fields["properties"]["new_category"]["description"] = (
                "复用已有 ID 时填空字符串。新增时填写稳定的学科或独立技术全名。"
            )
            unit["known_tags"] = known
            unit["category_parents"] = parents

    if review and review.document_version == ir["document_version"]:
        covered = {bid for u in units for bid in u["primary_block_ids"]}
        check_scope(review, covered, confirmed)
        if any(covered.intersection(draft_blocks(d)) for d in review.drafts):
            raise HTTPException(409, "所选范围已有校对稿，请另建校对副本后重拆")
    job = enqueue(
        db,
        kind="extract",
        role="text",
        prompt_group="qa_extraction",
        prompt_version_id=replay_prompts["qa_extraction"] if replay_prompts else None,
        model_id=data.model_id,
        payload={
            "import_id": jid,
            "document_version": ir["document_version"],
            "expected_revision": data.expected_revision,
            "mode": data.mode,
            "request": request,
            **({"replay_prompts": replay_prompts} if replay_prompts else {}),
        },
        units=units,
        token_budget=data.token_limit,
    )
    if source.error in (AUTOMATIC_AUTH_EXPIRED, AUTOMATIC_START_FAILED):
        source.error = ""
    if data.automatic:
        repair = ai_prompts.snapshot(db.get(PromptVersion, ai_prompts.active_ids(db)["import_repair"]))
        job.prompt_snapshot = {
            **ai_prompts.compose(
                db, job.prompt_snapshot,
                (*ai_prompts.IMPORT_PARTS, "faq_taxonomy")
                if any(unit.get("document_classification_context") for unit in units)
                else ai_prompts.IMPORT_PARTS,
            ),
            "repair": repair,
            "category_repair": ai_prompts.snapshot(
                db.get(PromptVersion, ai_prompts.active_ids(db)["category_repair"])
            ),
            "automatic_protocol": 3,
        }
    if data.parallel:
        from .parallel_import import ranges, split

        split(db, job, ranges(units, ir))
        if job.payload.get("publish_by_part") and data.audit_model:
            from .import_audit import start_stream

            try:
                with db.begin_nested():
                    start_stream(db, job)
            except (HTTPException, ValueError):
                source.error = "独立复核未启动，请核对复核模型配置"
    return {"job_id": job.id}


@router.get("/{jid}/review")
def get_review(jid: int, db: Session = Depends(get_db)):
    job = db.get(ImportJob, jid)
    if not job:
        raise HTTPException(404, "文档不存在")
    version = job.options.get("document_version")
    page = AIJob.payload["page"].as_integer()
    jobs = {
        "jobs_document_version": version,
        "review_effort": job.options.get("review_effort", {}),
        "latest_extraction_job_id": db.scalar(extraction_jobs(jid, version).limit(1)),
        "latest_page_inspection_ids": {
            str(number): task
            for number, task in db.execute(
                select(page, func.max(AIJob.id))
                .where(
                    AIJob.kind == "inspect",
                    AIJob.payload["import_id"].as_integer() == jid,
                    AIJob.payload["document_version"].as_string() == version,
                    AIJob.payload["allow_page_image"].as_boolean().is_(True),
                    func.coalesce(AIJob.payload["focus"].as_string(), "general") == "general",
                    AIJob.payload["block_id"].as_string().is_(None),
                )
                .group_by(page)
            )
        },
    }
    row = db.get(ImportReview, jid)
    if not row:
        return {"version": 0, "drafts": [], "unassigned": [], "ignored": [], **jobs}
    return {
        "version": row.version,
        **jobs,
        # A different document can add matching questions after this review was saved.
        "drafts": mark_duplicates(db, [dict(d) for d in row.drafts]),
        "unassigned": row.unassigned,
        "ignored": row.ignored,
        "document_version": row.document_version,
    }


class Editable(StrictModel):
    id: Short
    title: str = Field(min_length=1, max_length=500)
    question_block_ids: list[BlockId] = Field(min_length=1, max_length=5000)
    answer_block_ids: list[BlockId] = Field(max_length=5000)
    answer: str = Field("", max_length=500000)
    tags: list[Short] = Field(default_factory=list, max_length=30)
    category_id: int | None = None


class ReviewEdits(StrictModel):
    ignored_block_ids: list[BlockId] = Field(default_factory=list, max_length=10000)
    expected_draft_revision: int
    drafts: list[Editable] = Field(max_length=1000)


def record_review_effort(job, prior, rows, previously_ignored, ignored):
    """Count committed human corrections, including a block moved directly between questions."""
    before = {d["id"]: d for d in prior}
    after = {d["id"]: d for d in rows}
    kept = before.keys() & after.keys()

    def ownership(drafts, ignored_ids):
        owned = {bid: ("ignored", None) for bid in ignored_ids}
        for draft in drafts:
            for role in ("question_block_ids", "answer_block_ids"):
                owned.update({bid: (role, draft["id"]) for bid in draft[role]})
        return owned

    old = ownership(prior, previously_ignored)
    new = ownership(rows, ignored)
    changes = {
        "drafts_added": len(after.keys() - before.keys()),
        "drafts_removed": len(before.keys() - after.keys()),
        "title_changes": sum(before[k]["title"] != after[k]["title"] for k in kept),
        "answer_changes": sum(before[k]["answer"] != after[k]["answer"] for k in kept),
        "metadata_changes": sum(
            any(before[k][f] != after[k][f] for f in ("tags", "category_id")) for k in kept
        ),
        "blocks_reassigned": sum(old.get(bid) != new.get(bid) for bid in old.keys() | new.keys()),
    }
    if any(changes.values()):
        totals = job.options.get("review_effort", {})
        job.options = {
            **job.options,
            "review_effort": {key: totals.get(key, 0) + n for key, n in {"saves": 1, **changes}.items()},
        }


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
        unchanged = (
            prior.get("question_block_ids") == d.question_block_ids
            and prior.get("answer_block_ids") == d.answer_block_ids
            and prior.get("answer") == d.answer
            and prior.get("title") == d.title
        )
        if unchanged and prior.get("category_id") == d.category_id and prior.get("tags", []) == d.tags:
            rows.append(dict(prior))
            continue
        retained = {
            k: prior[k]
            for k in ("source_title_ids", "format_id", "format_state", "formatted_stem", "format_job")
            if unchanged and k in prior
        }
        if prior.get("question_block_ids") == d.question_block_ids:
            retained.update({k: prior[k] for k in ("source_instruction_ids", "source_section_id", "inline_verdict")
                             if k in prior})
            if prior.get("answer_block_ids") == d.answer_block_ids and prior.get("source_dependency_ids"):
                retained["source_dependency_ids"] = prior["source_dependency_ids"]
        if not unchanged and prior.get("format_id"):
            retained["previous_format"] = prior["format_id"]
            if prior["question_block_ids"] == d.question_block_ids and prior["title"] == d.title:
                retained.update({k: prior[k] for k in ("source_title_ids", "formatted_stem") if k in prior})
        rows.append(
            {
                **retained,
                **d.model_dump(),
                "source_answer_status": "present" if d.answer_block_ids else "missing",
                "flags": prior.get("flags", []),
                "chapter": prior.get("chapter", ""),
            }
        )
    ignore = set(data.ignored_block_ids)
    if not ignore <= allowed - seen:
        raise HTTPException(422, "不能忽略已分配或不存在的块")
    job = db.get(ImportJob, jid)
    record_review_effort(job, row.drafts, rows, previously_ignored, (previously_ignored | ignore) - seen)
    row.ignored = [item for item in row.ignored if item["id"] not in seen]
    row.ignored += [{"id": b, "reason": "manual"} for b in sorted(ignore - previously_ignored)]
    pending = allowed - seen - ignore - previously_ignored
    prior_by_id = {d["id"]: d for d in row.drafts}
    # Obsolete intervals and suggestions crossing a newly added question are discarded.
    ordered = sorted(rows, key=lambda d: blocks[d["question_block_ids"][0]]["order"])
    for index, d in enumerate(ordered):
        prior = prior_by_id.get(d["id"], {})
        if prior.get("question_block_ids") == d["question_block_ids"]:
            limit = (
                blocks[ordered[index + 1]["question_block_ids"][0]]["order"]
                if index + 1 < len(ordered)
                else float("inf")
            )
            d["gap_suggestions"] = [
                g
                for g in prior.get("gap_suggestions", [])
                if set(g["block_ids"])
                <= (pending | (set(d["answer_block_ids"]) if g["reason"] == "source_footnote" else set()))
                and (
                    g["reason"] == "source_footnote"
                    or (d["answer_block_ids"] and blocks[g["block_ids"][-1]]["order"] < limit)
                )
            ]
    from .formatting import prepare_manual

    prepare_manual(db, row, rows, blocks)
    row.drafts = snapshot_matches(db, rows)
    row.unassigned = sorted(pending, key=lambda b: blocks[b]["order"])
    if (
        not row.drafts and not row.unassigned
        and not job.options.get("failed_pages") and has_confirmed_review(db, jid)
    ):
        job.status = "imported"
    db.commit()
    return get_review(jid, db)


class Decision(StrictModel):
    draft_id: Short
    action: Literal["create_question", "append_source_answer", "link_existing", "skip", "defer"]
    target_question_id: int | None = None
    expected_duplicate_id: int | None = Field(default=None, gt=0)


class Confirm(StrictModel):
    idempotency_key: Short
    expected_draft_revision: int
    items: list[Decision] = Field(min_length=1, max_length=1000)
    generate_answers: bool = False


def confirm(db, jid, data, *, commit=True, automatic=False, source_order=False):
    # The second simultaneous confirmation must observe the first committed receipt.
    db.execute(update(ImportJob).where(ImportJob.id == jid).values(updated_at=ImportJob.updated_at))
    # The observed match is a precondition. Keep replay keys compatible with earlier receipts.
    fingerprint = digest(data.model_dump(exclude={"items": {"__all__": {"expected_duplicate_id"}}}))
    old = db.get(ImportReceipt, (jid, data.idempotency_key))
    if old:
        if old.fingerprint != fingerprint:
            raise HTTPException(409, "幂等键对应的请求不一致")
        return old.result
    if data.idempotency_key.startswith("content-") or (
        not automatic and data.idempotency_key.startswith("auto-")
    ):
        raise HTTPException(422, "确认请求使用了保留的键前缀")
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
    from .imports import _duplicates, _normalized

    matches = _duplicates(db, questions_only=True)
    for key, decision in decisions.items():
        if decision.action in ("skip", "defer"):
            continue
        match = matches.get(_normalized(drafts[key]["title"]))
        expected = decision.expected_duplicate_id
        legacy = "expected_duplicate_id" not in decision.model_fields_set
        if legacy:
            # Older clients explicitly link by ID, or decide from the saved draft's match.
            if decision.action != "create_question":
                continue
            expected = drafts[key].get("duplicate_id")
        if match != expected:
            if legacy:
                # Advance only the review revision so refresh can acknowledge the new match.
                row.drafts = snapshot_matches(db, row.drafts, matches)
                db.commit()
            raise HTTPException(409, "题库匹配已改变，请刷新并核对入库方式再确认")
    created = []
    answers = []
    linked = []
    processed = []
    citations_by_ref = defaultdict(list)
    for item in row.ignored:
        if item["reason"] == "citation":
            citations_by_ref[item["reference"]].append(item)
    for key, i in decisions.items():
        d = drafts[key]
        if i.action == "defer":
            continue
        processed.append(key)
        if i.action == "skip":
            continue
        from . import markdown_checks as md
        from .v2_models import FormatRevision

        revision = db.get(FormatRevision, d["format_id"]) if d.get("format_id") else None
        if i.action != "link_existing" and d.get("format_state") in ("waiting", "review"):
            raise HTTPException(409, "请先在 Markdown 审查中核对待处理内容，或等待整理完成")
        source = md.source_of(d, blocks)
        definitions = source.get("markdown_definition_blocks", {})
        if i.action == "create_question":
            raw_stem = d.get("formatted_stem", source["stem"])
            q = create_content(
                db,
                ContentIn(
                    kind="question",
                    title=d["title"],
                    body=raw_stem,
                    tags=d["tags"],
                    category_id=d["category_id"],
                    attachment_ids=[ir["attachment_id"]],
                    source=f"导入 #{jid}",
                ),
                reason="import-v2",
            )
            created.append(q.id)
            matches.setdefault(_normalized(q.title), q.id)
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
        if revision:
            revision.question_id = q.id
        linked.append(q.id)
        citations = [
            dict(
                block_ids=[item["id"] for item in note],
                marker=note[0]["marker"],
                text="\n".join(blocks[item["id"]]["raw_text"] for item in note),
            )
            for bid in d["question_block_ids"]
            if (note := citations_by_ref.get(bid))
        ]
        if d.get("source_instruction_ids") or d.get("source_dependency_ids"):
            from .pdf_objective import DEPENDENCY_MARKER, INSTRUCTIONS_MARKER

            if instructions := d.get("source_instruction_ids"):
                citations.insert(0, dict(
                    block_ids=instructions, marker=INSTRUCTIONS_MARKER, text=md.join_blocks(instructions, blocks)
                ))
            citations.extend(
                dict(block_ids=[bid], marker=DEPENDENCY_MARKER, text=blocks[bid]["raw_text"])
                for bid in d.get("source_dependency_ids", [])
            )
        if definitions:
            ids = sorted(set(definitions["stem"] + definitions["answer"]), key=lambda bid: blocks[bid]["order"])
            citations.append(dict(
                block_ids=ids, marker=md.MARKDOWN_REFERENCE_MARKER,
                text="\n".join(blocks[bid]["raw_text"] for bid in ids),
            ))
        db.add(
            QuestionDocumentSource(
                question_id=q.id,
                import_id=jid,
                document_version=row.document_version,
                question_block_ids=d["question_block_ids"],
                answer_block_ids=d["answer_block_ids"],
                citations=citations,
            )
        )
        ids = d["answer_block_ids"]
        if ids and i.action != "link_existing":
            raw = md.join_blocks(ids, blocks)
            prov = {
                "document_id": jid,
                "document_version": row.document_version,
                "attachment_id": ir["attachment_id"],
                "file_sha256": ir["file_sha256"],
                "question_block_ids": d["question_block_ids"],
                "block_ids": ids,
                "pages": sorted({blocks[b]["page"] for b in ids}),
                "format_revision": revision.id if revision else None,
                "raw_text": raw,
                "raw_sha256": hashlib.sha256(raw.encode()).hexdigest(),
                **({"inline_verdict": d["inline_verdict"], "verdict_block_id": d["question_block_ids"][0]}
                   if d.get("inline_verdict") else {}),
                **({"reference_block_ids": definitions["answer"]} if definitions.get("answer") else {}),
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
    pending = [d for d in row.drafts if d["id"] not in processed]
    row.drafts = snapshot_matches(db, pending, matches)
    original.result_ids = list(dict.fromkeys([*(original.result_ids or []), *linked]))
    if source_order:
        db.flush()
        positions = {}
        for ident, ids in db.execute(
            select(QuestionDocumentSource.question_id, QuestionDocumentSource.question_block_ids).where(
                QuestionDocumentSource.import_id == jid,
                QuestionDocumentSource.document_version == row.document_version,
            )
        ):
            if ids and ids[0] in blocks:
                positions[ident] = min(positions.get(ident, len(blocks) + 1), blocks[ids[0]]["order"])
        original.result_ids = sorted(
            original.result_ids, key=lambda ident: positions.get(ident, len(blocks) + 1)
        )
    if not row.drafts and not row.unassigned and not original.options.get("failed_pages"):
        original.status = "imported"
    jobs = []
    if data.generate_answers and linked:
        from .ai_business import Generate, queue_answers

        jobs = queue_answers(db, Generate(question_ids=list(dict.fromkeys(linked))), from_import=jid)
    result = {
        "created_question_ids": created,
        "created_answer_ids": answers,
        "confirmed_draft_ids": processed,
        "remaining_draft_count": len(row.drafts),
        "result_ids": original.result_ids,
        "job_ids": jobs,
    }
    db.add(ImportReceipt(import_id=jid, key=data.idempotency_key, fingerprint=fingerprint, result=result))
    if commit:
        db.commit()
    return result


class GenericContent(StrictModel):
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


class Inspect(StrictModel):
    draft_id: Short
    purpose: Literal["normalize", "review", "vision"]
    expected_revision: int
    page: int | None = Field(None, ge=1, le=200)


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
        page = data.page or blocks[0]["page"]
        if page not in {b["page"] for b in blocks}:
            raise HTTPException(422, "所选页不属于这道题")
        unit = vision_unit(jid, ir, page, ids)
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


class ManualReview(StrictModel):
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
