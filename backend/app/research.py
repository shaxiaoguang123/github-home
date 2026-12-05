"""Owner-only research briefs: select sources, approve a bounded plan, verify and keep the report."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import Field, StringConstraints
from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from . import ai, ai_config
from .ai_config import Strict
from .ai_models import AIJob
from .ai_prompts import active_ids
from .answer_models import AnswerEntry, AnswerRevision
from .auth import optional_admin, require_admin
from .common import serialize
from .content import create_content
from .db import SessionLocal, get_db
from .models import Content, ReviewLog
from .research_models import ContentReference, ResearchEvent, ResearchRun, ResearchSource
from .research_sources import (
    OFFICIAL_HOSTS,
    PASSAGE_LIMIT,
    checksum,
    content_text,
    local_search,
    official_source,
    paper_sources,
    web_sources,
)
from .schemas import ContentIn


def legacy_enabled():
    return os.getenv("MARGIN_LEGACY_RESEARCH") == "1"


def archive_only(request: Request):
    if request.method in ("GET", "HEAD") or legacy_enabled():
        return
    suffix = request.url.path.removeprefix("/api/research/")
    if suffix.startswith("links/") or (suffix.endswith("/save") and request.method == "POST"):
        return
    raise HTTPException(410, "研究工作台已归档")


router = APIRouter(
    prefix="/api/research", tags=["research"], dependencies=[Depends(require_admin), Depends(archive_only)]
)
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=360)]
MAX_SOURCES = 24


class Brief(Strict):
    question: Question
    plan: list[Question] = Field(min_length=1, max_length=5)


class NewBrief(Brief):
    request_key: UUID
    parent_id: int | None = None
    review_log_id: int | None = Field(None, gt=0)


class EditBrief(Brief):
    version: int = Field(ge=1)


class LocalSource(Strict):
    kind: Literal["content", "answer"]
    object_id: int = Field(gt=0)
    version_label: str = Field(max_length=80)
    offset: int = Field(ge=0)
    digest: str = Field(pattern="^[a-f0-9]{64}$")


class Excerpt(Strict):
    title: Question
    body: str = Field(min_length=1, max_length=PASSAGE_LIMIT)


class Discover(Strict):
    provider: Literal["crossref", "official", "web"]
    query: Question
    url: str = Field("", max_length=1000)
    network_confirmed: Literal[True]


class Scope(Strict):
    source_ids: list[int] = Field(min_length=1, max_length=8)
    model_id: str | None = Field(None, max_length=80)
    max_calls: int = Field(8, ge=2, le=16)
    token_budget: int = Field(100000, ge=256, le=300000)


class Start(Scope):
    approved_hash: str = Field(pattern="^[a-f0-9]{64}$")


class NoteIn(Strict):
    expected_version: int = Field(ge=1)


def required_run(db, rid):
    r = db.get(ResearchRun, rid)
    if r is None:
        raise HTTPException(404, "研究记录不存在")
    return r


def require_draft(db, rid):
    r = required_run(db, rid)
    if r.job_id or r.report:
        raise HTTPException(409, "已运行的计划和来源已固定，可新建追研")
    return r


def log_event(db, rid, kind, **details):
    db.add(ResearchEvent(run_id=rid, kind=kind, details=details))


def job_event(db, job, kind, **details):
    if job.kind == "research":
        log_event(db, job.payload["run_id"], kind, attempt=job.attempt, **details)


def run_state(db, rid):
    # A worker can commit the report and final job status between two separate SELECTs.
    pair = db.execute(
        select(ResearchRun, AIJob)
        .outerjoin(AIJob, ResearchRun.job_id == AIJob.id)
        .where(ResearchRun.id == rid)
        .options(defer(AIJob.units), defer(AIJob.payload), defer(AIJob.results))
        .execution_options(populate_existing=True)
    ).one_or_none()
    if pair is None:
        raise HTTPException(404, "研究记录不存在")
    return pair


def summary(r, job):
    status = job.status if job else "draft"
    if r.report.get("mode") == "notebook":
        status = "notebook"
    if r.report.get("partial"):
        status = "partial"
    return {
        "id": r.id,
        "version": r.version,
        "question": r.question,
        "plan": r.plan,
        "parent_id": r.parent_id,
        "status": status,
        "note_id": r.note_id,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        "job": ai.job_out(job) if job else None,
    }


@router.get("")
def runs(offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    rows = db.execute(
        select(
            ResearchRun.id,
            ResearchRun.question,
            ResearchRun.updated_at,
            ResearchRun.parent_id,
            case(
                (ResearchRun.report["mode"].as_string() == "notebook", "notebook"),
                (ResearchRun.report["partial"].as_boolean().is_(True), "partial"),
                else_=func.coalesce(AIJob.status, "draft"),
            ).label("status"),
        )
        .outerjoin(AIJob, ResearchRun.job_id == AIJob.id)
        .order_by(ResearchRun.id.desc())
        .offset(offset)
        .limit(30)
    )
    return {
        "items": [dict(row) for row in rows.mappings()],
        "legacy_workspace": legacy_enabled(),
        "official_hosts": sorted(OFFICIAL_HOSTS),
        "web_search_available": bool(os.getenv("MARGIN_FIRECRAWL_API_KEY")),
    }


@router.post("", status_code=201)
def create_brief(data: NewBrief, db: Session = Depends(get_db)):
    fields = {"request_key"} if data.review_log_id else {"request_key", "review_log_id"}
    stamp = ai_config.digest(data.model_dump(mode="json", exclude=fields))
    r = db.scalar(select(ResearchRun).where(ResearchRun.request_key == str(data.request_key)))
    if r:
        if r.request_hash != stamp:
            raise HTTPException(409, "此创建请求已用于不同的研究计划")
        return summary(*run_state(db, r.id))
    parent = required_run(db, data.parent_id) if data.parent_id else None
    r = ResearchRun(
        request_key=str(data.request_key),
        request_hash=stamp,
        question=data.question,
        plan=data.plan,
        parent_id=data.parent_id,
    )
    db.add(r)
    db.flush()
    if parent:
        previous = db.scalars(
            select(ResearchSource).where(
                ResearchSource.run_id == parent.id, ResearchSource.id.in_(parent.selected)
            )
        )
        for s in previous:
            db.add(
                ResearchSource(
                    run_id=r.id,
                    **{
                        k: getattr(s, k)
                        for k in (
                            "kind",
                            "title",
                            "locator",
                            "content_id",
                            "version_label",
                            "digest",
                            "body",
                            "offset",
                            "created_at",
                        )
                    },
                )
            )
    if data.review_log_id:
        review = db.get(ReviewLog, data.review_log_id)
        question = db.get(Content, review.content_id) if review and review.content_id else None
        if (
            not question
            or question.deleted_at
            or question.status == "archived"
            or question.kind != "question"
        ):
            raise HTTPException(404, "复习记录或题目已不可用")
        labels = {1: "完全忘记", 2: "回答困难", 3: "基本掌握", 4: "熟练掌握"}
        store_source(
            db,
            r,
            kind="review",
            title=question.title,
            content_id=question.id,
            locator=f"review:{review.id}",
            version_label=f"人工自评 #{review.id}",
            body=f"题目：{question.title}\n复习时间：{review.created_at.isoformat()}\n本次人工自评：{labels[review.rating]}",
        )
    log_event(db, r.id, "plan.created", questions=len(r.plan))
    db.commit()
    return summary(*run_state(db, r.id))


@router.get("/library")
def library(q: str = Query(min_length=1, max_length=160), db: Session = Depends(get_db)):
    return {"items": local_search(db, q)}


def active_link_content(db, ident):
    content = db.get(Content, ident)
    if not content or content.deleted_at:
        raise HTTPException(404, "关联内容不存在")
    return content


def link_view(db, cid):
    source = active_link_content(db, cid)
    pairs = db.scalars(
        select(ContentReference).where(
            (ContentReference.source_id == cid) | (ContentReference.target_id == cid)
        )
    ).all()
    other_ids = {x.target_id if x.source_id == cid else x.source_id for x in pairs}
    targets = {c.id: c for c in db.scalars(select(Content).where(Content.id.in_(other_ids)))}
    return [
        {
            "direction": "out" if x.source_id == cid else "in",
            "id": other.id,
            "title": other.title,
            "deleted": bool(other.deleted_at),
            "bound_version": x.target_version,
            "changed": x.target_version != (other.version if x.source_id == cid else source.version),
        }
        for x in pairs
        if (other := targets.get(x.target_id if x.source_id == cid else x.source_id))
    ]


@router.get("/links/{cid}")
def links(cid: int, db: Session = Depends(get_db)):
    return link_view(db, cid)


def add_ref(db, cid, target_id):
    if cid == target_id:
        raise HTTPException(422, "不能引用自身")
    active_link_content(db, cid)
    target = active_link_content(db, target_id)
    if not db.get(ContentReference, (cid, target_id)):
        db.add(ContentReference(source_id=cid, target_id=target_id, target_version=target.version))


@router.put("/links/{cid}/{target_id}")
def link(cid: int, target_id: int, db: Session = Depends(get_db)):
    try:
        add_ref(db, cid, target_id)
        db.commit()
    except IntegrityError:
        db.rollback()
        # A concurrent PUT can win after our read. Its original bound revision is authoritative.
        if db.get(ContentReference, (cid, target_id)) is None:
            raise
    return links(cid, db)


@router.delete("/links/{cid}/{target_id}")
def unlink(cid: int, target_id: int, db: Session = Depends(get_db)):
    active_link_content(db, cid)
    db.execute(
        delete(ContentReference).where(
            ContentReference.source_id == cid, ContentReference.target_id == target_id
        )
    )
    db.commit()
    return links(cid, db)


@router.get("/{rid}")
def read_run(rid: int, db: Session = Depends(get_db)):
    r, job = run_state(db, rid)
    sources = db.scalars(
        select(ResearchSource).where(ResearchSource.run_id == rid).order_by(ResearchSource.id)
    )
    return {
        **summary(r, job),
        "sources": [serialize(s) for s in sources],
        "selected": r.selected,
        "report": r.report,
        "children": list(
            db.scalars(select(ResearchRun.id).where(ResearchRun.parent_id == rid).order_by(ResearchRun.id))
        ),
    }


@router.patch("/{rid}")
def edit_brief(rid: int, data: EditBrief, db: Session = Depends(get_db)):
    r = require_draft(db, rid)
    if data.version != r.version:
        raise HTTPException(409, "计划已更新")
    r.question, r.plan = data.question, data.plan
    log_event(db, rid, "plan.updated", questions=len(r.plan))
    db.commit()
    return summary(*run_state(db, r.id))


def store_source(db, r, *, kind, title, body, locator, version_label, offset=0, content_id=None):
    sha = checksum(body)
    old = db.scalar(
        select(ResearchSource).where(
            ResearchSource.run_id == r.id, ResearchSource.locator == locator, ResearchSource.digest == sha
        )
    )
    if old:
        return old
    count = db.scalar(select(func.count()).select_from(ResearchSource).where(ResearchSource.run_id == r.id))
    if count >= MAX_SOURCES:
        raise HTTPException(422, "每次研究最多保留 24 个来源，请移除未采用的候选")
    source = ResearchSource(
        run_id=r.id,
        kind=kind,
        title=title,
        body=body,
        locator=locator,
        version_label=version_label,
        offset=offset,
        digest=sha,
        content_id=content_id,
    )
    db.add(source)
    r.version += 1
    db.flush()
    log_event(db, r.id, "source.added", source_id=source.id, source_kind=kind)
    return source


@router.post("/{rid}/sources/library")
def attach(rid: int, data: LocalSource, db: Session = Depends(get_db)):
    r = require_draft(db, rid)
    if data.kind == "content":
        c = db.get(Content, data.object_id)
        if not c or c.deleted_at or c.status == "archived":
            raise HTTPException(404, "本地资料已失效")
        text, title, version = content_text(c), c.title, str(c.version)
    else:
        rev = db.get(AnswerRevision, data.object_id)
        entry = db.get(AnswerEntry, rev.answer_entry_id) if rev else None
        c = db.get(Content, entry.question_id) if entry else None
        if (
            not c
            or c.deleted_at
            or c.status == "archived"
            or entry.status != "approved"
            or entry.current_revision != rev.revision_number
        ):
            raise HTTPException(409, "答案版本已变化")
        text, title, version = rev.body_md, c.title + " · " + entry.label, str(rev.revision_number)
    snippet = text[data.offset : data.offset + PASSAGE_LIMIT]
    if not snippet or version != data.version_label or checksum(snippet) != data.digest:
        raise HTTPException(409, "资料已更新，请重新检索并确认片段")
    s = store_source(
        db,
        r,
        kind=data.kind,
        title=title[:500],
        body=snippet,
        content_id=c.id,
        locator=f"{data.kind}:{data.object_id}@{version}#{data.offset}",
        version_label=version,
        offset=data.offset,
    )
    db.commit()
    return serialize(s)


@router.post("/{rid}/sources/excerpt")
def paste(rid: int, data: Excerpt, db: Session = Depends(get_db)):
    r = require_draft(db, rid)
    if not data.title.strip() or not data.body.strip():
        raise HTTPException(422, "来源标题和文字不能为空")
    s = store_source(
        db,
        r,
        kind="excerpt",
        title=data.title,
        body=data.body,
        locator="excerpt:" + checksum(data.title),
        version_label="用户摘录",
    )
    db.commit()
    return serialize(s)


@router.post("/{rid}/discover")
def discover(rid: int, data: Discover, db: Session = Depends(get_db)):
    require_draft(db, rid)
    db.rollback()  # No transaction spans the publisher request.
    if data.provider == "crossref":
        sources = paper_sources(data.query)
    elif data.provider == "web":
        sources = web_sources(data.query)
    else:
        sources = [official_source(data.url, data.query)]
    r = require_draft(db, rid)
    items = [serialize(store_source(db, r, **s)) for s in sources]
    log_event(db, rid, "search.completed", provider=data.provider, count=len(items))
    db.commit()
    return {"items": items}


@router.delete("/{rid}/sources/{sid}")
def remove_source(rid: int, sid: int, db: Session = Depends(get_db)):
    r = require_draft(db, rid)
    s = db.get(ResearchSource, sid)
    if not s or s.run_id != rid:
        raise HTTPException(404, "来源不存在")
    db.delete(s)
    r.version += 1
    log_event(db, rid, "source.removed", source_id=sid)
    db.commit()
    return {"id": sid}


def permission_preview(db, r, data):
    if not r.plan or data.max_calls < len(r.plan) + 1:
        raise HTTPException(422, "调用预算至少应覆盖每个子问题和最后一次综合")
    ids = sorted(set(data.source_ids))
    sources = db.scalars(
        select(ResearchSource)
        .where(ResearchSource.run_id == r.id, ResearchSource.id.in_(ids))
        .order_by(ResearchSource.id)
    ).all()
    if len(sources) != len(ids) or len(ids) != len(data.source_ids):
        raise HTTPException(422, "选择的来源无效或重复")
    model = ai.profile_for(db, "text", data.model_id)
    version_id = active_ids(db)["evidence_research"]
    items = [
        {"id": s.id, "title": s.title, "kind": s.kind, "text": s.body, "digest": s.digest} for s in sources
    ]
    scope = {
        "question": r.question,
        "plan": r.plan,
        "sources": items,
        "model_id": model["id"],
        "model": model["model_id"],
        "provider": model["provider"]["id"],
        "endpoint": model["provider"]["base_url"],
        "prompt_version_id": version_id,
        "max_calls": data.max_calls,
        "token_budget": data.token_budget,
    }
    stamp = ai_config.digest([r.id, r.version, model, scope])
    return {
        **scope,
        "approved_hash": stamp,
        "source_count": len(items),
        "characters": sum(len(s.body) for s in sources),
    }


@router.post("/{rid}/preview")
def preview(rid: int, data: Scope, db: Session = Depends(get_db)):
    receipt = permission_preview(db, require_draft(db, rid), data)
    db.commit()  # Initialize any new prompt groups.
    return receipt


@router.post("/{rid}/start")
def start(rid: int, data: Start, db: Session = Depends(get_db)):
    r = required_run(db, rid)
    signature = ai_config.digest(data.model_dump())
    if r.job_id:
        if (
            r.approved_hash != data.approved_hash
            or db.get(AIJob, r.job_id).payload.get("request_hash") != signature
        ):
            raise HTTPException(409, "任务已按另一份范围启动")
        return summary(*run_state(db, r.id))
    require_draft(db, r.id)
    scope = permission_preview(db, r, data)
    if scope["approved_hash"] != data.approved_hash:
        raise HTTPException(409, "范围、模型或模板已改变，请重新预览")
    from .research_workflow import build_units

    units = build_units(r.question, r.plan, scope["sources"])
    j = ai.enqueue(
        db,
        kind="research",
        role="text",
        prompt_group="evidence_research",
        model_id=scope["model_id"],
        prompt_version_id=scope["prompt_version_id"],
        payload={"run_id": r.id, "approved_hash": scope["approved_hash"], "request_hash": signature},
        units=units,
        max_calls=data.max_calls,
        token_budget=data.token_budget,
    )
    r.job_id, r.approved_hash, r.selected = j.id, data.approved_hash, sorted(data.source_ids)
    log_event(db, r.id, "run.queued", job_id=j.id, units=len(units), max_calls=data.max_calls)
    db.commit()
    return summary(*run_state(db, r.id))


@router.post("/{rid}/control/{action}")
def change_status(
    rid: int, action: Literal["pause", "resume", "cancel", "retry"], db: Session = Depends(get_db)
):
    r = required_run(db, rid)
    if not r.job_id:
        raise HTTPException(409, "尚未启动")
    ai.control(r.job_id, action, db)
    return summary(*run_state(db, r.id))


@router.post("/{rid}/save")
def save_report(rid: int, data: NoteIn, db: Session = Depends(get_db)):
    r = required_run(db, rid)
    if r.note_id:
        return {"id": r.note_id}
    if not r.report or r.version != data.expected_version:
        raise HTTPException(409, "请先读取已完成的报告")
    return persist_note(db, r)


def persist_note(db, r):
    rid = r.id
    c = create_content(
        db,
        ContentIn(
            kind="note",
            title=r.question,
            body=r.report["markdown"],
            visibility="private",
            status="draft",
            extra={"research_run_id": r.id},
        ),
        reason="research-archive",
    )
    r.note_id = c.id
    for target in set(
        db.scalars(
            select(ResearchSource.content_id).where(
                ResearchSource.run_id == rid,
                ResearchSource.id.in_(r.selected),
                ResearchSource.content_id.is_not(None),
            )
        )
    ):
        linked = db.get(Content, target)
        if linked and not linked.deleted_at:
            add_ref(db, c.id, target)
    log_event(db, rid, "report.saved", note_id=c.id)
    db.commit()
    return {"id": c.id}


def event_rows(db, rid, after):
    events = db.scalars(
        select(ResearchEvent)
        .where(ResearchEvent.run_id == rid, ResearchEvent.id > after)
        .order_by(ResearchEvent.id)
        .limit(128)
    )
    return [serialize(e) for e in events]


@router.get("/{rid}/history")
def history(rid: int, after: int = Query(0, ge=0), db: Session = Depends(get_db)):
    required_run(db, rid)
    return {"items": event_rows(db, rid, after)}


@router.get("/{rid}/events")
def stream(
    rid: int,
    request: Request,
    after: int = Query(0, ge=0),
    last_event_id: Annotated[int | None, Header(ge=0)] = None,
    db: Session = Depends(get_db),
):
    required_run(db, rid)
    cursor = last_event_id if last_event_id is not None else after
    if cursor:
        old = db.get(ResearchEvent, cursor)
        if not old or old.run_id != rid:
            raise HTTPException(409, "游标已失效，请重新读取记录")
    db.close()

    async def body():
        last = cursor
        yield "retry: 1200\n\n"
        # Bounded connections let restore drain readers and revalidate sessions on reconnect.
        for _ in range(8):
            if await request.is_disconnected():
                return
            with SessionLocal() as session:
                if not optional_admin(request, session):
                    return
                rows = event_rows(session, rid, last)
            for e in rows:
                last = e["id"]
                yield f"id: {last}\nevent: research\ndata: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"
            if len(rows) == 128:
                continue
            await asyncio.sleep(0.75)

    return StreamingResponse(body(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


class Notebook(Strict):
    version: int = Field(ge=1)
    source_ids: list[int] = Field(min_length=1, max_length=8)


@router.post("/{rid}/notebook")
def notebook(rid: int, data: Notebook, db: Session = Depends(get_db)):
    r = required_run(db, rid)
    selected = sorted(set(data.source_ids))
    if r.report.get("mode") == "notebook" and r.selected == selected and r.note_id:
        return {"id": r.note_id}
    require_draft(db, rid)
    if r.version != data.version:
        raise HTTPException(409, "资料已改变，请刷新")
    rows = db.scalars(
        select(ResearchSource)
        .where(ResearchSource.id.in_(selected), ResearchSource.run_id == rid)
        .order_by(ResearchSource.id)
    ).all()
    if len(rows) != len(data.source_ids):
        raise HTTPException(422, "来源无效或重复")
    text = [f"# {r.question}", "", *["- " + q for q in r.plan], ""]
    for s in rows:
        text.extend([f"## {s.title}", s.body, ""])
        if s.kind in ("crossref", "official", "web_snippet"):
            text.extend([s.locator, ""])
    r.report = {
        "mode": "notebook",
        "markdown": "\n".join(text),
        "sections": [],
        "findings": [],
        "gaps": [],
        "partial": False,
    }
    r.selected = selected
    return persist_note(db, r)


@router.post("/{rid}/partial")
def keep_partial(rid: int, data: NoteIn, db: Session = Depends(get_db)):
    from .research_workflow import make_report

    r = required_run(db, rid)
    if r.report:
        return read_run(rid, db)
    j = db.get(AIJob, r.job_id) if r.job_id else None
    if (
        r.version != data.expected_version
        or not j
        or j.status not in ("cancelled", "budget_exceeded", "failed", "interrupted")
    ):
        raise HTTPException(409, "当前研究仍可运行或版本已变化")
    if not j.results:
        raise HTTPException(422, "还没有已核验的研究结果")
    sources = {s.id: s for s in db.scalars(select(ResearchSource).where(ResearchSource.run_id == rid))}
    r.report = make_report(
        r,
        j.results,
        [],
        [
            *(g for batch in j.results for g in batch.get("gaps", [])),
            "研究在综合前停止；以下仅为已核查的引文摘录。",
        ],
        sources,
    )
    log_event(db, rid, "report.partial", finished_steps=len(j.results))
    db.commit()
    return read_run(rid, db)
