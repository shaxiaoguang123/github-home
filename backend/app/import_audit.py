"""An independent reviewer may veto automatic writes but never rewrite source material."""

import re
from time import time
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import func, select

from .ai import enqueue, profile_for, validate_job_input
from .ai_config import current, digest
from .ai_models import AIJob, Dispatch
from .ai_prompts import compose
from .auto_import import (
    CATEGORY_SCOPE,
    apply_safe,
    category_context,
    category_has_language_conflict,
    category_scope,
    language_key,
)
from .document_ir import read_ir
from .models import ImportJob
from .schemas import StrictModel
from .v2_models import ImportReview, QuestionDocumentSource


class Verdict(StrictModel):
    id: str = Field(min_length=1, max_length=80)
    decision: Literal["accept", "review"]
    reason: str = Field(min_length=1, max_length=400)
    review_scope: Literal["source_claim"] | None = None


class Audit(StrictModel):
    verdicts: list[Verdict] = Field(min_length=1, max_length=12)


class AuthoredVerdict(Verdict):
    omit_tags: list[str] = Field(default_factory=list, max_length=30)


class AuthoredAudit(StrictModel):
    verdicts: list[AuthoredVerdict] = Field(min_length=1, max_length=12)


class DuplicateComparison(StrictModel):
    question_id: int = Field(gt=0)
    relation: Literal["same", "different", "uncertain"]
    reason: str = Field(min_length=1, max_length=300)


class SemanticVerdict(Verdict):
    duplicate_comparisons: list[DuplicateComparison] = Field(default_factory=list, max_length=3)


class AuthoredSemanticVerdict(AuthoredVerdict):
    duplicate_comparisons: list[DuplicateComparison] = Field(default_factory=list, max_length=3)


class SemanticAudit(StrictModel):
    verdicts: list[SemanticVerdict] = Field(min_length=1, max_length=12)


class AuthoredSemanticAudit(StrictModel):
    verdicts: list[AuthoredSemanticVerdict] = Field(min_length=1, max_length=12)


def audit_schema(authored, semantic):
    return (AuthoredSemanticAudit if authored else SemanticAudit) if semantic else (AuthoredAudit if authored else Audit)


AUTHORED_POLICY = """
作者边界复核协议 v2。authored_pair=true 表示程序已按作者折叠答案、题号或显式答案标注核对题答对应关系。逐项检查原文是否被完整保留、主分类是否与内容匹配。
题目可以由标题、规则、例子和代码共同表述，无须出现问号或“实现”这类指令。源答案中的简化、局限或可疑实现属于原文内容，保留原样。只在能指出缺少或错配的原文块、明显不相关的主分类等实际导入问题时返回 review。
标签单独核对。若题目和主分类合格，只需去掉没有证据的 AI 标签时返回 accept，omit_tags 按输入 tags 的原始写法列出要去掉的标签，可以为空。不得添加或改写标签。
instructions 表示作者为多道独立题写下的共用说明，核对题目时应一并阅读。它是题设说明，不属于答案范围。
numbered_part=true 表示程序已核对编号小题和对应解答，并排除其他已配对小题的原文。编号后的断言可以是完整判断题。公式中的上标可能单列为原文块，应连读连续的题干或答案块。
inline_verdict 是作者印在判断题开头的 T 或 F，后面的 Solution 是解释。两者共同组成参考答案。保留原文定位及题干的断言措辞。
题目若直接考查插件的规则或配置，优先按该插件的完整技术名核对主分类。若题意和解答能够脱离插件成立，再判断是否更适合宿主工具或编程语言。
verified_proof_ends 中的原文块，末尾的替换字符已由本地页图核对为证毕方块。块中其余字符仍应按原文核对。
prerequisite_parts 是本小问提到的前置小问原文位置。核对本小问与自身答案时保留这些引用，题组依赖由校对流程处理。
正例：循环缓冲区的规则与作者配对的实现均完整，分类正确，尽管无显式命令也选 accept。
反例：题号 8 的源代码被归到题号 7，选 review 并引用错归块。不要把对代码正确性的评价写成归属问题。
提交前核对 decision 与 reason 一致。若确有归属疑点且不能确认，返回 review。仍只输出符合 output_schema 的 JSON。
""".strip()

PREMISE = re.compile(r"^(?:(?:assume|suppose|given) that\b|假设|给定|已知)", re.IGNORECASE)
TABLE_POLICY = (
    "docx_table_pair 是服务端核对过的 Word 原生表格行、题目章节和作者答案分隔。rows 按原行、原列排列，"
    "请核对保留的单元格、题答归属和分类。原答案的计算或结论属于来源内容，禁止重算后改写或改变归属。"
    "例：原表的两值为 24 和 35，原答案称差值为 12，只要两列和原答按原样归属且分类正确，就可通过原文复核。"
    "若希望记录原答案结论的疑问，且没有发现归属、布局或分类问题，只在有 docx_table_pair 时返回 "
    "decision=review、review_scope=source_claim 和原答案意见。发现丢列、遗漏、错题或分类问题时返回普通 review。"
)


def docx_table_pair(draft, blocks, positions, section):
    from .ingestion import ANSWER_LABEL

    stem, answer = draft["question_block_ids"], draft["answer_block_ids"]
    ids = stem + answer
    if (
        not answer
        or len(ids) != len(section)
        or set(ids) != section
        or ids != sorted(ids, key=positions.get)
        or not blocks[positions[stem[0]]].get("heading_level")
    ):
        return None
    labels = [
        bid
        for bid in ids
        if blocks[positions[bid]]["kind"] == "paragraph"
        and ANSWER_LABEL.match(blocks[positions[bid]]["raw_text"])
    ]
    if labels != [answer[0]]:
        return None
    tables = []
    for bid in ids:
        b = blocks[positions[bid]]
        if b["kind"] != "table":
            continue
        rows = [line.split("\t") for line in b["raw_text"].splitlines()]
        if b["extraction_method"] != "docx" or not 2 <= len(rows) <= 64:
            return None
        width = len(rows[0])
        if not 1 <= width <= 16 or any(len(row) != width for row in rows):
            return None
        display = ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows]
        display.insert(1, "| " + " | ".join(["---"] * width) + " |")
        if "\n".join(display) != b.get("markdown"):
            return None
        tables.append(dict(id=bid, field="stem" if bid in stem else "answer", rows=rows))
    return dict(answer_start=answer[0], tables=tables) if tables else None


def source_claim_note(verdict, item):
    if (
        item.get("docx_table_pair")
        and verdict["decision"] == "review"
        and verdict.get("review_scope") == "source_claim"
    ):
        return verdict["reason"]
    return ""


def source_verdict(verdict, item):
    if note := source_claim_note(verdict, item):
        return dict(
            id=verdict["id"],
            decision="accept",
            reason="已按作者标注保留表格和来源答案",
            source_note=note,
        )
    return verdict


def source_notes(unit, result):
    inputs = {item["id"]: item for item in unit.get("candidates", [])}
    notes = []
    for verdict in (result or {}).get("verdicts", []):
        ident = verdict["id"]
        item = inputs.get(ident, {})
        if note := source_claim_note(verdict, item):
            notes.append(dict(id=ident, title=dict(item["blocks"]).get(ident, ident), note=note))
    return notes


def cross_page_premise(candidate):
    if not candidate["answer"]:
        return False
    first, *rest = candidate["answer"]
    page = candidate["stem"][0].split("-", 1)[0] + "-"
    return (
        first.startswith(page)
        and any(not block.startswith(page) for block in rest)
        and bool(PREMISE.match(dict(candidate["blocks"]).get(first, "").lstrip()))
    )


def draft_fingerprint(draft):
    from .formatting import fingerprint

    state = [fingerprint(draft), draft.get("new_category"), draft.get("rationale"), draft.get("certainty")]
    if draft.get("manual_audit_job"):
        state.append(draft["manual_audit_job"])
    return digest(state)


def audit_input(draft, blocks, positions, starts, *, allowed=None, numbered_blocks=None):
    ids = draft["question_block_ids"] + draft["answer_block_ids"]
    instructions = [bid for bid in draft.get("source_instruction_ids", []) if allowed is None or bid in allowed]
    prerequisites = [bid for bid in draft.get("source_dependency_ids", []) if allowed is None or bid in allowed]
    indexes = sorted(
        {
            j
            for bid in ids
            for j in range(max(0, positions[bid] - 1), min(len(blocks), positions[bid] + 2))
        } | {positions[bid] for bid in instructions}
    )
    other_parts = numbered_blocks.difference(ids, instructions) if numbered_blocks is not None else set()
    raw = [
        [blocks[i]["id"], blocks[i]["raw_text"]]
        for i in indexes
        if (allowed is None or blocks[i]["id"] in allowed) and blocks[i]["id"] not in other_parts
    ]
    if sum(len(b[1]) for b in raw) > 18000:
        return None, None
    proof_ends = [bid for bid, _ in raw if blocks[positions[bid]].get("pdf_proof_end")]
    end = max(positions[b] for b in ids) + 1
    after = blocks[end]["id"] if end < len(blocks) else None
    return dict(
        id=draft["id"],
        stem=draft["question_block_ids"],
        answer=draft["answer_block_ids"],
        **({"instructions": instructions} if instructions else {}),
        **({"prerequisite_parts": prerequisites} if prerequisites else {}),
        **({"numbered_part": True} if numbered_blocks is not None else {}),
        **({"inline_verdict": draft["inline_verdict"]} if draft.get("inline_verdict") else {}),
        **({"verified_proof_ends": proof_ends} if proof_ends else {}),
        proposed_category=bool(draft.get("new_category")),
        rationale=draft.get("rationale", ""),
        category=draft.get("category_id") or draft.get("new_category"),
        tags=draft["tags"],
        blocks=raw,
        next_block_is_question=after in starts,
        reaches_end=end == len(blocks),
    ), after


def confirmed_starts(db, jid, version):
    return {
        ids[0]
        for ids in db.scalars(
            select(QuestionDocumentSource.question_block_ids).where(
                QuestionDocumentSource.import_id == jid,
                QuestionDocumentSource.document_version == version,
            )
        )
        if ids
    }


def known_starts(db, review):
    return {d["id"] for d in review.drafts} | confirmed_starts(db, review.import_id, review.document_version)


def manual_target(db, job):
    p = job.payload
    original = db.get(ImportJob, p["import_id"])
    review = db.get(ImportReview, p["import_id"])
    if (
        not original
        or not review
        or original.status != "ready"
        or review.document_version != p["document_version"]
        or original.options.get("document_version") != review.document_version
    ):
        return None
    row = next((d for d in review.drafts if d["id"] == p["manual_candidate"]), None)
    fingerprint = p.get("adopted_fingerprint", p["fingerprint"])
    if not row or draft_fingerprint(row) != fingerprint or row.get("format_state") == "waiting":
        return None
    if (p["following"] in known_starts(db, review)) != job.units[0]["candidates"][0]["next_block_is_question"]:
        return None
    return review, row


def manual_audit_current(db, job):
    if "document_source_id" in job.payload:
        from .source_audit import source_audit_current

        return source_audit_current(db, job)
    return bool(manual_target(db, job))


def manual_audit_history(db, query):
    jobs = db.scalars(query.limit(12)).all()
    queued = [j.id for j in jobs if j.status == "queued"]
    occupied = (
        dict(
            db.execute(
                select(Dispatch.job_id, func.max(Dispatch.expires))
                .where(Dispatch.job_id.in_(queued), Dispatch.state == "resend_authorized")
                .group_by(Dispatch.job_id)
            ).all()
        )
        if queued
        else {}
    )
    now = time()
    return [
        dict(
            id=j.id,
            status=j.status,
            attempt=j.attempt,
            error=j.error_code,
            model=j.model_snapshot["model_id"],
            prompt=j.prompt_snapshot["version"],
            current=(not j.results or j.results[0].get("validation") != "superseded")
            and manual_audit_current(db, j),
            prior_slot_seconds=max(0, int(occupied.get(j.id, 0) - now + 1)),
            adopted="adopted_fingerprint" in j.payload,
            result=j.results[0]["verdicts"][0] if j.results else None,
            versions=j.payload.get("source_versions"),
            updated=j.updated_at,
        )
        for j in jobs
    ]


def previous_manual_audit(db, query, operation):
    job = db.scalar(query.where(AIJob.payload["operation"].as_string() == operation).limit(1))
    if job:
        return job
    if db.scalar(query.where(AIJob.status.in_(("queued", "running", "paused", "interrupted"))).limit(1)):
        raise HTTPException(409, "此处还有未结束的复核，请先处理该次任务")
    return None


def enqueue_manual_audit(db, *, profile, payload, item, saved, category, contract):
    roles = current(db).roles
    model = roles.get("review") or roles.get("text")
    if digest(profile_for(db, "review", model)) != profile:
        raise HTTPException(409, "发送配置已变化")
    if item is None or sum(map(len, saved.values())) + sum(len(b[1]) for b in item["blocks"]) > 30000:
        raise HTTPException(422, "本题和原文超过单次复核范围")
    job = enqueue(
        db,
        kind="import_audit",
        role="review",
        model_id=model,
        prompt_group="import_quality",
        payload=payload,
        units=[
            dict(
                candidates=[{**item, "saved": saved}],
                categories=[[category.id, category.name, category.parent_id]] if category else [],
                output_schema=AuthoredAudit.model_json_schema(),
                _contract=contract,
            )
        ],
    )
    job.prompt_snapshot = {
        **job.prompt_snapshot,
        "audit_protocol": 2,
        "system_prompt": job.prompt_snapshot["system_prompt"] + "\n" + AUTHORED_POLICY,
    }
    return job


def complete_author_boundaries(source):
    return bool(source.units) and all(unit.get("source_answer_frames") for unit in source.units)


def enqueue_audit(db, source, units, *, revision=None, stream=False):
    request = source.payload["request"]
    model = request["audit_model"]
    if digest(profile_for(db, "review", model)) != request["audit_profile"]:
        raise HTTPException(409, "复核模型已变化")
    payload = dict(
        source=source.id,
        import_id=source.payload["import_id"],
        version=revision,
        document_version=source.payload["document_version"],
    )
    replay_prompts = source.payload.get("replay_prompts", {})
    if replay_prompts:
        payload["replay_review"] = True
    if stream:
        payload.update(
            source_stream=True,
            source_queued_at=source.created_at.timestamp(),
            joining=True,
            children=[],
            publish_by_part=True,
            candidate_states={},
        )
    job = enqueue(
        db,
        kind="import_audit",
        role="review",
        model_id=model,
        prompt_group="import_quality",
        prompt_version_id=replay_prompts.get("import_quality"),
        payload=payload,
        units=units,
        token_budget=request.get("token_limit") if source.token_budget else None,
    )
    authored = stream or bool(replay_prompts) or complete_author_boundaries(source)
    authored = authored or any(item.get("docx_table_pair") for unit in units for item in unit["candidates"])
    job.prompt_snapshot = {
        **job.prompt_snapshot,
        "audit_protocol": 2 if authored else 1,
        "semantic_duplicates": bool(request.get("semantic_duplicates")) and not bool(replay_prompts),
        "system_prompt": job.prompt_snapshot["system_prompt"] + ("\n" + AUTHORED_POLICY if authored else ""),
    }
    groups = []
    if any(unit.get("document_classification_context") for unit in source.units):
        groups.append("faq_taxonomy")
    if job.prompt_snapshot["semantic_duplicates"]:
        groups.append("duplicate_audit")
    if groups:
        job.prompt_snapshot = compose(db, job.prompt_snapshot, groups)
    source.payload = {**source.payload, "audit_job": job.id}
    return job


def start_stream(db, source):
    return enqueue_audit(db, source, [], stream=True)


def authored_starts(source):
    return {f["stem"][0] for u in source.units for f in u.get("source_answer_frames", [])}


def schedule(db, source, review, ir, *, candidate_ids=None):
    from .parallel_import import append_groups, split
    from .question_extraction import text_question_sections

    replay = bool(source.payload.get("replay_prompts"))
    semantic = bool(source.payload["request"].get("semantic_duplicates")) and not replay
    stream = candidate_ids is not None and not replay
    if candidate_ids is not None and not candidate_ids:
        return
    category_labels = dict(source.units[0]["categories"])
    job = None
    if stream:
        context = category_context(source.units, {b["id"]: b for b in ir["blocks"]})
        job = (
            db.get(AIJob, source.payload["audit_job"])
            if source.payload.get("audit_job")
            else start_stream(db, source)
        )
        if not job.payload.get("joining") or job.status == "cancelled":
            raise HTTPException(409, "独立复核已结束")
        candidate_ids = set(candidate_ids) - job.payload["candidate_states"].keys()
        if source.payload.get("joining"):
            pending = {
                d["id"]: CATEGORY_SCOPE if category_scope(d, category_labels, context) else "category_unclear"
                for d in review.drafts
                if d["id"] in candidate_ids
                and not d.get("flags")
                and not d.get("gap_suggestions")
                and (
                    d.get("certainty") != "high"
                    or not (d.get("rationale") or "").strip()
                    or bool(d.get("category_id")) == bool(d.get("new_category"))
                    or category_scope(d, category_labels, context)
                )
            }
            if pending:
                review.drafts = [
                    {**d, "auto_hold": {"reasons": [pending[d["id"]]], "pages": []}}
                    if d["id"] in pending
                    else d
                    for d in review.drafts
                ]
                candidate_ids -= pending.keys()
    blocks = ir["blocks"]
    positions = {b["id"]: i for i, b in enumerate(blocks)}
    word_sections = {}
    if any(b["kind"] == "table" and b["extraction_method"] == "docx" for b in blocks):
        word_sections, _ = text_question_sections(blocks)
    rows = []
    units = []
    starts = known_starts(db, review) if replay else {d["id"] for d in review.drafts}
    authored = stream or replay or complete_author_boundaries(source)
    if authored:
        starts.update(authored_starts(source))
    allowed = (
        {bid for u in source.units for bid in u["primary_block_ids"] + u.get("context_block_ids", [])}
        if replay
        else None
    )
    numbered = {
        f["stem"][0]: f for unit in source.units for f in unit.get("source_answer_frames", [])
        if "instructions" in f
    }
    numbered_blocks = {
        bid for f in numbered.values() for bid in f["stem"] + f["answer"] + f["layout"]
    }
    faq_context = {
        bid: unit["document_classification_context"]
        for unit in source.units if unit.get("document_classification_context")
        for bid in unit["source_question_ids"]
    }
    following = {}
    if semantic:
        from .auto_import import unchanged_batch_questions
        from .semantic_duplicates import snapshot

        candidates = [d for d in review.drafts if candidate_ids is None or d["id"] in candidate_ids]
        related = snapshot(db, candidates, same_batch_ids=unchanged_batch_questions(db, source))
    else:
        related = {}
    for draft in review.drafts:
        if candidate_ids is not None and draft["id"] not in candidate_ids:
            continue
        part = numbered.get(draft["id"])
        checked = part is not None and part["stem"] == draft["question_block_ids"] and (
            part["answer"] == draft["answer_block_ids"]
        )
        item, after = audit_input(
            draft, blocks, positions, starts, allowed=allowed, numbered_blocks=numbered_blocks if checked else None
        )
        if item is None:
            continue
        if draft["id"] in related:
            item["related_questions"] = related[draft["id"]]
        item["category_name"] = category_labels.get(draft.get("category_id")) or draft.get("new_category") or ""
        if topic := faq_context.get(draft["id"]):
            item["document_classification_context"] = topic
        if draft["id"] in word_sections and (pair := docx_table_pair(draft, blocks, positions, word_sections[draft["id"]])):
            claims = set(item["stem"] + item["answer"])
            if claims <= {bid for bid, _ in item["blocks"]}:
                item["docx_table_pair"] = pair
                item["authored_pair"] = True
        following[draft["id"]] = after
        if authored and "authored_pair" not in item:
            item["authored_pair"] = bool(draft.get("declared_answer_boundary"))
        if replay and source.payload["replay_prompts"].get("qa_extraction") and cross_page_premise(item):
            item["cross_page_premise"] = True
        rows.append(item)
    authored = authored or any(item.get("docx_table_pair") for item in rows)
    for i in range(0, len(rows), 4):
        group = rows[i : i + 4]
        unit = dict(
            candidates=group,
            categories=source.units[0]["categories"],
            output_schema=audit_schema(authored, semantic).model_json_schema(),
        )
        unit["_contract"] = (
            "category_name 是这题选中的实际分类名。结合题面独立核对，不以已有分类 ID 或拆题理由代替核对。"
            "Python、Rust 等具体语言不是通用编程分类。明确指定另一门语言且分类不符时选 review。"
        )
        if any(item.get("cross_page_premise") for item in group):
            unit["_contract"] += (
                "cross_page_premise 表示答案以题干同页的假设或输入条件开头，后面还有跨页解答。"
                "请区分题干中的题设与解题过程提出的假设。若题设在答案中或归属不明，返回 review。"
            )
        if any(item.get("docx_table_pair") for item in group):
            unit["_contract"] += "\n" + TABLE_POLICY
        units.append(unit)
    if replay:
        skipped = set(candidate_ids) - following.keys()
        if skipped:
            from .formatting import queue_needed

            review.drafts = [
                {
                    **d,
                    "certainty": "review",
                    "audit": dict(id=d["id"], decision="review", reason="候选原文超出单次复核范围，请人工核对"),
                }
                if d["id"] in skipped else d
                for d in review.drafts
            ]
            queue_needed(db, source, review, candidate_ids=skipped)
    if not units:
        return
    groups = [[u] for u in units]
    if not stream:
        job = enqueue_audit(db, source, units, revision=review.version)
        if replay or source.payload["request"].get("parallel"):
            split(db, job, groups)
        if not replay and not job.payload.get("joining"):
            return
    states = {
        d["id"]: dict(
            title=d["title"],
            question_block_ids=d["question_block_ids"],
            declared_answer_boundary=d.get("declared_answer_boundary", False),
            fingerprint=draft_fingerprint(d),
            following=following.get(d["id"]),
            position=positions[d["question_block_ids"][0]],
        )
        for d in review.drafts
        if not authored or d["id"] in following
    }
    payload = {
        **job.payload,
        "publish_by_part": True,
        "candidate_states": {**job.payload.get("candidate_states", {}), **states},
    }
    if stream:
        combined = [*job.units, *units]
        validate_job_input(combined, payload)
        job.units = combined
        job.progress_total = len(combined)
    job.payload = payload
    if stream:
        append_groups(db, job, groups)


def publish_group(db, job, part):
    publish_verdicts(db, job, part.id, zip(part.units, part.results, strict=True))


def publish_verdicts(db, job, work_id, entries):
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
        event(db, jid, "audit.superseded", job=work_id)
        return
    rows = {d["id"]: dict(d) for d in review.drafts}
    starts = known_starts(db, review)
    authored = job.prompt_snapshot.get("audit_protocol") == 2
    if authored:
        starts.update(authored_starts(source))
    matched = set()
    skipped = 0
    for unit, result in entries:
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
            if job.prompt_snapshot.get("semantic_duplicates"):
                from .semantic_duplicates import record

                record(draft, inputs[ident], verdict)
            verdict = source_verdict(verdict, inputs[ident])
            if inputs[ident].get("cross_page_premise") and verdict["decision"] == "accept":
                verdict = {
                    "id": ident,
                    "decision": "review",
                    "reason": "题干同页的假设或输入条件出现在跨页答案开头，请核对题答归属",
                }
            draft["audit"] = verdict
            if verdict["decision"] != "accept":
                draft["certainty"] = "review"
            elif authored and verdict.get("omit_tags"):
                omitted = set(verdict["omit_tags"])
                draft["tags"] = [tag for tag in draft["tags"] if tag not in omitted]
            matched.add(ident)
    if skipped:
        event(db, jid, "audit.superseded", job=work_id, candidates=skipped)
    if matched:
        review.drafts = list(rows.values())
        db.flush()
        if p.get("replay_review"):
            from .formatting import queue_needed

            queue_needed(db, source, review, candidate_ids=matched)
        else:
            apply_safe(db, source, review, candidate_ids=matched, receipt_suffix=f"audit-{work_id}")


def apply(db, job, index, result):
    authored = job.prompt_snapshot.get("audit_protocol") == 2
    semantic = bool(job.prompt_snapshot.get("semantic_duplicates"))
    checked = audit_schema(authored, semantic).model_validate(result)
    expected = {r["id"]: r for r in job.units[index]["candidates"]}
    if len(checked.verdicts) != len(expected) or {r.id for r in checked.verdicts} != expected.keys():
        raise ValueError("incomplete_audit")
    if authored and any(
        v.omit_tags and (v.decision != "accept" or not set(v.omit_tags) <= set(expected[v.id]["tags"]))
        for v in checked.verdicts
    ):
        raise ValueError("invalid_audit_tags")
    if semantic:
        for verdict in checked.verdicts:
            compared = [c.question_id for c in verdict.duplicate_comparisons]
            allowed = {q["id"] for q in expected[verdict.id].get("related_questions", [])}
            if len(compared) != len(set(compared)) or not set(compared) <= allowed:
                raise ValueError("invalid_duplicate_comparison")
    if job.payload.get("audit_replay_of"):
        from .audit_replay import stale_candidates
        from .import_monitor import event

        stale = stale_candidates(db, job)
        if stale:
            result["stale_candidates"] = stale
            event(db, job.payload["import_id"], "audit.superseded", job=job.id, candidates=len(stale))
        return
    if job.payload.keys() & {"manual_candidate", "document_source_id"}:
        if not manual_audit_current(db, job):
            from .import_monitor import event

            result["validation"] = "superseded"
            event(db, job.payload.get("import_id") or job.payload.get("document_id"), "audit.superseded",
                  job=job.id, candidates=1)
        return
    if job.kind == "import_audit_part":
        return
    if job.payload.get("replay_review"):
        publish_verdicts(db, job, job.id, [(job.units[index], result)])
        return
    if index + 1 != len(job.units):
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
    verdicts = {}
    assessments = {}
    for unit, part in zip(job.units, [*job.results, result], strict=True):
        inputs = {candidate["id"]: candidate for candidate in unit["candidates"]}
        for verdict in part["verdicts"]:
            verdicts[verdict["id"]] = source_verdict(verdict, inputs[verdict["id"]])
            assessments[verdict["id"]] = (inputs[verdict["id"]], verdict)
    review.drafts = [
        {
            **d,
            "audit": verdicts.get(d["id"]),
            "certainty": d.get("certainty")
            if verdicts.get(d["id"], {}).get("decision") == "accept"
            else "review",
            **(
                {"tags": [tag for tag in d["tags"] if tag not in omitted]}
                if (omitted := verdicts.get(d["id"], {}).get("omit_tags"))
                else {}
            ),
        }
        for d in review.drafts
    ]
    if semantic:
        from .semantic_duplicates import record

        for draft in review.drafts:
            if draft["id"] in assessments:
                record(draft, *assessments[draft["id"]])
        review.drafts = list(review.drafts)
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
    context = category_context(job.units, {b["id"]: b for b in blocks})
    category_labels = dict(job.units[0]["categories"])
    progressive = job.payload.get("publish_by_part")
    sections = None
    candidates = []
    remaining = 12000
    for d in review.drafts:
        if d.get("flags") or d.get("gap_suggestions"):
            continue
        if progressive and not {CATEGORY_SCOPE, "category_unclear"}.intersection(
            d.get("auto_hold", {}).get("reasons", [])
        ):
            continue
        ids = d["question_block_ids"] + d["answer_block_ids"]
        prior = (d.get("rationale") or "").strip()
        language = category_scope(d, category_labels, context)
        if not language and prior:
            if d.get("certainty") == "high" and bool(d.get("category_id")) != bool(d.get("new_category")):
                continue
        elif not language and not (progressive and d.get("declared_answer_boundary")):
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
        if progressive or language:
            source = [blocks[indexes[b]] for b in sorted(ids, key=indexes.get)]
        else:
            lo = min(indexes[b] for b in ids)
            hi = max(indexes[b] for b in ids)
            source = blocks[max(0, lo - 1) : hi + 2]
        source_blocks = [[b["id"], b["raw_text"]] for b in source]
        neighbors = context.get(d["id"], ("", []))[1] if language else []
        size = sum(len(text) for _, text in source_blocks + neighbors)
        if size > remaining:
            continue
        candidates.append(
            dict(
                id=d["id"],
                stem=d["question_block_ids"],
                answer=d["answer_block_ids"],
                blocks=source_blocks,
                prior=prior,
                **({"nearby_questions": neighbors} if neighbors else {}),
                **(
                    {
                        "language_evidence": language,
                        "category_name": category_labels.get(d.get("category_id"))
                        or d.get("new_category", ""),
                    }
                    if language
                    else {}
                ),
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
            _contract=(
                "category_name 是上一轮的实际分类。language_evidence 是主分类与来源提示的冲突。"
                "没有 nearby_questions 时，它来自本题标题。若有 nearby_questions，则是作者的本章标题或同级题名。"
                "结合本题原文判断，禁止仅凭邻题归类。确定考查的是某门语言时，使用该语言而非宽泛的编程或计算机科学分类。"
                "仍疑似原分类错误但无充分证据时，标 review。"
                "优先复用同语言分类或建议该语言的长期类别，无法确认时标 review。其他字段和归属保持原样。"
            ),
        ),
    ]
    job.progress_total = len(job.units)
    job.payload = {**job.payload, "repair_revision": review.version}
    if progressive:
        selected = {c["id"] for c in candidates}
        job.payload = {
            **job.payload,
            "repair_fingerprints": {
                d["id"]: draft_fingerprint(d) for d in review.drafts if d["id"] in selected
            },
        }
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
    labels = dict(unit["categories"])
    conflicting = [
        row["id"]
        for row in unit["candidates"]
        if row.get("language_evidence")
        and (proposed := language_key(labels.get(by_id[row["id"]].category_id) or by_id[row["id"]].new_category))
        != language_key(row["language_evidence"])
        and (not row.get("nearby_questions") or category_has_language_conflict(proposed, row["language_evidence"]))
    ]
    jid = job.payload["import_id"]
    review = db.get(ImportReview, jid)
    original = db.get(ImportJob, jid)
    fingerprints = job.payload.get("repair_fingerprints")
    if (
        not review
        or (fingerprints is None and review.version != job.payload["repair_revision"])
        or original.status != "ready"
        or original.options.get("document_version") != job.payload["document_version"]
    ):
        result["validation"] = "superseded"
        return
    if fingerprints is not None:
        by_id = {
            d["id"]: by_id[d["id"]]
            for d in review.drafts
            if d["id"] in by_id and draft_fingerprint(d) == fingerprints.get(d["id"])
        }
        if not by_id:
            result["validation"] = "superseded"
            return
    if conflicting:
        result["unresolved_categories"] = conflicting
        by_id = {ident: c for ident, c in by_id.items() if ident not in conflicting}
    review.drafts = [{**d, **by_id[d["id"]].model_dump()} if d["id"] in by_id else d for d in review.drafts]
    db.flush()
    if job.payload.get("publish_by_part"):
        if not by_id:
            return
        finalize_automatic(
            db,
            job,
            review,
            read_ir(db, jid, review.document_version),
            candidate_ids=by_id.keys(),
            receipt_suffix="categories",
        )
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
