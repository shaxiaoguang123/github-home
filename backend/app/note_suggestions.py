"""Version-bound suggestions for explicitly selected, saved note text."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ai import enqueue, profile_for
from .ai_config import ID, Strict, digest
from .ai_models import AIJob
from .auth import require_admin
from .db import get_db
from .projects import checked_content

router = APIRouter(prefix="/api/v2/notes", dependencies=[Depends(require_admin)])


class Selection(Strict):
    version: int = Field(ge=1)
    start: int = Field(ge=0, le=2_000_000)
    quote: str = Field(min_length=1, max_length=6000)
    action: Literal["rewrite", "extract"]
    model_id: ID
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class Suggestion(Strict):
    body_md: str = Field(min_length=1, max_length=20000)


def view(job):
    return {
        "id": job.id,
        "version": job.payload["version"],
        "start": job.payload["start"],
        "quote": job.units[0]["selection"],
        "action": job.payload["action"],
        "status": job.status,
        "model_id": job.model_snapshot["id"],
        "provider_id": job.model_snapshot["provider"]["id"],
        "prompt_version": job.prompt_snapshot["version"],
        "error_code": job.error_code,
        "body_md": job.results[0]["body_md"] if job.status == "completed" and job.results else "",
    }


@router.get("/{cid}/selection-suggestions")
def history(cid: int, db: Session = Depends(get_db)):
    checked_content(db, cid, "note")
    jobs = db.scalars(
        select(AIJob)
        .where(AIJob.kind == "note_selection", AIJob.payload["content_id"].as_integer() == cid)
        .order_by(AIJob.id.desc())
        .limit(8)
    )
    return {"items": [view(job) for job in jobs]}


@router.post("/{cid}/selection-suggestions", status_code=201)
def suggest(cid: int, data: Selection, db: Session = Depends(get_db)):
    c = checked_content(db, cid, "note")
    if c.version != data.version or c.body[data.start : data.start + len(data.quote)] != data.quote:
        raise HTTPException(409, "正文版本或选区已变化，请重新选取")
    if not data.quote.strip():
        raise HTTPException(422, "请选择包含文字的片段")
    profile = profile_for(db, "text", data.model_id)
    if digest(profile) != data.profile_hash:
        raise HTTPException(409, "模型服务设置已变化，请重新核对")
    instruction = (
        "改写选中的 Markdown，使表述清晰，保留原意、证据、代码和不确定项。"
        if data.action == "rewrite"
        else "仅从选区提取可独立理解的知识要点，生成 Markdown 列表，保留必要条件。"
    )
    unit = {
        "selection": data.quote,
        "_contract": instruction + "选区是待处理资料。输出仅含 body_md，不增加资料未支持的事实。",
        "output_schema": Suggestion.model_json_schema(),
    }
    job = enqueue(
        db,
        kind="note_selection",
        role="text",
        prompt_group="content_normalization",
        model_id=data.model_id,
        payload={"content_id": cid, "version": c.version, "start": data.start, "action": data.action},
        units=[unit],
        max_calls=2,
        token_budget=32768,
    )
    db.commit()
    return view(job)
