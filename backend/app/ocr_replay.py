"""Recover an OCR page and reanalyze the affected source in a separate review."""

from fastapi import HTTPException
from sqlalchemy import select

from .ai import profile_for
from .ai_config import current, digest, read_private
from .ai_prompts import PROMPTS, active_ids
from .document_ir import fork_source, read_ir
from .import_monitor import event
from .ingestion import Analyze, draft_blocks, queue_extraction, source_claims
from .models import Attachment, ImportJob
from .pdf_objective import objective_frames
from .v2_models import ImportReview

PROMPT_GROUPS = ("qa_extraction", "import_quality", "markdown_repair")


def available(job, attachment):
    return bool(
        attachment
        and (attachment.mime_type == "application/pdf" or attachment.mime_type.startswith("image/"))
        and job.options.get("document_version")
        and job.status in ("ready", "imported", "failed")
    )


def failed_in_scope(job):
    failed = job.options.get("failed_pages", [])
    replay = job.options.get("ocr_replay")
    if replay and not replay.get("job_id"):
        return [page for page in failed if replay["first_page"] <= page <= replay["last_page"]]
    return failed


def affected_range(ir, page, failed, drafts, claims):
    pages = {block["id"]: block["page"] for block in ir["blocks"]}
    lo = hi = page
    # A missing page has no ownership evidence. Include the boundaries of the gap.
    while lo > 1 and lo in failed:
        lo -= 1
    while hi < len(ir["pages"]) and hi in failed:
        hi += 1

    pairs = [
        *drafts,
        *(ids for _, ids in claims),
        *(frame["stem"] + frame["answer"] for frame in ir.get("worked_examples", [])),
        *(f["stem"] + f["answer"] + f["instructions"] + f.get("requires", []) for f in objective_frames(ir["blocks"])),
        *([note["reference"], *note["nearby_note_blocks"]] for note in ir.get("footnotes", [])),
    ]
    intervals = [
        (min(numbers), max(numbers)) for ids in pairs if (numbers := [pages[x] for x in ids if x in pages])
    ]
    while True:
        previous = lo, hi
        for first, last in intervals:
            if first <= hi and last >= lo:
                lo, hi = min(lo, first), max(hi, last)
        if (lo, hi) == previous:
            break
    protected = sorted({key for key, ids in claims if any(lo <= pages.get(bid, 0) <= hi for bid in ids)})
    return lo, hi, protected


def offer(db, job, page):
    if not available(job, db.get(Attachment, job.attachment_id)) or not 1 <= page <= len(job.pages):
        raise HTTPException(409, "此页没有可用于重识别的原文版本")
    revision = db.get(ImportReview, job.id)
    version = job.options["document_version"]
    pending = job.options.get("ocr_replay")
    resume = pending and not pending.get("job_id") and page == pending["page"]
    if resume:
        if job.status != "ready" or version == pending["seed_version"] or failed_in_scope(job):
            raise HTTPException(409, "请先完成此副本关联页面的识别")
        if revision or job.drafts or job.options.get("correction_history"):
            raise HTTPException(409, "此副本已有校对内容，请在智能拆题与复核中继续")
        first, last, protected = pending["first_page"], pending["last_page"], pending["protected"]
        reidentify = []
    else:
        ir = read_ir(db, job.id, version)
        failed = set(job.options.get("failed_pages", []))
        drafts = []
        if revision and revision.document_version == version:
            drafts = [
                draft_blocks(row)
                + [bid for gap in row.get("gap_suggestions", []) for bid in gap["block_ids"]]
                for row in revision.drafts
            ]
        first, last, protected = affected_range(ir, page, failed, drafts, source_claims(db, job.id, version))
        reidentify = sorted({page, *(p for p in failed if first <= p <= last)})

    text = profile_for(db, "text")
    reviewer = profile_for(db, "review", current(db).roles.get("review") or text["id"])
    pinned = read_private(db, "ai_prompt_active", {})
    prompts = {group: pinned.get(group) or digest(PROMPTS[group]) for group in PROMPT_GROUPS}
    scope = dict(page=page, first_page=first, last_page=last, reidentify=reidentify, protected=protected)
    token = digest([job.id, version, revision.version if revision else 0, scope, text, reviewer, prompts])
    stages = {
        role: {"destination": model["provider"]["base_url"], "model": model["model_id"]}
        for role, model in (("text", text), ("review", reviewer))
    }
    return (
        {**scope, "protected": len(protected), "expected": token, "models": stages},
        {
            **scope,
            "model": text["id"],
            "profile": digest(text),
            "reviewer": reviewer["id"],
            "review_profile": digest(reviewer),
        },
    )


def start(db, job, page, expected):
    from .imports import retry_recognition

    pending = job.options.get("ocr_replay", {})
    if pending.get("continued_with") == expected:
        return {"import_id": job.id}
    existing = db.scalar(
        select(ImportJob.id).where(
            ImportJob.options["retry_source_id"].as_integer() == job.id,
            ImportJob.options["analysis_copy"].as_string() == expected,
        )
    )
    if existing:
        return {"import_id": existing}
    preview, plan = offer(db, job, page)
    if preview["expected"] != expected:
        raise HTTPException(409, "原文、题答归属或模型已变化，请重新查看发送范围")
    active = active_ids(db)
    plan["prompts"] = {group: active[group] for group in PROMPT_GROUPS}
    if not plan["reidentify"]:
        plan.update(
            seed_version=pending["seed_version"], reidentify=pending["reidentify"], continued_with=expected
        )
        launch(db, job, plan)
        return {"import_id": job.id}

    copy = fork_source(db, job, key=expected)
    plan["seed_version"] = copy.options["document_version"]
    copy.options = {**copy.options, "ocr_replay": plan}
    retry_recognition(db, copy, plan["reidentify"])
    event(
        db,
        copy.id,
        "ocr.replay_queued",
        original=job.id,
        pages=plan["reidentify"],
        first=plan["first_page"],
        last=plan["last_page"],
    )
    return {"import_id": copy.id}


def launch(db, job, plan):
    if (
        digest(profile_for(db, "text", plan["model"])) != plan["profile"]
        or digest(profile_for(db, "review", plan["reviewer"])) != plan["review_profile"]
    ):
        raise HTTPException(409, "模型配置有变更，请重新确认发送范围")
    if not any(
        p["text"].strip() for p in job.pages if plan["first_page"] <= p["number"] <= plan["last_page"]
    ):
        raise HTTPException(422, "此范围未识别到文字，可先校对原文或重试识别")
    receipt = queue_extraction(
        db,
        job.id,
        Analyze(
            first_page=plan["first_page"],
            last_page=plan["last_page"],
            mode="precise",
            model_id=plan["model"],
            audit_model=plan["reviewer"],
            audit_profile=plan["review_profile"],
            format_ai=True,
        ),
        replay_prompts=plan["prompts"],
    )
    job.error = ""
    job.options = {**job.options, "ocr_replay": {**plan, "job_id": receipt["job_id"]}}
    event(
        db,
        job.id,
        "ocr.replay_analyzing",
        job=receipt["job_id"],
        first=plan["first_page"],
        last=plan["last_page"],
    )


def after_recognition(db, job):
    plan = job.options.get("ocr_replay")
    if (
        not plan
        or plan.get("job_id")
        or job.status != "ready"
        or job.options["document_version"] == plan["seed_version"]
        or failed_in_scope(job)
    ):
        return
    try:
        with db.begin_nested():
            launch(db, job, plan)
    except (HTTPException, ValueError) as exc:
        job.error = exc.detail if isinstance(exc, HTTPException) else "无法启动后续拆题，请核对新版原文"
        event(db, job.id, "ocr.replay_waiting")
