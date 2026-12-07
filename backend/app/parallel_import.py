"""Fan out independent ranges and keep their combined trace in source order."""

import re

from sqlalchemy import select

from .ai_models import AIJob
from .import_monitor import event

HEAD = re.compile(
    r"^\s*(?:#{1,5}\s+|(?:Q(?:uestion)?\s*|题目\s*|第\s*)?\d{1,5}\s*[.)、：:题]\s*).{2,}[?？]\s*$", re.I
)
LINKED = re.compile(
    r"参考答案汇总|答案汇总|答案索引|统一答案|答案见|附录|接上题|根据上题|基于上题|(?:answer key|answers to|previous question)\b",
    re.I,
)
ORDINAL = re.compile(r"^\s*(?:(?:Q(?:uestion)?|题目|第)\s*)?(\d{1,5})\s*[.)、：:题]", re.I)


QUESTION_ASIDE = re.compile(
    r"(?<=[.!?])\s+\((?:see|refer to|compare) (?:the )?previous question[.!]?\)", re.I
)


def has_separate_answers(blocks):
    return any(LINKED.search(QUESTION_ASIDE.sub("", b["raw_text"])) for b in blocks)


def authored_group(units):
    return bool(units) and all(unit.get("source_answer_frames") for unit in units)


def ranges(units, ir):
    if ir.get("footnotes"):
        return [units]
    if not authored_group(units) and any(LINKED.search(b["raw_text"]) for b in ir["blocks"]):
        open_units = [i for i, unit in enumerate(units) if not unit.get("source_answer_frames")]
        if open_units:
            # Keep the unresolved middle contiguous so an answer can still attach across its units.
            first, end = open_units[0], open_units[-1] + 1
            return [[unit] for unit in units[:first]] + [units[first:end]] + [[unit] for unit in units[end:]]
    blocks = {b["id"]: b for b in ir["blocks"]}
    groups = []
    fence = None
    for unit in units:
        first = blocks[unit["primary_block_ids"][0]]
        if not groups or (
            not fence
            and (
                unit.get("source_answer_frames")
                or groups[-1][-1].get("source_answer_frames")
                or unit.get("exam_section_start")
                or (first["kind"] != "code" and HEAD.match(first["raw_text"]))
            )
        ):
            groups.append([])
        groups[-1].append(unit)
        for line in (line for _, raw in unit["blocks"] for line in raw.splitlines()):
            match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
            if match:
                if fence is None:
                    fence = match[1]
                elif match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                    fence = None
    return groups


def smaller_unit(unit, ir):
    # shortcut: linked layouts need a different recovery path.
    declared = unit.get("source_answer_frames", [])
    if not declared and (unit.get("boundary_contract") != "starts_v1" or unit.get("worked_examples")):
        return None
    lines = unit["blocks"]
    if [bid for bid, _ in lines] != unit["primary_block_ids"]:
        return None
    sources = {b["id"]: b for b in ir["blocks"]}
    if any(bid not in sources or sources[bid]["raw_text"] != raw for bid, raw in lines):
        return None
    if declared:
        positions = {bid: i for i, (bid, _) in enumerate(lines)}
        boundaries = {
            min(f["stem"] + f["answer"] + f["layout"], key=positions.__getitem__)
            for f in declared[1:]
        }
    else:
        starts = []
        for i, (_, line) in enumerate(lines):
            if HEAD.fullmatch(line) and (match := ORDINAL.match(line)):
                starts.append((i, int(match[1])))
        if (
            len(starts) < 2
            or starts[0][0] != 0
            or any(n + 1 != m for (_, n), (_, m) in zip(starts, starts[1:]))
        ):
            return None
        segments = []
        for (i, _), (j, _) in zip(starts, [*starts[1:], (len(lines), 0)], strict=True):
            part = lines[i:j]
            segments.append(dict(blocks=part, primary_block_ids=[bid for bid, _ in part]))
        groups = ranges(segments, ir)
        boundaries = {group[0]["primary_block_ids"][0] for group in groups[1:]}
    if not boundaries:
        return None
    half = sum(len(raw) for _, raw in lines) / 2
    weights = {}
    weight = 0
    for i, (bid, raw) in enumerate(lines):
        if bid in boundaries:
            weights[i] = weight
        weight += len(raw)
    cut = min(weights, key=lambda i: abs(weights[i] - half))
    parts = []
    text = dict(unit["blocks"] + unit["context"]) if declared else {}
    for source, context in ((lines[:cut], unit["context"]), (lines[cut:], lines[max(cut - 3, 0) : cut])):
        ids = [bid for bid, _ in source]
        frames = [f for f in declared if f["stem"][0] in ids]
        if declared:
            context = [
                [bid, text[bid]]
                for bid in dict.fromkeys(b for f in frames for b in f.get("instructions", []))
                if bid not in ids
            ]
        part = dict(
            unit,
            blocks=source,
            primary_block_ids=ids,
            context=context,
            context_block_ids=[bid for bid, _ in context],
            chapter_context=sources[ids[0]]["chapter_path"],
        )
        if "layout" in unit:
            part["layout"] = [b for b in unit["layout"] if b[0] in ids]
        if "source_layout_ids" in unit:
            part["source_layout_ids"] = [bid for bid in unit["source_layout_ids"] if bid in ids]
        if "source_reference_ids" in unit:
            part["source_reference_ids"] = [bid for bid in unit["source_reference_ids"] if bid in ids]
        if "source_question_ids" in unit:
            part["source_question_ids"] = [bid for bid in unit["source_question_ids"] if bid in ids]
        if declared:
            part["source_answer_frames"] = frames
        parts.append(part)
    return parts


def split(db, parent, groups):
    if len(groups) < 2 or parent.token_budget:
        return
    request = parent.payload.get("request", {})
    publish_by_part = (
        parent.kind == "extract"
        and request.get("automatic")
        and any(authored_group(group) for group in groups)
    )
    parent.payload = {**parent.payload, "publish_by_part": bool(publish_by_part)}
    append_groups(db, parent, groups)


def append_groups(db, parent, groups):
    children = list(parent.payload.get("children", []))
    for group in groups:
        child = AIJob(
            kind=parent.kind + "_part",
            role=parent.role,
            prompt_version_id=parent.prompt_version_id,
            prompt_snapshot=parent.prompt_snapshot,
            model_snapshot=parent.model_snapshot,
            payload=dict(
                import_id=parent.payload["import_id"],
                document_version=parent.payload["document_version"],
                parent=parent.id,
            ),
            units=group,
            progress_total=len(group),
            max_calls=0,
            token_budget=0,
        )
        if not children and parent.payload.get("source_stream"):
            child.payload = {**child.payload, "review_queue_time": parent.payload["source_queued_at"]}
        db.add(child)
        db.flush()
        children.append(child.id)
    parent.payload = {**parent.payload, "children": children, "joining": True}
    event(db, parent.payload["import_id"], "parts.created", job=parent.id, groups=len(groups))


def publish_part(db, parent, child):
    from . import import_audit, ingestion

    if parent.kind == "extract":
        if not ingestion.finish_extraction(db, parent, child.results, part=child):
            parent.payload = {**parent.payload, "held_parts": [*parent.payload.get("held_parts", []), child.id]}
            return
    else:
        import_audit.publish_group(db, parent, child)
    published = parent.payload.get("published_parts", [])
    parent.payload = {**parent.payload, "published_parts": [*published, child.id]}
    event(db, parent.payload["import_id"], "parts.published", job=parent.id, child=child.id)


def collect(db, child):
    """Called under the same write lock as child completion."""
    parent = db.get(AIJob, child.payload["parent"])
    if not parent or parent.status != "queued" or not parent.payload.get("joining"):
        return
    if (
        parent.payload.get("publish_by_part")
        and child.status == "completed"
        and child.id not in parent.payload.get("published_parts", [])
        and child.id not in parent.payload.get("held_parts", [])
        and (parent.kind != "extract" or authored_group(child.units))
    ):
        publish_part(db, parent, child)
    join_ready(db, parent)


def finish_source(db, source):
    if not source.payload.get("publish_by_part") or not source.payload.get("audit_job"):
        return
    audit = db.get(AIJob, source.payload["audit_job"])
    if audit and audit.payload.get("source_stream"):
        join_ready(db, audit)


def join_ready(db, parent):
    from . import import_audit, ingestion

    if parent.status != "queued" or not parent.payload.get("joining"):
        return
    db.flush()
    ids = parent.payload["children"]
    parts = {p.id: p for p in db.scalars(select(AIJob).where(AIJob.id.in_(ids)))}
    parent.progress_done = sum(p.progress_done for p in parts.values())
    if len(parts) != len(ids) or any(p.status != "completed" for p in parts.values()):
        return
    if parent.payload.get("source_stream"):
        source = db.get(AIJob, parent.payload["source"])
        if source and source.status not in ("completed", "cancelled"):
            return
        positions = parent.payload["candidate_states"]
        ids = sorted(
            ids, key=lambda ident: positions[parts[ident].units[0]["candidates"][0]["id"]]["position"]
        )
        parent.units = [unit for ident in ids for unit in parts[ident].units]
    progressive = parent.payload.get("publish_by_part")
    jid = parent.payload["import_id"]
    results = []
    runs = []
    for ident in ids:
        part = parts[ident]
        offset = len(results)
        runs.extend({**r, "index": r["index"] + offset, "child": ident} for r in part.runs)
        results.extend(part.results)
    if len(results) != len(parent.units):
        raise ValueError("incomplete_join")
    parent.payload = {**parent.payload, "joining": False, "children": ids}
    parent.runs = runs
    if parent.kind == "extract" and progressive:
        from .document_ir import read_ir
        from .models import ImportJob
        from .v2_models import ImportReview

        settled = set(parent.payload.get("published_parts", [])) | set(parent.payload.get("held_parts", []))
        for ident in ids:
            if ident not in settled:
                publish_part(db, parent, parts[ident])
        review = db.get(ImportReview, jid)
        if review and db.get(ImportJob, jid).status == "ready":
            import_audit.retry_categories(parent, review, read_ir(db, jid, review.document_version))
    elif parent.kind == "extract":
        ingestion.finish_extraction(db, parent, results)
    elif not progressive:
        parent.results = results[:-1]
        import_audit.apply(db, parent, len(results) - 1, results[-1])
    parent.results = results
    parent.progress_done = len(results)
    parent.status = "completed" if len(parent.units) == len(results) else "queued"
    event(db, jid, "parts.joined", job=parent.id, groups=len(ids))
    if parent.kind == "extract" and parent.status == "completed":
        finish_source(db, parent)


def parent_ready(db, job):
    if job.payload.get("joining"):
        return False
    if not job.payload.get("parent"):
        return True
    parent = db.get(AIJob, job.payload["parent"])
    return bool(parent and parent.status == "queued" and parent.payload.get("joining"))
