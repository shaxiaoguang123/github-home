"""Deterministic research stages. Models propose facts; the application owns all citations and writes."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field
from sqlalchemy import select

from .ai_config import Strict
from .answer_models import AnswerEntry, AnswerRevision
from .models import Content
from .research_models import ResearchRun, ResearchSource
from .research_sources import checksum

Text = Annotated[str, Field(min_length=1, max_length=900)]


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


class Synthesis(Strict):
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
            "_contract": "只提取回答当前子问题的证据。source_id 必须属于 sources。quote 逐字复制一个连续片段；保留标点和大小写。start 可省略，若片段出现多次须给出准确的字符起点。没有依据则 findings 为空并填写 gaps。书目标题只能作为书目信息。",
            "output_schema": Extracted.model_json_schema(),
        }
        for sub in plan
    ]
    units.append(
        {
            "stage": "synthesis",
            "goal": question,
            "subquestions": plan,
            "_contract": "比较 findings 中的实际发现，对条件、局限和矛盾分别说明。在每个 section 的 finding_ids 中列出支持该解释的原样 ID，有缺口就写进 gaps。找不到支持时不建立该节。不要输出 Markdown 引用标记、URL 或新的来源。",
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
        if s.kind in ("content", "answer"):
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
    checked_sources(db, db.get(ResearchRun, job.payload["run_id"]))
    unit = job.units[index]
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
    incomplete = [q for i, q in enumerate(r.plan) if i >= len(batches) or not batches[i]["findings"]]
    for section in sections:
        if not set(section["finding_ids"]).issubset(evidence) or len(section["finding_ids"]) != len(
            set(section["finding_ids"])
        ):
            raise ValueError("unresolved_claim")
    gaps = list(
        dict.fromkeys(
            [*(g for b in batches for g in b["gaps"]), *gaps, *[f"缺少直接证据：{q}" for q in incomplete]]
        )
    )
    if not findings and not gaps:
        raise ValueError("empty_report")
    if findings and not sections and not gaps:
        raise ValueError("missing_synthesis")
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
        "partial": bool(incomplete or not sections),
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
        r.report = make_report(
            r, job.results, [s.model_dump() for s in output.sections], output.gaps, sources
        )
        log_event(db, r.id, "report.verified", claims=len(r.report["findings"]), partial=r.report["partial"])
