"""Validate a selected page's visual transcription before offering it to a human reviewer."""

import re
import unicodedata
from typing import Annotated, Literal

from pydantic import Field

from .question_extraction import BlockId
from .schemas import StrictModel

Focus = Literal["general", "formula", "table"]
Cell = Annotated[str, Field(max_length=1500)] | None


class Formula(StrictModel):
    block_id: BlockId | None
    latex: str | None = Field(max_length=6000)
    uncertainty: str = Field(max_length=500)


class Formulas(StrictModel):
    page: int = Field(ge=1, le=200)
    formulas: list[Formula] = Field(max_length=40)


class Table(StrictModel):
    block_id: BlockId | None
    headers: list[Cell] = Field(min_length=1, max_length=40)
    source_note: str = Field(max_length=1500)
    rows: list[Annotated[list[Cell], Field(min_length=1, max_length=40)]] = Field(
        min_length=1, max_length=150
    )
    uncertainty: str = Field(max_length=500)


class Tables(StrictModel):
    page: int = Field(ge=1, le=200)
    tables: list[Table] = Field(max_length=12)


def focus_contract(focus):
    if focus == "formula":
        return Formulas, (
            "逐项抄录页图中的独立陈列公式以及题解中的计算式，须覆盖小字脚注和框内所有公式。"
            "返回 formulas 数组，每项的 latex 给出不带定界符的完整 LaTeX，准确保留根号、分式、"
            "上下标、求和上下界、系数和等号两侧。原页仅用普通语句叙述的数值、比较、结论不能另写成等式。保留同一行连续等号，不拼接独立语句。不能看清整式时 latex=null，uncertainty 写出疑处。"
        )
    return Tables, (
        "逐张转录页图中的二维表。返回 tables 数组，每表用 headers、rows 保存矩形行列，"
        "行名属于第一列，多行标题在对应列中合并。包含所有数字、符号和小数末尾的零。"
        "空白单元格必须给空字符串，无法辨认的单元格必须给 null，不能左移、补推或复制相邻值。"
        "表下方的注记照原样另记于 source_note，无表注给空字符串；不要将跨列脚注填进空白数据格。"
    )


def markdown_row(values):
    def format_cell(value):
        if value is None:
            return "〔待核〕"
        return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")

    return "| " + " | ".join(format_cell(v) for v in values) + " |"


def match_table_text(table, unit):
    """Flag values that lack textual corroboration while preserving the image transcription."""
    context = " ".join([text for _, text in unit["source"]] + unit.get("nearby_text", []))
    corpus = " ".join(unicodedata.normalize("NFKC", context).casefold().split())
    number = r"[-+−]?(?:[0-9]+(?:[.,][0-9]+)*|[.][0-9]+)(?:[eE][-+]?[0-9]+)?%?"
    numeric_tokens = set(re.findall(number, corpus))
    unverified = []
    for i, row in enumerate(table.rows, 1):
        for j, value in enumerate(row, 1):
            if not value:
                continue
            normalized = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
            if re.fullmatch(number, normalized):
                supported = normalized in numeric_tokens
            elif j == 1:
                supported = normalized in corpus
            else:
                continue
            if not supported:
                unverified.append([i, j])
    return unverified


def validate_transcription(unit, result):
    focus = unit["focus"]
    schema, _ = focus_contract(focus)
    parsed = schema.model_validate(result)
    entries = parsed.formulas if focus == "formula" else parsed.tables
    allowed = {block for block, _ in unit["source"]}
    anchor = unit.get("target_block_id")
    if parsed.page != unit["page"] or any(
        (v.block_id is not None and v.block_id not in allowed) or (anchor and v.block_id != anchor)
        for v in entries
    ):
        raise ValueError("invalid_vision_reference")
    drafts = []
    parts = []
    for entry in entries:
        if focus == "formula":
            if not (entry.latex or "").strip() and not entry.uncertainty.strip():
                raise ValueError("unexplained_unreadable_formula")
            content = "$$\n" + entry.latex.strip() + "\n$$" if (entry.latex or "").strip() else "〔待核〕"
        else:
            if any(len(row) != len(entry.headers) for row in entry.rows):
                raise ValueError("invalid_table_width")
            content = "\n".join(
                [markdown_row(entry.headers), markdown_row(["---"] * len(entry.headers))]
                + [markdown_row(row) for row in entry.rows]
            )
            if entry.source_note.strip():
                content += "\n\n" + entry.source_note.strip()
            missing = match_table_text(entry, unit)
            if missing:
                positions = "、".join(f"{row}行{col}列" for row, col in missing[:12])
                content += f"\n\n> 原文文字未匹配 · {positions}（共 {len(missing)} 格，请对照页图）"
        if entry.uncertainty.strip():
            content += "\n\n> 待核说明 · " + entry.uncertainty.strip()
        drafts.append(content)
        parts.append({"block_id": entry.block_id, "body_md": content})
    result["parts"] = parts
    result["transcription_md"] = "\n\n".join(drafts)
    result["body_md"] = result["transcription_md"] or "本次未转写到可定位的内容。"
    result["preview_sha256"] = unit["preview_sha256"]
    result["target_block_id"] = anchor
    result["focus"] = focus
