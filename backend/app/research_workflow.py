"""Deterministic research stages. Models propose facts; the application owns all citations and writes."""

from __future__ import annotations

import re
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field
from sqlalchemy import select

from .ai_config import Strict
from .answer_models import AnswerEntry, AnswerRevision
from .models import Content
from .research_models import ResearchRun, ResearchSource
from .research_sources import checksum

Text = Annotated[str, Field(min_length=1, max_length=900)]
# A model may also cite evidence in prose. Plain technical names such as resistor R1 are not citations.
_EVIDENCE_ID = r"(?:F[1-9]\d*\.[1-9]\d*|R[1-9]\d*)(?![A-Za-z0-9_]|\.\d)"
_CITATION_MENTION = re.compile(r"(?:〔|【|\[|(?:见|证据|引文|引用|补充)\s*[：:]?\s*)(" + _EVIDENCE_ID + r")")


class Finding(Strict):
    statement: Text
    source_id: int
    quote: Annotated[str, Field(min_length=4, max_length=700)]
    relation: Literal["supports", "qualifies", "contradicts"] = "supports"
    start: int | None = Field(None, ge=0)


class Extracted(Strict):
    findings: list[Finding] = Field(max_length=8)
    gaps: list[Text] = Field(max_length=6)


class Section(Strict):
    title: Annotated[str, Field(min_length=1, max_length=160)]
    interpretation: Annotated[str, Field(min_length=1, max_length=1400)]
    finding_ids: list[str] = Field(min_length=1, max_length=10)


class Supplement(Finding):
    question_number: int = Field(ge=1, le=5)


class Synthesis(Strict):
    supplements: list[Supplement] = Field(default_factory=list, max_length=5)
    sections: list[Section] = Field(max_length=8)
    gaps: list[Text] = Field(max_length=8)


def build_units(question, plan, sources):
    excerpts = [{k: s[k] for k in ("id", "title", "kind", "text")} for s in sources]
    units = [
        {
            "stage": "extract",
            "goal": question,
            "subquestion": sub,
            "sources": excerpts,
            "_contract": "只提取回答当前子问题的证据。source_id 必须属于 sources。quote 逐字复制一个连续片段；保留标点和大小写。start 可省略，若片段出现多次须给出准确的字符起点。可引用资料中关于未测量或缺少观测的陈述；即使该陈述有逐字依据，也要把无法回答的子问题及缺少的证据填入 gaps。没有依据则 findings 为空并填写 gaps。书目标题只能作为书目信息。",
            "output_schema": Extracted.model_json_schema(),
        }
        for sub in plan
    ]
    units.append(
        {
            "stage": "synthesis",
            "goal": question,
            "subquestions": plan,
            "sources": excerpts,
            "_contract": (
                "复查全部选定 sources，再综合 findings。逐项检查 known_gaps 是否真的缺少证据。"
                "原文已回答但 findings 遗漏的重要事实，放入 supplements，逐字引用并标明从 1 起的 question_number，依次使用 R1、R2 等 ID。"
                "sections 中每个事实都应由该段的 finding_ids 支持，补充事实也须在对应段落列入。"
                "比较时只对双方都有依据的同一指标判断异同。两份资料使用不同的条件描述，并不证明实际条件互斥或不同。"
                "混杂因素未经核实就写明是否相同尚未知。区分观测值、尚缺的对照和推断。"
                "如果只能说明某数据未测量或不足以计算，把缺少的证据在 gaps 中单独列出，正文解释原因。gaps 仅保留复查全部资料后仍存在的缺口。"
            ),
            "output_schema": Synthesis.model_json_schema(),
        }
    )
    return units


def checked_sources(db, r):
    rows = db.scalars(
        select(ResearchSource).where(ResearchSource.run_id == r.id, ResearchSource.id.in_(r.selected))
    ).all()
    if len(rows) != len(r.selected):
        raise ValueError("missing_snapshot")
    for s in rows:
        if checksum(s.body) != s.digest:
            raise ValueError("snapshot_changed")
        if s.kind in ("content", "answer", "review"):
            c = db.get(Content, s.content_id) if s.content_id else None
            if not c or c.deleted_at or c.status == "archived":
                raise ValueError("source_removed")
            if s.kind == "answer":
                rid = int(s.locator.split(":")[1].split("@")[0])
                rev = db.get(AnswerRevision, rid)
                entry = db.get(AnswerEntry, rev.answer_entry_id) if rev else None
                if not entry or entry.status != "approved" or entry.current_revision != rev.revision_number:
                    raise ValueError("answer_withdrawn")
    return rows


def prepare(db, job, index):
    run = db.get(ResearchRun, job.payload["run_id"])
    if not run or run.job_id != job.id or run.approved_hash != job.payload.get("approved_hash"):
        raise ValueError("invalid_approval")
    sources = {s.id: s for s in checked_sources(db, run)}
    unit = job.units[index]
    proposed = unit.get("sources", [])
    if (
        len(proposed) != len(sources)
        or {s["id"] for s in proposed} != set(sources)
        or any(
            s["text"] != sources[s["id"]].body
            or s["title"] != sources[s["id"]].title
            or s["kind"] != sources[s["id"]].kind
            for s in proposed
        )
    ):
        raise ValueError("approval_scope_changed")
    if unit["stage"] == "synthesis":
        return {
            **unit,
            "findings": [f for batch in job.results for f in batch["findings"]],
            "known_gaps": [g for batch in job.results for g in batch["gaps"]],
        }
    return unit


def verify_batch(unit, result, index):
    parsed = Extracted.model_validate(result)
    rows = {s["id"]: s for s in unit["sources"]}
    out = []
    for f in parsed.findings:
        source = rows.get(f.source_id)
        if not source:
            raise ValueError("unknown_source")
        text = source["text"]
        offset = text.find(f.quote) if f.start is None else f.start
        if (
            offset < 0
            or text[offset : offset + len(f.quote)] != f.quote
            or (f.start is None and text.find(f.quote, offset + 1) != -1)
        ):
            raise ValueError("unresolved_quote")
        out.append(
            {
                "id": f"F{index + 1}.{len(out) + 1}",
                "subquestion": unit["subquestion"],
                "statement": f.statement,
                "source_id": f.source_id,
                "quote": f.quote,
                "relation": f.relation,
                "start": offset,
                "end": offset + len(f.quote),
                "digest": checksum(text),
            }
        )
    if not out and not parsed.gaps:
        raise ValueError("empty_unit")
    return {"findings": out, "gaps": parsed.gaps}


def make_report(r, batches, sections, gaps, sources):
    findings = [f for b in batches for f in b["findings"]]
    evidence = {f["id"]: f for f in findings}
    quote_counts = Counter(f["quote"] for f in findings)
    supplements = [
        (f["id"], re.compile(r"(?<![A-Za-z0-9_])" + re.escape(f["quote"]) + r"(?![A-Za-z0-9_])"))
        for f in findings
        if f["id"].startswith("R") and len(f["quote"]) >= 8 and quote_counts[f["quote"]] == 1
    ]
    incomplete = [q for i, q in enumerate(r.plan) if i >= len(batches) or not batches[i]["findings"]]
    for section in sections:
        ids = section["finding_ids"]
        mentioned = _CITATION_MENTION.findall(section["title"] + "\n" + section["interpretation"])
        if not set([*ids, *mentioned]).issubset(evidence) or len(ids) != len(set(ids)):
            raise ValueError("unresolved_claim")
        verbatim = [fid for fid, literal in supplements if literal.search(section["interpretation"])]
        section["finding_ids"] = list(dict.fromkeys([*ids, *mentioned, *verbatim]))
    gaps = list(dict.fromkeys([*gaps, *[f"缺少直接证据：{q}" for q in incomplete]]))
    if not findings and not gaps:
        raise ValueError("empty_report")
    if findings and not sections and not gaps:
        raise ValueError("missing_synthesis")
    cited = {fid for section in sections for fid in section["finding_ids"]}
    additional = [f for f in findings if f["id"].startswith("R") and f["id"] not in cited]
    if additional:
        sections = [
            *sections,
            {
                "title": "复核补充的原文",
                "interpretation": "\n".join("「" + f["quote"] + "」" for f in additional),
                "finding_ids": [f["id"] for f in additional],
            },
        ]
    md = [f"# {r.question}", ""]
    for s in sections:
        md.extend(
            [
                f"## {s['title']}",
                s["interpretation"] + "  " + " ".join(f"〔{fid}〕" for fid in s["finding_ids"]),
                "",
            ]
        )
    if findings:
        md.append("## 可核查的依据")
        for f in findings:
            src = sources[f["source_id"]]
            md.extend(
                [
                    f"- 〔{f['id']}〕{f['statement']}（{src.title}）",
                    "",
                    *["> " + line for line in f["quote"].splitlines()],
                    "",
                ]
            )
            if src.kind in ("official", "crossref", "web_snippet"):
                md.append(src.locator)
    if gaps:
        md.extend(["", "## 待核实", *["- " + g for g in gaps]])
    return {
        "sections": sections,
        "findings": findings,
        "gaps": gaps,
        "unanswered": incomplete,
        "partial": bool(gaps or incomplete or not sections),
        "markdown": "\n".join(md),
    }


def apply(db, job, index, result):
    from .research import log_event

    r = db.get(ResearchRun, job.payload["run_id"])
    sources = {s.id: s for s in checked_sources(db, r)}
    if job.units[index]["stage"] == "extract":
        verified = verify_batch(job.units[index], result, index)
        result.clear()
        result.update(verified)
        log_event(
            db,
            r.id,
            "evidence.verified",
            step=index + 1,
            count=len(verified["findings"]),
            gaps=len(verified["gaps"]),
        )
    else:
        output = Synthesis.model_validate(result)
        batches = [{"findings": list(b["findings"]), "gaps": b["gaps"]} for b in job.results]
        for n, supplement in enumerate(output.supplements, 1):
            i = supplement.question_number - 1
            if i >= len(r.plan):
                raise ValueError("invalid_subquestion")
            checked = verify_batch(
                {"subquestion": r.plan[i], "sources": job.units[index]["sources"]},
                {"findings": [supplement.model_dump(exclude={"question_number"})], "gaps": []},
                i,
            )
            evidence = checked["findings"][0]
            evidence["id"] = f"R{n}"
            batches[i]["findings"].append(evidence)
        r.report = make_report(r, batches, [s.model_dump() for s in output.sections], output.gaps, sources)
        log_event(db, r.id, "report.verified", claims=len(r.report["findings"]), partial=r.report["partial"])
