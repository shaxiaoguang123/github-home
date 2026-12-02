"""Explicit, single-page image review. Model output stays attached to its source snapshot."""

import base64
import hashlib
import io
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from PIL import Image
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .ai_models import AIJob
from .db import get_db
from .document_ir import preview_path, read_ir
from .question_extraction import BlockId, Short
from .schemas import StrictModel
from .visual_transcription import Focus, focus_contract, validate_transcription

router = APIRouter()


class PageScope(StrictModel):
    document_version: str = Field(pattern=r"^[a-f0-9]{32}$")
    page: int = Field(ge=1, le=200)
    focus: Focus = "general"
    block_id: BlockId | None = Field(None, max_length=80)


class PageInspect(PageScope):
    model_id: Short | None = None
    allow_page_image: Literal[True]


class VisionFinding(StrictModel):
    block_id: BlockId | None
    issue: Literal["ocr", "code", "formula", "table", "image", "unreadable", "boundary"]
    transcription: str = Field("", max_length=5000)
    note: str = Field(min_length=1, max_length=1000)


class VisionReview(StrictModel):
    page: int = Field(ge=1, le=200)
    findings: list[VisionFinding] = Field(max_length=40)


def vision_unit(jid, ir, number, selected=None, *, focus="general", block_id=None):
    page = next((p for p in ir["pages"] if p["page"] == number and p["preview_sha256"]), None)
    if not page:
        raise HTTPException(422, "所选页没有可校对的原图")
    path = preview_path(jid, page)
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != page["preview_sha256"]:
        raise HTTPException(409, "原页图像已变更，请重新解析")
    with Image.open(path) as img:
        img.thumbnail((1800, 1800))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=88)
    page_blocks = [
        b for b in ir["blocks"] if b["page"] == number and (selected is None or b["id"] in selected)
    ]
    target = None
    neighbors = []
    if block_id:
        target = next((b for b in page_blocks if b["id"] == block_id), None)
        if target is None:
            raise HTTPException(422, "所选文字块不属于此页")
        index = page_blocks.index(target)
        neighbors = [b["raw_text"][:500] for b in page_blocks[max(0, index - 12) : index + 13]]
        page_blocks = [target]
    unit = {
        "vision_review": True,
        "page": number,
        "preview_sha256": page["preview_sha256"],
        "source": [[b["id"], b["raw_text"][:500]] for b in page_blocks[:240]],
        "image_jpeg": base64.b64encode(buf.getvalue()).decode(),
        "output_schema": VisionReview.model_json_schema(),
        "_contract": (
            "对照所给整页图像检查 source 中的 OCR、代码缩进、公式、表格、题目边界或视觉遗漏。"
            "只返回 JSON：page 和 findings。每条包含 block_id、issue、transcription、note。"
            "只引用本页提供的 ID。图像中有内容但无对应文字块时 block_id 为 null。"
            "transcription 只抄可辨认原文，不清楚则留空；不得补写答案。无问题时 findings 为空数组。"
        ),
    }
    if focus != "general":
        schema, contract = focus_contract(focus)
        unit.update(
            focus=focus,
            output_schema=schema.model_json_schema(),
            _contract=(
                contract + " 输入文字只用于对应原页；不改写题意，不求解，不补全缺失值。"
                "只引用本页提供的 block_id；无对应文字块时为 null。没有疑处的 uncertainty 为空字符串。"
            ),
        )
    if target:
        unit["nearby_text"] = neighbors
        unit["target_block_id"] = block_id
        unit["target_regions"] = [r["polygon"] for r in target["regions"] if r["page"] == number]
        unit["_contract"] += (
            " 仅处理 target_block_id 对应位置。target_regions 是左上角为原点的归一化坐标。"
            "若块位于多行公式或表格内，返回与它相交的完整公式或完整表；"
            "nearby_text 是同页相邻文字，用来核对行列，不作为额外的引用目标。不得按常见表格模板补行。看不清行名、表形时不要生成表。每项引用必须等于 target_block_id。"
        )
    return unit


def validate_vision(unit, result):
    if unit.get("focus", "general") != "general":
        validate_transcription(unit, result)
        return
    review = VisionReview.model_validate(result)
    allowed = {b for b, _ in unit["source"]}
    if review.page != unit["page"] or any(
        (f.block_id is not None and f.block_id not in allowed)
        or (unit.get("target_block_id") and f.block_id != unit["target_block_id"])
        for f in review.findings
    ):
        raise ValueError("invalid_vision_reference")
    lines = [f"第 {review.page} 页"]
    for f in review.findings:
        location = f.block_id or "页图"
        lines.append(f"**{location}**　{f.note}")
        if f.transcription:
            lines.append("\n".join("    " + line for line in f.transcription.splitlines()))
    if not review.findings:
        lines.append("本次模型未标出需修订的内容。")
    result["body_md"] = "\n\n".join(lines)
    result["preview_sha256"] = unit["preview_sha256"]


@router.post("/{jid}/inspect-page")
def inspect_page(jid: int, data: PageInspect, db: Session = Depends(get_db)):
    from .ai import enqueue

    ir = read_ir(db, jid, data.document_version)
    unit = vision_unit(jid, ir, data.page, focus=data.focus, block_id=data.block_id)
    job = enqueue(
        db,
        kind="inspect",
        role="vision",
        prompt_group="review_and_reflection",
        model_id=data.model_id,
        payload={"import_id": jid, "purpose": "vision", **data.model_dump()},
        units=[unit],
    )
    db.commit()
    return {"job_id": job.id}


@router.get("/{jid}/inspect-page")
def latest_page_inspection(jid: int, scope: Annotated[PageScope, Query()], db: Session = Depends(get_db)):
    payload = AIJob.payload
    job_id = db.scalar(
        select(AIJob.id)
        .where(
            AIJob.kind == "inspect",
            payload["allow_page_image"].as_boolean().is_(True),
            payload["import_id"].as_integer() == jid,
            payload["document_version"].as_string() == scope.document_version,
            payload["page"].as_integer() == scope.page,
            func.coalesce(payload["focus"].as_string(), "general") == scope.focus,
            payload["block_id"].as_string() == scope.block_id,
        )
        .order_by(AIJob.id.desc())
        .limit(1)
    )
    return {"job_id": job_id}
