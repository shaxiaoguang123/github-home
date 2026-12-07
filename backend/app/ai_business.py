"""Task-specific validation and writes run in the worker's checkpoint transaction."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ai import enqueue
from .ai_config import Strict
from .answer_models import AnswerEntry, QuestionReflection
from .answers import get_entry, save_answer
from .auth import require_admin
from .db import get_db
from .ingestion import finish_extraction
from .models import Content
from .projects import checked_content, evidence_query
from .question_extraction import (
    UNASSIGNED_OUTPUT,
    assigned,
    earlier_questions,
    expand_starts,
    open_question,
    starts_request,
)
from .v2_models import Evidence, ProjectLink, ProjectProfile

router = APIRouter(prefix="/api/v2", dependencies=[Depends(require_admin)])


class Generate(Strict):
    question_ids: list[int] = Field(min_length=1, max_length=200)
    kind: Literal["ai", "project", "personal_suggestion"] = "ai"
    project_id: int | None = None
    reflection_ids: list[int] = Field(default_factory=list, max_length=50)
    entry_id: int | None = None
    model_id: str | None = None
    prompt_version_id: int | None = None
    depth: Literal["brief", "standard", "deep"] = "standard"


class Followup(Strict):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(default="", max_length=5000)


class AnswerOutput(Strict):
    body_md: str = Field(min_length=1, max_length=100000)
    oral_md: str = Field(default="", max_length=12000)
    explanation_md: str = Field(default="", max_length=30000)
    pitfalls_md: str = Field(default="", max_length=8000)
    followups: list[Followup] = Field(default_factory=list, max_length=12)
    evidence_ids: list[int] = Field(default_factory=list, max_length=24)
    unverified_claims: list[str] = Field(default_factory=list, max_length=30)
    questions_for_owner: list[str] = Field(default_factory=list, max_length=30)


def queue_answers(db, data, *, from_import=None, repair_generated=False, missing_only=False):
    ids = []
    for qid in dict.fromkeys(data.question_ids):
        q = checked_content(db, qid, "question")
        payload = {
            "question_id": qid,
            "content_version": q.version,
            "entry_id": data.entry_id,
            "project_id": data.project_id,
            "expected_revision": None,
            "reflection_ids": data.reflection_ids,
        }
        unit = {
            "question": q.title,
            "context": q.body,
            "reference": q.answer,
            "depth": data.depth,
            "output_schema": AnswerOutput.model_json_schema(),
            "external_verification": "not_checked",
        }
        group, role = "knowledge_enrichment", "answer"
        if data.entry_id:
            entry, rev = get_entry(db, qid, data.entry_id)
            if (
                entry.answer_type != ("personal" if data.kind == "personal_suggestion" else data.kind)
                or entry.project_id != data.project_id
            ):
                raise HTTPException(422, "目标答案的类型不匹配")
            payload["expected_revision"] = entry.current_revision
            unit["current_answer"] = rev.body_md
        if data.kind == "project":
            project = checked_content(db, data.project_id, "project")
            link = db.scalar(
                select(ProjectLink).where(
                    ProjectLink.project_id == project.id,
                    ProjectLink.question_id == qid,
                    ProjectLink.confirmed.is_(True),
                )
            )
            if not link or not link.evidence_ids:
                raise HTTPException(422, "请先确认题目关联并选择项目证据")
            evidence = db.scalars(evidence_query(project.id).where(Evidence.id.in_(link.evidence_ids))).all()
            if len(evidence) != len(set(link.evidence_ids)):
                raise HTTPException(409, "部分证据已过期，请重新选择")
            profile = db.get(ProjectProfile, project.id)
            unit.update(
                project=project.title,
                dossier=profile.dossier if profile else "",
                confirmed_contribution=profile.contribution if profile else "",
                evidence=[
                    {
                        "id": e.id,
                        "path": e.path,
                        "line_start": e.line_start,
                        "line_end": e.line_end,
                        "snapshot_id": e.snapshot_id,
                        "text": e.body,
                    }
                    for e in evidence
                ],
                _contract="仅引用输入的 evidence.id。证据不足时使用空 evidence_ids 并说明待核实问题。源码不能证明个人贡献。",
            )
            role, group = "project", "project_grounding"
        elif data.kind == "personal_suggestion":
            reflections = db.scalars(
                select(QuestionReflection).where(
                    QuestionReflection.question_id == qid, QuestionReflection.id.in_(data.reflection_ids)
                )
            ).all()
            if len(reflections) != len(set(data.reflection_ids)):
                raise HTTPException(422, "感悟不属于当前题目")
            unit.update(
                reflections=[r.body_md for r in reflections],
                _contract="整理为个人答案建议，保留我的不确定项。",
            )
            group, role = "review_and_reflection", "review"
        elif not unit["reference"]:
            from .answers import entries_stmt

            first = db.execute(entries_stmt(qid).where(AnswerEntry.answer_type == "source")).first()
            if first:
                unit["reference"] = first[1].body_md
        if from_import:
            payload["import_id"] = from_import
            payload["repair_generated"] = repair_generated
        if missing_only:
            payload["missing_only"] = True
        j = enqueue(
            db,
            kind=data.kind,
            import_unlimited=from_import,
            role=role,
            prompt_group=group,
            payload=payload,
            units=[unit],
            model_id=data.model_id,
            prompt_version_id=data.prompt_version_id,
        )
        if data.kind == "ai":
            from .ai_prompts import compose

            j.prompt_snapshot = compose(db, j.prompt_snapshot, ["answer_writing"])
            if repair_generated:
                from .ai_models import PromptVersion
                from .ai_prompts import active_ids, snapshot

                j.prompt_snapshot = {
                    **j.prompt_snapshot,
                    "generated_repair": snapshot(db.get(PromptVersion, active_ids(db)["markdown_repair"])),
                }
        ids.append(j.id)
    return ids


@router.post("/generate")
def generate(data: Generate, db: Session = Depends(get_db)):
    ids = queue_answers(db, data)
    db.commit()
    return {"job_ids": ids}


class Recommend(Strict):
    query: str = Field(min_length=1, max_length=150)


@router.post("/projects/{pid}/recommend")
def recommend(pid: int, data: Recommend, db: Session = Depends(get_db)):
    project = checked_content(db, pid, "project")
    evid = db.scalars(
        evidence_query(pid).where(Evidence.body.icontains(data.query, autoescape=True)).limit(12)
    ).all()
    from .content import content_search_condition
    from .models import Category

    candidates = db.execute(
        select(Content.id, Content.title)
        .where(
            Content.kind == "question",
            Content.deleted_at.is_(None),
            content_search_condition(db, data.query)
            | Content.category_id.in_(
                select(Category.id).where(Category.name.icontains(data.query, autoescape=True))
            ),
        )
        .limit(50)
    ).all()
    if not evid or not candidates:
        raise HTTPException(422, "没有匹配的项目证据或已有题目")
    unit = {
        "project": project.title,
        "evidence": [[e.id, e.path, e.body[:3000]] for e in evid],
        "questions": [list(r) for r in candidates],
        "_contract": "返回 {links:[{question_id:int,evidence_ids:[int],reason:str}]}。仅推荐有直接依据的给定题目，允许空列表。",
    }
    j = enqueue(
        db,
        kind="recommend",
        role="project",
        prompt_group="project_grounding",
        payload={"project_id": pid},
        units=[unit],
    )
    db.commit()
    return {"job_id": j.id}


def rejected_assignment(job, index):
    return any(
        r["index"] == index
        and not r.get("before_split")
        and r.get("error_code") in ("invalid_result", "invalid_output")
        for r in job.runs
    )


def use_starts(job, index):
    unit = job.units[index]
    return (
        unit.get("boundary_contract") == "starts_v1"
        and not unit.get("source_layout_ids")
        and rejected_assignment(job, index)
    )


def open_answer_started(job, index, question):
    return bool(
        question
        and "source_question_ids" in job.units[index]
        and any(
            row["question"] == question and row.get("answers")
            for result in job.results[:index]
            for row in result["questions"]
        )
    )


def prepare_unit(db, job, index):
    if job.kind == "research":
        from .research_workflow import prepare

        return prepare(db, job, index)
    unit = job.units[index]
    if job.kind == "ai" and job.payload.get("missing_only"):
        from .import_answers import still_missing

        if not still_missing(db, job):
            raise HTTPException(409, "题目已改变或已有参考答案")
    if job.kind == "import_audit" and job.payload.get("audit_replay_of"):
        from .audit_replay import stale_candidates

        if stale_candidates(db, job):
            raise HTTPException(409, "分片中的题目或来源已变化，请重新确认")
    if job.kind == "import_audit" and job.payload.keys() & {"manual_candidate", "document_source_id"}:
        from .import_audit import manual_audit_current

        if not manual_audit_current(db, job):
            raise HTTPException(409, "题目或原文归属已改变")
    if job.kind == "format" and job.payload.get("published_revision"):
        from .published_format import current

        if not current(db, job):
            raise HTTPException(409, "正文或答案版本已变化，请重新确认")
    if job.kind == "format" and job.payload.get("send_tables"):
        from .formatting import table_input

        return table_input(db, job, unit)
    if job.kind == "extract" and unit.get("classification_retry"):
        return unit
    if job.kind in ("extract", "extract_part"):
        if unit.get("source_answer_frames"):
            request = {key: value for key, value in unit.items() if key != "source_answer_frames"}
            shared = {
                frame["stem"][0]: frame["instructions"] for frame in unit["source_answer_frames"]
                if frame.get("instructions")
            }
            if shared:
                request["shared_context_by_question"] = shared
                request["_contract"] += "shared_context_by_question 列出每个小问适用的题设块。后续小问可能另有新增条件。"
            return request
        closed = unit.get("source_descriptions_closed")
        previous = None if closed else open_question(job.results, job.units)
        line = next(
            (value for u in reversed(job.units[:index]) for k, value in u["blocks"] if k == previous), None
        )
        if use_starts(job, index):
            return starts_request(unit, line)
        request = {**unit, "previous_open_question": {"id": previous, "title": line} if previous else None}
        if open_answer_started(job, index, previous):
            request["previous_open_question"]["answer_started"] = True
            request["_contract"] += (
                "上一题的答案已经开始。续接上一题的代码、示例和解释使用 answers。"
                "新题另列，归属不明就留待核对。"
            )
        if unit.get("boundary_contract") in {"linked_footnotes_v1", "multipart_v1"} and rejected_assignment(
            job, index
        ):
            request["_contract"] += (
                "上次输出未通过校验。重新核对题首、子问和脚注归属，只输出一个 JSON 对象。"
                "按 output_schema 保留每题的全部必填字段。连续块合并为一个含 start、end 的区间。"
                "每块只能使用一次。stem 从 title_end 下一块开始，无 title_end 时从 question 下一块开始。无法确认的块留空。"
            )
        elif unit.get("source_question_ids") and rejected_assignment(job, index):
            request["_contract"] += (
                "上次结果未通过校验。优先核对每个 source_question_ids。"
                "只在第一个作者标题之前接续上题。每个题干、答案和忽略区间互不重叠。"
            )
        if unit.get("reference_contract") == "indexed_stems_v1" and not closed:
            request["earlier_questions"] = earlier_questions(job.units[:index], job.results)
        return request
    return unit


def apply_unit(db, job, index, result):
    if job.kind == "classify":
        from .import_audit import validate_suggestion

        validate_suggestion(job, result)
        return
    if job.kind == "format" and job.payload.get("published_revision"):
        from .published_format import apply

        return apply(db, job, result)
    if job.kind == "format":
        from .formatting import apply

        return apply(db, job, result)
    if job.kind == "extract" and job.units[index].get("classification_retry"):
        from .import_audit import apply_categories

        return apply_categories(db, job, index, result)
    if job.kind in ("import_audit", "import_audit_part"):
        from .import_audit import apply

        return apply(db, job, index, result)
    if job.kind == "interview_followup":
        from .interview import verify

        return verify(job.units[index], result)
    if job.kind == "research":
        from .research_workflow import apply

        return apply(db, job, index, result)
    if job.kind in ("extract", "extract_part"):
        try:
            if "validation" in result:
                raise ValueError("reserved_result_field")
            unit = job.units[index]
            previous = (
                None if unit.get("source_descriptions_closed") else open_question(job.results, job.units)
            )
            if use_starts(job, index):
                expanded = expand_starts(job.units[index], result, previous)
                result.clear()
                result.update(expanded)
            rows, _, _ = assigned(unit, result, previous, earlier_questions(job.units[:index], job.results))
            if open_answer_started(job, index, previous) and any(
                row["id"] == previous and row["question_block_ids"] for row in rows
            ):
                raise ValueError("stem_after_source_answer")
            # Recheck omitted example headings once. Retain usable work on the final attempt.
            missed = set(unit.get("numbered_examples", [])) - {row["id"] for row in rows}
            gaps = any(
                set(unit.get("example_context", {}).get(row["id"], [])) - set(row["question_block_ids"])
                for row in rows
            )
            by_head = {row["id"]: row for row in rows}
            frame_gap = any(
                (row := by_head.get(frame["stem"][0]))
                and (row["question_block_ids"] != frame["stem"] or row["answer_block_ids"] != frame["answer"])
                for frame in unit.get("worked_examples", [])
            )
            if not rejected_assignment(job, index):
                if missed:
                    raise ValueError("missed_example")
                if gaps:
                    raise ValueError("missing_example_context")
                if frame_gap:
                    raise ValueError("incomplete_example_frame")
        except ValueError:
            # After a rejected response and one fresh attempt, keep this whole chunk for human review.
            if not rejected_assignment(job, index):
                raise
            result.clear()
            result.update(questions=[], ignored=[], validation=UNASSIGNED_OUTPUT)

        if job.kind == "extract" and index + 1 == len(job.units):
            finish_extraction(db, job, [*job.results, result])
        return
    p = job.payload
    if job.kind == "recommend":
        candidates = {q[0] for q in job.units[0]["questions"]}
        evidence = {e[0] for e in job.units[0]["evidence"]}
        if not isinstance(result.get("links"), list) or len(result["links"]) > len(candidates):
            raise ValueError("invalid_links")
        for row in result["links"]:
            if (
                row["question_id"] not in candidates
                or not row["evidence_ids"]
                or not set(row["evidence_ids"]) <= evidence
                or not isinstance(row.get("reason"), str)
            ):
                raise ValueError("invalid_evidence")
        return
    if job.kind == "inspect":
        if job.units[index].get("vision_review"):
            from .import_vision import validate_vision

            validate_vision(job.units[index], result)
        if not isinstance(result.get("body_md"), str) or len(result["body_md"]) > 100000:
            raise ValueError("invalid_review")
        return
    if job.kind not in ("ai", "project", "personal_suggestion"):
        raise ValueError("unknown_task")
    if job.kind == "ai" and p.get("missing_only"):
        from .import_answers import still_missing
        from .import_monitor import event

        if not still_missing(db, job):
            job.payload = {**p, "answer_skipped": True}
            result["validation"] = "superseded"
            event(db, p["import_id"], "answer.superseded", job=job.id, question=p["question_id"])
            return
    q = checked_content(db, p["question_id"], "question")
    if q.version != p["content_version"]:
        raise ValueError("question_changed")
    if job.kind == "ai" and p.get("import_id"):
        from .formatting import generated

        output = generated(db, job, q, index, result)
        if output is None:
            return
    else:
        output = AnswerOutput.model_validate(result)
    if job.kind == "personal_suggestion":
        return
    if job.kind == "project":
        allowed = {e["id"] for e in job.units[0]["evidence"]}
        if not set(output.evidence_ids) <= allowed:
            raise ValueError("invalid_evidence")
        if not output.evidence_ids:
            result["status"] = "insufficient_evidence"
            return
        valid = set(
            db.scalars(
                evidence_query(p["project_id"])
                .with_only_columns(Evidence.id)
                .where(Evidence.id.in_(output.evidence_ids))
            )
        )
        if valid != set(output.evidence_ids):
            raise ValueError("stale_evidence")
    result_revision = save_answer(
        db,
        q.id,
        job.kind,
        output.body_md,
        entry_id=p["entry_id"],
        expected_revision=p["expected_revision"],
        project_id=p["project_id"],
        oral_md=output.oral_md,
        explanation_md=output.explanation_md,
        pitfalls_md=output.pitfalls_md,
        followups=[n.model_dump() for n in output.followups],
        provenance={
            "evidence_ids": output.evidence_ids,
            "unverified_claims": output.unverified_claims,
            "questions_for_owner": output.questions_for_owner,
            "model": job.model_snapshot["model_id"],
            "prompt_version": job.prompt_version_id,
            "external_verification": "not_checked",
        },
        origin_kind="model",
        created_by="ai",
        ai_run_id=job.id,
    )
    result["answer_revision_id"] = result_revision.id
