"""Apply a first-pass extraction inside the worker's guarded completion transaction."""

import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import select

from .common import taxonomy_key as key
from .imports import _normalized
from .models import Category, CategoryAlias, Content, Tag

EXTERNAL_MATERIAL = re.compile(
    r"\b(?:figure|fig\.|table|image|diagram|chart)\s+[a-z]?\d"
    r"|\b(?:above|below|earlier|following|previous|next) (?:figure|table|image|diagram|chart|page)\b"
    r"|\b(?:figure|table|image|diagram|chart) (?:above|below)\b"
    r"|[图表]\s*\d|[上下][图表]|前页|后页",
    re.I,
)
OTHER_QUESTION = re.compile(
    r"\b(?:see|refer to) (?:the )?(?:next|previous|following) (?:question|answer)\b|参见[上下]一题", re.I
)
CATEGORY_SCOPE = "category_scope"
LANGUAGE_NAME = r"C\+\+|C#|CPP|Python|Rust|Java(?:Script)?|TypeScript|Kotlin|Swift|Go(?:lang)?|Ruby|PHP|Scala|Lua|Dart|Elixir|Haskell|Zig"
LANGUAGE_MENTION = re.compile(rf"(?<![\w.+#])(?:{LANGUAGE_NAME})(?![A-Za-z0-9_+#]|\.[A-Za-z0-9_])", re.I | re.ASCII)
LANGUAGE_DECLARATION = re.compile(
    rf"^(?:#{{1,6}}\s+)?(?:\d+[.、)]\s*)?(?:in\s+)?({LANGUAGE_NAME})\s*(?:中|里|的|语言|编程|[:：,，]|['’]s\b)",
    re.I,
)

ENGLISH_TOPIC = re.compile(
    rf"^(?:why |how )?(?:is|are|does|can|has|should) ({LANGUAGE_NAME})(?:['’]s)?(?=\s|[?？])", re.I
)
PROGRAMMING_TOPIC = re.compile(
    r"\b(?:program\w*|language|object-oriented|overload\w*|operators?|methods?|types?|interfaces?|"
    r"compil\w*|functions?|generics?|pointers?|structs?|threads?|channels?|primitives?|closures?|"
    r"hashmaps?|runtime|tail[- ]call)\b", re.I
)
LANGUAGE_CHAPTER = re.compile(rf"(?:the\s+)?({LANGUAGE_NAME})\s+(?:project|language|programming|FAQ)", re.I)
BROAD_CATEGORY = re.compile(r"computer science|programming(?: languages)?|计算机科学|计算机基础|编程(?:语言|基础)?", re.I)


def language_key(name):
    normalized = key(name)
    return "go" if normalized == "golang" else normalized


def language_mentions(title):
    return {language_key(m[0]) for m in LANGUAGE_MENTION.finditer(title)}


def category_has_language_conflict(assigned, stated):
    return bool(
        stated
        and language_key(stated) != assigned
        and (re.fullmatch(LANGUAGE_NAME, assigned, re.I) or BROAD_CATEGORY.fullmatch(assigned))
    )


def title_language(title):
    from .question_extraction import ATX_HEADING

    if heading := ATX_HEADING.fullmatch(title):
        title = heading[2]
    if match := LANGUAGE_DECLARATION.match(title):
        stated = match[1]
    else:
        match = ENGLISH_TOPIC.match(title)
        if not match or not PROGRAMMING_TOPIC.search(title):
            return ""
        stated = match[1]
        if stated == "go":
            return ""
    return stated if language_mentions(title) == {language_key(stated)} else ""


def category_context(units, blocks):
    """Collect source headings within the authorized document and their actual chapter."""
    from .question_extraction import ATX_HEADING

    authored = {bid for unit in units for bid in unit.get("source_question_ids", [])}
    if not authored:
        return {}
    scoped = {bid for unit in units for bid in unit.get("primary_block_ids", [])}
    groups = defaultdict(list)
    parents = []
    for bid, block in blocks.items():
        if block["kind"] != "heading" or not (head := ATX_HEADING.fullmatch(block["raw_text"])):
            continue
        level = len(head[1])
        while parents and parents[-1][0] >= level:
            parents.pop()
        if bid in authored and bid in scoped and parents and parents[-1][1] in scoped:
            groups[parents[-1][1], level].append((bid, head[2]))
        parents.append((level, bid))
    hints = {}
    for (chapter, _), questions in groups.items():
        topic = ATX_HEADING.fullmatch(blocks[chapter]["raw_text"])[2]
        named = [[bid, text, name] for bid, text in questions if (name := title_language(text))]
        if match := LANGUAGE_CHAPTER.fullmatch(topic):
            language = match[1]
            nearby = [[chapter, topic]]
        elif len(named) >= 2:
            language = named[0][2]
            nearby = [[peer, title[:500]] for peer, title, _ in named[:2]]
        else:
            continue
        mentions = language_mentions(topic).union(*(language_mentions(text) for _, text in questions))
        if mentions != {language_key(language)}:
            continue
        for bid, text in questions:
            if not language_mentions(text):
                hints[bid] = (language, nearby)
    return hints


def category_scope(draft, categories, context=None):
    title = draft.get("title", "")
    assigned = language_key(categories.get(draft.get("category_id")) or draft.get("new_category", ""))
    stated = title_language(title)
    if not stated and context and not language_mentions(title):
        hinted, _ = context.get(draft["id"], ("", []))
        if hinted and not (language_mentions(draft.get("answer", "")) - {language_key(hinted)}):
            stated = hinted
    if category_has_language_conflict(assigned, stated):
        return stated
    return ""


def code_stimulus(draft, blocks):
    """Compare code, alongside title similarity, for complete authored questions."""
    from .markdown_checks import FENCE

    if not draft.get("declared_answer_boundary"):
        return set()
    snippets = [
        blocks[bid]["raw_text"].strip()
        for bid in draft["question_block_ids"][1:]
        if blocks[bid]["kind"] == "code"
    ]
    if not any(FENCE.fullmatch(line) for line in snippets):
        return set()
    code = re.sub(
        r"\s+",
        "",
        "\n".join(
            line
            for line in snippets
            if not FENCE.fullmatch(line) and not line.startswith(("//", "/*", "*/", "* ", "# "))
        ),
    )
    return {code[i : i + 4] for i in range(len(code) - 3)}

def clean(name):
    return "C++" if key(name) == "c++" else " ".join(name.split())


def taxonomy(db):
    names = defaultdict(list)
    valid = set()
    for cid, name in db.execute(select(Category.id, Category.name)):
        names[key(name)].append(cid)
        valid.add(cid)
    for alias, cid in db.execute(select(CategoryAlias.key, CategoryAlias.category_id)):
        if cid not in names[alias]:
            names[alias].append(cid)
    tags = defaultdict(set)
    for tag in db.scalars(select(Tag)):
        for alias in [tag.name, *tag.aliases]:
            tags[key(alias)].add(tag.name)
    return names, valid, tags


def resolve_taxonomy(db, d, names, tags):
    cid = d.get("category_id")
    proposed = clean(d.get("new_category", ""))
    choices = names[key(proposed)]
    if not cid:
        if not choices:
            category = Category(name=proposed)
            db.add(category)
            db.flush()
            choices.append(category.id)
        cid = choices[0]
    d["category_id"] = cid
    resolved = []
    for tag in d["tags"]:
        options = tags[key(tag)]
        if not options:
            options.add(clean(tag))
        resolved.append(next(iter(options)))
    d["tags"] = list(dict.fromkeys(resolved))


def uncertain_pages(rows, blocks, notes, unassigned):
    from .ingestion import draft_blocks
    from .question_extraction import bibliography

    pending = set(unassigned)
    # Keep each uniquely linked bibliography note in review with its owner.
    # Unidentified gaps still hold every candidate sharing the page.
    refs = bibliography(blocks, notes)
    owners = {bid: d for d in rows for bid in draft_blocks(d)}
    scoped = set()
    for note in notes:
        ids = set(note["nearby_note_blocks"])
        owner = owners.get(note["reference"])
        if (
            owner
            and ids
            and len(ids) <= 4
            and not any("?" in blocks[i]["raw_text"] or "？" in blocks[i]["raw_text"] for i in ids)
            and ids <= refs
            and ids <= pending
            and all(blocks[i].get("extraction_method") == "native-pdf" for i in ids)
        ):
            scoped.update(ids)
            owner["flags"] = list(dict.fromkeys([*owner.get("flags", []), "reference_review"]))
    return {blocks[b]["page"] for b in pending - scoped}


def unchanged_batch_questions(db, job):
    versions = job.payload.get("automatic_result", {}).get("versions", {})
    if not versions:
        return set()
    return {
        ident
        for ident, version in db.execute(
            select(Content.id, Content.version).where(Content.id.in_(list(map(int, versions))))
        )
        if version == versions[str(ident)]
    }


def apply_safe(db, job, review, *, only=None, candidate_ids=None, receipt_suffix=""):
    from .ai_business import Generate, queue_answers
    from .ai_models import AIJob
    from .document_ir import read_ir
    from .ingestion import Confirm, Decision, confirm, draft_blocks, mark_duplicates
    from .markdown_checks import question_title
    from .parallel_import import has_separate_answers
    from .pdf_scan_layout import wrap_gap_marks
    from .question_extraction import ATX_HEADING, text_question_sections

    jid = review.import_id
    request = job.payload["request"]
    if only is None:
        from .formatting import queue_needed

        queue_needed(db, job, review, candidate_ids=candidate_ids)
    audit_job = db.get(AIJob, job.payload["audit_job"]) if job.payload.get("audit_job") else None
    audit_states = audit_job.payload.get("candidate_states", {}) if audit_job else {}
    progressive = bool(job.payload.get("publish_by_part") or audit_states)
    batch_ids = unchanged_batch_questions(db, job) if progressive else set()
    candidates = [dict(d) for d in review.drafts]
    selected = [
        d
        for d in candidates
        if (only is None or d["id"] == only) and (candidate_ids is None or d["id"] in candidate_ids)
    ]
    mark_duplicates(db, selected if progressive else candidates, same_batch_ids=batch_ids)
    names, valid, tags = taxonomy(db)
    category_labels = {cid: db.get(Category, cid).name for cid in {d.get("category_id") for d in selected} & valid}

    ir = read_ir(db, jid, review.document_version)
    blocks = {b["id"]: b for b in ir["blocks"]}
    context = category_context(job.units, blocks)
    comparison = {**audit_states, **{d["id"]: d for d in candidates}}
    if job.payload.get("publish_by_part"):
        # Include authored titles and stimuli even when their group is waiting for a model.
        for unit in job.units:
            for frame in unit.get("source_answer_frames", []):
                ident = frame["stem"][0]
                comparison.setdefault(
                    ident,
                    dict(
                        title=(frame.get("display_title") or question_title(frame.get("title") or [ident], blocks))[:500],
                        question_block_ids=frame["stem"],
                        declared_answer_boundary=True,
                    ),
                )
    titles = [(_normalized(d["title"]), d) for d in comparison.values()]
    counts = Counter(title for title, _ in titles)
    # Arbitrary anchors can carry useful evidence; only discount repeated heading words.
    comparable = {}
    echoed_anchors = set()
    for title, draft in titles:
        heading = ATX_HEADING.fullmatch(draft["title"])
        anchor = re.search(r"\{#([\w.-]+)\}\s*$", draft["title"])
        comparable[title] = _normalized(f"{heading[1]} {heading[2]}" if heading else draft["title"])
        if heading and anchor:
            words = set(re.findall(r"[^\W_]+", heading[2].casefold()))
            anchor_words = re.findall(r"[^\W_]+", anchor[1].casefold())
            if len(anchor_words) >= 2 and set(anchor_words) <= words:
                echoed_anchors.add(title)

    def similar(a, b):
        return (
            abs(len(b) - len(a)) <= max(len(a), 1) * 0.25
            and (matcher := SequenceMatcher(None, a, b)).quick_ratio() >= 0.9
            and matcher.ratio() >= 0.9
        )
    stimuli = {
        title: code for title, d in titles if counts[title] == 1 and (code := code_stimulus(d, blocks))
    }
    notes = ir.get("footnotes", [])
    scan_pages = {p["page"] for p in ir["pages"] if p.get("scan_overlay")}
    scan_marks = (
        wrap_gap_marks(candidates, blocks, scan_pages, review.unassigned) if scan_pages and not notes else {}
    )
    localized = {bid for ids in scan_marks.values() for bid in ids}
    uncertain = uncertain_pages(
        candidates, blocks, notes, [bid for bid in review.unassigned if bid not in localized]
    )
    asciidoc = any(b.get("adoc_title") for b in blocks.values())
    bounded = {}
    if (uncertain or asciidoc) and not ir.get("footnotes") and not has_separate_answers(blocks.values()):
        bounded, _ = text_question_sections(ir["blocks"])
    frames = {frame["stem"][0]: frame for frame in ir.get("worked_examples", [])}
    decisions = []
    missing = []
    reasons = {}
    for d in selected:
        title = _normalized(d["title"])
        cid = d.get("category_id")
        proposed = clean(d.get("new_category", ""))
        choices = names[key(proposed)]
        why = d.get("rationale", "").strip()
        ids = draft_blocks(d)
        affected = sorted({blocks[b]["page"] for b in ids} & uncertain)
        closed_section = (
            bool(d["answer_block_ids"])
            and not blocks.get(d["id"], {}).get("adoc_unverified")
            and d["question_block_ids"] == [d["id"]]
            and bounded.get(d["id"]) == set(ids)
            and ids == sorted(ids, key=lambda bid: blocks[bid]["order"])
        )
        if (
            affected
            and (closed_section or d.get("declared_answer_boundary"))
            and not any(
                EXTERNAL_MATERIAL.search(blocks[b]["raw_text"])
                or OTHER_QUESTION.search(blocks[b]["raw_text"])
                for b in ids
            )
        ):
            affected = []
            # The complete section proves that these suggested blocks belong outside this question.
            d.pop("gap_suggestions", None)
        holds = list(d.get("flags", []))
        if request.get("semantic_duplicates") and d.get("duplicate_assessment"):
            from .semantic_duplicates import distinct

            if distinct(db, d) and "duplicate_candidate" in holds:
                holds.remove("duplicate_candidate")
            elif "duplicate_candidate" not in holds:
                holds.append("duplicate_candidate")
        frame = frames.get(d["id"])
        if frame:
            if d["question_block_ids"] != frame["stem"] or d["answer_block_ids"] != frame["answer"]:
                holds.append("example_boundary")
            elif any(EXTERNAL_MATERIAL.search(blocks[bid]["raw_text"]) for bid in draft_blocks(d)):
                holds.append("example_external_source")
            else:
                # Verified complete panels are independent of unassigned blocks outside the frame.
                affected = []

        if not title:
            holds.append("empty_title")
        if counts[title] > 1:
            holds.append("same_batch_duplicate")
        if d.get("gap_suggestions") or (asciidoc and not closed_section):
            holds.append("source_gap")
        if d.get("certainty") != "high":
            holds.append("low_confidence")
        if request.get("audit_model") and (d.get("audit") or {}).get("decision") != "accept":
            holds.append("audit_review")
        if not why or bool(cid) == bool(proposed) or (cid and cid not in valid):
            holds.append("category_unclear")
        if category_scope(d, category_labels, context):
            holds.append(CATEGORY_SCOPE)
        if len(choices) > 1:
            holds.append("category_conflict")
        if len(decisions) >= 1000:
            holds.append("commit_capacity")
        if affected:
            holds.append("page_unassigned")
        marks = scan_marks.get(d["id"], [])
        if marks:
            holds.append("scan_wrap_review")
        if any(len(tags[key(t)]) > 1 or not clean(t) for t in d["tags"]):
            holds.append("tag_conflict")
        if any(
            other != title
            and (
                similar(comparable[title], comparable[other])
                or (not {title, other} <= echoed_anchors and similar(title, other))
            )
            and (
                title not in stimuli
                or other not in stimuli
                # Containment keeps refactors and extra comments eligible for review.
                or len(stimuli[title] & stimuli[other]) >= 0.8 * min(len(stimuli[title]), len(stimuli[other]))
            )
            for other in counts
        ):
            holds.append("same_batch_similar")
        if holds:
            d["auto_hold"] = dict(reasons=list(dict.fromkeys(holds)), pages=affected)
            if marks:
                d["auto_hold"]["block_ids"] = marks
            continue
        d.pop("auto_hold", None)
        resolve_taxonomy(db, d, names, tags)
        cid = d["category_id"]
        decisions.append(Decision(draft_id=d["id"], action="create_question", expected_duplicate_id=None))
        reasons[d["id"]] = dict(category_id=cid, tags=d["tags"], reason=why)
        missing.append(not d["answer_block_ids"])
    review.drafts = candidates
    if not decisions:
        return
    db.flush()
    receipt = confirm(
        db,
        jid,
        Confirm(
            idempotency_key=f"auto-{job.id}" + ("-" + receipt_suffix if receipt_suffix else ""),
            expected_draft_revision=review.version,
            items=decisions,
        ),
        commit=False,
        automatic=True,
        source_order=progressive,
    )
    for decision, qid in zip(decisions, receipt["created_question_ids"], strict=True):
        reasons[decision.draft_id]["question_id"] = qid
    failed = []
    jobs = []
    if request.get("generate_missing"):
        for qid, needed in zip(receipt["created_question_ids"], missing, strict=True):
            if not needed:
                continue
            try:
                with db.begin_nested():
                    from .ai import profile_for
                    from .ai_config import digest

                    if (
                        digest(profile_for(db, "answer", request["answer_model"]))
                        != request["answer_profile"]
                    ):
                        raise ValueError("answer_profile_changed")
                    queued = queue_answers(
                        db,
                        Generate(question_ids=[qid], model_id=request["answer_model"]),
                        from_import=jid,
                        repair_generated=request.get("format_ai", False),
                        missing_only=True,
                    )
                jobs.extend(queued)
            except (HTTPException, ValueError):
                failed.append(qid)
    previous = job.payload.get("automatic_result", {})
    job.payload = {
        **job.payload,
        "automatic_result": {
            "decisions": {**previous.get("decisions", {}), **reasons},
            "created": [*previous.get("created", []), *receipt["created_question_ids"]],
            "versions": {
                **previous.get("versions", {}),
                **{
                    str(i): v
                    for i, v in db.execute(
                        select(Content.id, Content.version).where(
                            Content.id.in_(receipt["created_question_ids"])
                        )
                    )
                },
            },
            "answer_jobs": [*previous.get("answer_jobs", []), *jobs],
            "answer_queue_failed": [*previous.get("answer_queue_failed", []), *failed],
        },
    }


def withdraw(db, jid, *, commit=True, preview=False):
    """Only retire untouched automatic creations. Never erase sources, classifications or history."""
    from sqlalchemy import update

    from .ai_models import AIJob
    from .answer_models import AnswerEntry, QuestionReflection
    from .common import audit
    from .content import index_content
    from .models import (
        Content,
        ImportJob,
        PersonalState,
        Plan,
        PracticeSession,
        ReviewCard,
        ReviewLog,
        Task,
        utcnow,
    )
    from .research_models import ContentReference, ResearchSource
    from .v2_models import ImportReceipt, ProjectLink, QuestionDocumentSource

    db.execute(update(ImportJob).where(ImportJob.id == jid).values(updated_at=ImportJob.updated_at))
    job = db.get(ImportJob, jid)
    if not job:
        raise HTTPException(404, "资料不存在")
    receipts = db.scalars(
        select(ImportReceipt).where(ImportReceipt.import_id == jid, ImportReceipt.key.like("auto-%"))
    )
    versions = {}
    created = set()
    imported = set()
    for receipt in receipts:
        # Manual callers can supply receipt keys. Only trust a matching server-side extraction.
        suffix = receipt.key.removeprefix("auto-").split("-", 1)[0]
        if not suffix.isdecimal() or len(suffix) > 18:
            continue
        run = db.get(AIJob, int(suffix))
        if not run or run.kind != "extract" or run.payload.get("import_id") != jid:
            continue
        created.update(
            set(receipt.result["created_question_ids"])
            & set(run.payload.get("automatic_result", {}).get("created", []))
        )
        versions.update(run.payload.get("automatic_result", {}).get("versions", {}))
        imported.update(receipt.result["created_answer_ids"])
    protected = set()
    for extra in db.scalars(select(Content.extra).where(Content.deleted_at.is_(None))):
        for field in ("related_ids", "related_question_ids", "related_content_ids"):
            if isinstance(extra.get(field), list):
                protected.update(x for x in extra[field] if isinstance(x, int))
    for ids in db.scalars(select(PracticeSession.question_ids)):
        protected.update(ids)
    for extra in db.scalars(select(Plan.extra)):
        for k in ("related_question_ids", "related_note_ids", "related_content_ids"):
            if isinstance(extra.get(k), list):
                protected.update(x for x in extra[k] if isinstance(x, int))
    for column in (
        ReviewLog.content_id,
        ReviewCard.content_id,
        Task.content_id,
        ProjectLink.question_id,
        QuestionReflection.question_id,
        ContentReference.source_id,
        ContentReference.target_id,
        ResearchSource.content_id,
    ):
        protected.update(db.scalars(select(column).where(column.in_(created))))
    protected.update(
        db.scalars(
            select(QuestionDocumentSource.question_id).where(
                QuestionDocumentSource.import_id != jid, QuestionDocumentSource.question_id.in_(created)
            )
        )
    )
    protected.update(
        db.scalars(
            select(AIJob.payload["question_id"].as_integer()).where(
                AIJob.payload["question_id"].as_integer().in_(created)
            )
        )
    )
    for entry in db.scalars(select(AnswerEntry).where(AnswerEntry.question_id.in_(created))):
        if (
            entry.id not in imported
            or entry.current_revision != 1
            or entry.locked
            or entry.preferred
            or entry.stars
            or entry.visibility != "private"
            or entry.status != "approved"
        ):
            protected.add(entry.question_id)
    removed = []
    kept = []
    for cid in sorted(created):
        c = db.get(Content, cid)
        state = db.get(PersonalState, cid)
        if not c or c.deleted_at:
            continue
        if (
            cid in protected
            or c.version != versions.get(str(cid))
            or c.visibility != "private"
            or (state and (state.favorite or state.notes or state.wrong or state.mastery))
        ):
            kept.append(cid)
            continue
        if not preview:
            c.deleted_at = utcnow()
            index_content(db, c)
        removed.append(cid)
    if preview:
        return dict(removed=removed, protected=kept)
    audit(db, "import.withdraw", "import", jid, {"removed": removed, "protected": kept})
    if commit:
        db.commit()
    return dict(removed=removed, protected=kept)
