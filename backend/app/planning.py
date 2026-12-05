"""Goal trees, tasks, recoverable focus timers and daily reflections."""

import csv
import io
import json
import uuid
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import (
    audit,
    aware,
    descendants,
    ensure_foreign,
    get_settings,
    prevent_cycle,
    require_item,
    serialize,
)
from .db import get_db
from .models import (
    Category,
    Content,
    DailyReflection,
    LearningEvent,
    Plan,
    PracticePreset,
    StudySession,
    Task,
    utcnow,
)
from .schemas import BodyIn, OrderIn, PlanIn, PlanPatch, StudyIn, StudyPatch, TaskIn, TaskPatch

router = APIRouter(prefix="/api", tags=["plans tasks and study"], dependencies=[Depends(require_admin)])


def local_today(db):
    return utcnow().astimezone(ZoneInfo(get_settings(db)["timezone"])).date()


def plan_view(db, p):
    data = serialize(p)
    ids = descendants(db, Plan, p.id)
    tasks = db.scalars(select(Task).where(Task.plan_id.in_(ids))).all()
    total = len(tasks)
    done = sum(t.status == "done" for t in tasks)
    milestones = (p.extra or {}).get("milestones", [])
    if not isinstance(milestones, list):
        milestones = []
    milestone_done = sum(item.get("completed") is True for item in milestones if isinstance(item, dict))
    progress = (
        round(done / total * 100)
        if total
        else (
            round(milestone_done / len(milestones) * 100)
            if milestones
            else (100 if p.status == "completed" else 0)
        )
    )
    data.update(
        {
            "total_tasks": total,
            "completed_tasks": done,
            "progress": progress,
            "milestone_total": len(milestones),
            "milestone_completed": milestone_done,
        }
    )
    return data


def validate_plan_extra(db, extra):
    if not isinstance(extra, dict) or len(json.dumps(extra, ensure_ascii=False)) > 500_000:
        raise HTTPException(422, "计划扩展字段无效或过大")
    extra = dict(extra)
    if "related_content_ids" in extra:
        legacy = extra["related_content_ids"]
        if (
            not isinstance(legacy, list)
            or len(legacy) > 500
            or any(type(id) is not int or id <= 0 for id in legacy)
        ):
            raise HTTPException(422, "关联内容须为有效ID列表")
        normalized = {"question": [], "note": []}
        for id in dict.fromkeys(legacy):
            c = db.get(Content, id)
            if not c or c.deleted_at is not None:
                raise HTTPException(422, "关联内容不存在或已删除")
            if c.kind in normalized:
                normalized[c.kind].append(id)
        extra["related_content_ids"] = list(dict.fromkeys(legacy))
        for kind, ids in normalized.items():
            key = f"related_{kind}_ids"
            existing = extra.get(key, [])
            if not isinstance(existing, list) or any(type(id) is not int or id <= 0 for id in existing):
                raise HTTPException(422, "关联内容须为有效ID列表")
            if ids:
                extra[key] = list(dict.fromkeys([*existing, *ids]))
    for key, kind in (("related_question_ids", "question"), ("related_note_ids", "note")):
        ids = extra.get(key, [])
        if not isinstance(ids, list) or len(ids) > 500 or any(type(id) is not int or id <= 0 for id in ids):
            raise HTTPException(422, "关联内容须为有效ID列表")
        for id in ids:
            c = db.get(Content, id)
            if not c or c.deleted_at is not None or c.kind != kind:
                raise HTTPException(422, "关联内容不存在、已删除或类型不符")
        if key in extra:
            extra[key] = list(dict.fromkeys(ids))
    if "milestones" in extra:
        milestones = extra["milestones"]
        if isinstance(milestones, str):
            milestones = [
                {"id": uuid.uuid4().hex, "title": line.strip(), "completed": False}
                for line in milestones.splitlines()
                if line.strip()
            ]
        if not isinstance(milestones, list) or len(milestones) > 200:
            raise HTTPException(422, "里程碑最多200项")
        seen = set()
        for item in milestones:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("title"), str)
                or not item["title"].strip()
                or len(item["title"]) > 500
            ):
                raise HTTPException(422, "里程碑标题无效")
            if (
                not isinstance(item.get("id"), str)
                or not 1 <= len(item["id"]) <= 100
                or item["id"] in seen
                or type(item.get("completed", False)) is not bool
            ):
                raise HTTPException(422, "里程碑ID或完成状态无效")
            seen.add(item["id"])
        extra["milestones"] = milestones
    return extra


def check_dates(start, end):
    if start and end and start > end:
        raise HTTPException(422, "结束日期不能早于开始日期")


@router.get("/plans")
def list_plans(kind: str | None = None, status: str | None = None, db: Session = Depends(get_db)):
    stmt = select(Plan)
    if kind:
        stmt = stmt.where(Plan.kind == kind)
    if status:
        stmt = stmt.where(Plan.status == status)
    rows = db.scalars(stmt.order_by(Plan.created_at.desc())).all()
    return {"items": [plan_view(db, p) for p in rows], "total": len(rows)}


@router.post("/plans", status_code=201)
def create_plan(payload: PlanIn, db: Session = Depends(get_db)):
    prevent_cycle(db, Plan, None, payload.parent_id)
    ensure_foreign(db, Category, payload.category_id)
    values = payload.model_dump(mode="json")
    values["extra"] = validate_plan_extra(db, values["extra"])
    check_dates(values["start_date"], values["end_date"])
    p = Plan(**values)
    db.add(p)
    db.flush()
    audit(db, "plan.create", "plan", p.id)
    db.commit()
    return plan_view(db, p)


@router.get("/plans/{id}")
def get_plan(id: int, db: Session = Depends(get_db)):
    return plan_view(db, require_item(db, Plan, id))


@router.patch("/plans/{id}")
def patch_plan(id: int, payload: PlanPatch, db: Session = Depends(get_db)):
    p = require_item(db, Plan, id)
    values = payload.model_dump(exclude_unset=True, mode="json")
    if "parent_id" in values:
        prevent_cycle(db, Plan, id, values["parent_id"])
    if "category_id" in values:
        ensure_foreign(db, Category, values["category_id"])
    if "extra" in values:
        values["extra"] = validate_plan_extra(db, values["extra"])
    check_dates(values.get("start_date", p.start_date), values.get("end_date", p.end_date))
    for k, v in values.items():
        setattr(p, k, v)
    audit(db, "plan.update", "plan", id)
    db.commit()
    return plan_view(db, p)


@router.delete("/plans/{id}")
def delete_plan(id: int, db: Session = Depends(get_db)):
    p = require_item(db, Plan, id)
    for child in db.scalars(select(Plan).where(Plan.parent_id == id)):
        child.parent_id = p.parent_id
    for task in db.scalars(select(Task).where(Task.plan_id == id)):
        task.plan_id = p.parent_id
    db.flush()
    audit(db, "plan.delete", "plan", id)
    db.delete(p)
    db.commit()
    return {"ok": True}


def task_views(db, tasks):
    if not tasks:
        return []
    elapsed = dict(
        db.execute(
            select(StudySession.task_id, func.sum(StudySession.elapsed_seconds))
            .where(StudySession.task_id.in_([t.id for t in tasks]), StudySession.status == "ended")
            .group_by(StudySession.task_id)
        ).all()
    )
    plan_ids = {t.plan_id for t in tasks if t.plan_id is not None}
    titles = (
        dict(db.execute(select(Plan.id, Plan.title).where(Plan.id.in_(plan_ids))).all()) if plan_ids else {}
    )
    return [
        {
            **serialize(t),
            "actual_minutes": round(elapsed.get(t.id, 0) / 60, 1),
            "plan_title": titles.get(t.plan_id),
        }
        for t in tasks
    ]


def task_view(db, t):
    return task_views(db, [t])[0]


def check_task_refs(db, values, id=None):
    for field, model in [
        ("preset_id", PracticePreset),
        ("plan_id", Plan),
        ("category_id", Category),
        ("content_id", Content),
    ]:
        if field in values:
            ensure_foreign(db, model, values[field])
    if "parent_id" in values:
        prevent_cycle(db, Task, id, values["parent_id"])


def complete_task(db, t):
    t.completed_at = utcnow()
    db.add(
        LearningEvent(kind="task_completed", task_id=t.id, category_id=t.category_id, data={"title": t.title})
    )
    if t.recurrence:
        existing = db.scalar(select(Task).where(Task.repeat_from_id == t.id))
        if not existing:
            base = date.fromisoformat(t.due_date) if t.due_date else local_today(db)
            next_date = base + timedelta(days=1 if t.recurrence == "daily" else 7)
            values = {
                k: getattr(t, k)
                for k in (
                    "title",
                    "body",
                    "plan_id",
                    "parent_id",
                    "content_id",
                    "category_id",
                    "priority",
                    "estimated_minutes",
                    "preset_id",
                    "recurrence",
                    "sort_order",
                )
            }
            db.add(Task(**values, due_date=next_date.isoformat(), status="todo", repeat_from_id=t.id))


@router.get("/tasks")
def list_tasks(
    status: str | None = None,
    plan_id: int | None = None,
    scope: str = "all",
    start: date | None = None,
    end: date | None = None,
    q: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(Task)
    check_dates(start, end)
    if start is not None:
        stmt = stmt.where(Task.due_date >= start.isoformat())
    if end is not None:
        stmt = stmt.where(Task.due_date <= end.isoformat())
    today = local_today(db).isoformat()
    if status:
        stmt = stmt.where(Task.status == status)
    if plan_id is not None:
        stmt = stmt.where(Task.plan_id.in_(descendants(db, Plan, plan_id)))
    if scope == "today":
        stmt = stmt.where((Task.due_date == today) | (Task.due_date.is_(None)), Task.status != "done")
    elif scope == "overdue":
        stmt = stmt.where(Task.due_date < today, Task.status != "done")
    elif scope == "upcoming":
        stmt = stmt.where(Task.due_date > today, Task.status != "done")
    if q:
        stmt = stmt.where(Task.title.contains(q, autoescape=True))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(
        stmt.order_by(Task.sort_order, Task.due_date, Task.id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {"items": task_views(db, rows), "total": total}


@router.post("/tasks", status_code=201)
def create_task(payload: TaskIn, db: Session = Depends(get_db)):
    values = payload.model_dump(mode="json")
    check_task_refs(db, values)
    t = Task(**values)
    db.add(t)
    db.flush()
    if t.status == "done":
        complete_task(db, t)
    audit(db, "task.create", "task", t.id)
    db.commit()
    return task_view(db, t)


@router.post("/tasks/reorder")
def reorder_tasks(payload: OrderIn, db: Session = Depends(get_db)):
    for index, id in enumerate(payload.ids):
        require_item(db, Task, id).sort_order = index
    audit(db, "task.reorder", "task", details={"ids": payload.ids})
    db.commit()
    return {"ok": True}


@router.get("/tasks/{id}")
def get_task(id: int, db: Session = Depends(get_db)):
    return task_view(db, require_item(db, Task, id))


@router.patch("/tasks/{id}")
def patch_task(id: int, payload: TaskPatch, db: Session = Depends(get_db)):
    t = require_item(db, Task, id)
    values = payload.model_dump(exclude_unset=True, mode="json")
    check_task_refs(db, values, id)
    before = t.status
    for k, v in values.items():
        setattr(t, k, v)
    if before != "done" and t.status == "done":
        complete_task(db, t)
    elif before == "done" and t.status != "done":
        t.completed_at = None
        db.add(LearningEvent(kind="task_reopened", task_id=t.id, category_id=t.category_id))
    audit(db, "task.update", "task", id, {"status": t.status})
    db.commit()
    return task_view(db, t)


@router.delete("/tasks/{id}")
def delete_task(id: int, db: Session = Depends(get_db)):
    t = require_item(db, Task, id)
    for child in db.scalars(select(Task).where(Task.parent_id == id)):
        child.parent_id = t.parent_id
    db.flush()
    db.delete(t)
    audit(db, "task.delete", "task", id)
    db.commit()
    return {"ok": True}


def effective_segments(s, now=None):
    segments = list(s.segments or [])
    if s.status == "running" and s.last_resumed_at:
        start = aware(s.last_resumed_at)
        now = now or utcnow()
        seconds = max(0, min(int((now - start).total_seconds()), 28800 - s.elapsed_seconds))
        if seconds > 0:
            segments.append(
                {
                    "start": start.isoformat(),
                    "end": (start + timedelta(seconds=seconds)).isoformat(),
                    "seconds": seconds,
                }
            )
    return segments


def study_view(s):
    result = serialize(s)
    result["current_seconds"] = sum(segment["seconds"] for segment in effective_segments(s))
    result["capped"] = result["current_seconds"] >= 28800
    return result


def accrue_session(s):
    segments = effective_segments(s)
    s.segments = segments
    s.elapsed_seconds = sum(x["seconds"] for x in segments)
    s.last_resumed_at = None


@router.get("/study")
def list_study(
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(StudySession)
        .order_by(StudySession.started_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [study_view(s) for s in rows],
        "total": db.scalar(select(func.count()).select_from(StudySession)),
    }


@router.get("/study/active")
def active_study(db: Session = Depends(get_db)):
    s = db.scalar(select(StudySession).where(StudySession.status.in_(["running", "paused"])))
    if s and study_view(s)["capped"] and s.status == "running":
        accrue_session(s)
        s.status = "paused"
        db.commit()
    return study_view(s) if s else None


@router.post("/study/start", status_code=201)
def start_study(payload: StudyIn, db: Session = Depends(get_db)):
    active = db.scalar(select(StudySession).where(StudySession.status.in_(["running", "paused"])))
    if active:
        raise HTTPException(409, {"message": "已有未结束的专注会话", "session": study_view(active)})
    for key, model in [("category_id", Category), ("task_id", Task), ("content_id", Content)]:
        ensure_foreign(db, model, getattr(payload, key))
    s = StudySession(**payload.model_dump())
    db.add(s)
    db.flush()
    audit(db, "study.start", "study", s.id)
    db.commit()
    return study_view(s)


@router.get("/study/reflections")
def reflections(start: str | None = None, end: str | None = None, db: Session = Depends(get_db)):
    stmt = select(DailyReflection)
    if start:
        stmt = stmt.where(DailyReflection.date >= start)
    if end:
        stmt = stmt.where(DailyReflection.date <= end)
    rows = db.scalars(stmt.order_by(DailyReflection.date.desc())).all()
    return {"items": [serialize(x) for x in rows], "total": len(rows)}


@router.put("/study/reflections/{day}")
def save_reflection(day: date, payload: BodyIn, db: Session = Depends(get_db)):
    key = day.isoformat()
    r = db.get(DailyReflection, key)
    if not r:
        r = DailyReflection(date=key)
        db.add(r)
    r.body = payload.body
    audit(db, "study.reflection", "reflection", key)
    db.commit()
    return serialize(r)


@router.get("/study/export")
def export_study(db: Session = Depends(get_db)):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "title", "started_at", "ended_at", "seconds", "category_id", "task_id", "note"])
    for s in db.scalars(select(StudySession).order_by(StudySession.started_at)):

        def safe(value):
            value = str(value or "")
            return "'" + value if value.startswith(("=", "+", "-", "@")) else value

        writer.writerow(
            [
                s.id,
                safe(s.title),
                aware(s.started_at).isoformat(),
                aware(s.ended_at).isoformat() if s.ended_at else "",
                s.elapsed_seconds,
                s.category_id,
                s.task_id,
                safe(s.note),
            ]
        )
    return Response(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="study-records.csv"'},
    )


@router.post("/study/{id}/pause")
def pause_study(id: int, db: Session = Depends(get_db)):
    s = require_item(db, StudySession, id)
    if s.status == "ended":
        raise HTTPException(409, "学习会话已结束")
    if s.status == "running":
        accrue_session(s)
        s.status = "paused"
        db.commit()
    return study_view(s)


@router.post("/study/{id}/resume")
def resume_study(id: int, db: Session = Depends(get_db)):
    s = require_item(db, StudySession, id)
    if s.status == "ended" or s.elapsed_seconds >= 28800:
        raise HTTPException(409, "请结束此会话并开始新的学习")
    if s.status == "paused":
        s.status = "running"
        s.last_resumed_at = utcnow()
        db.commit()
    return study_view(s)


@router.post("/study/{id}/stop")
def stop_study(id: int, db: Session = Depends(get_db)):
    s = require_item(db, StudySession, id)
    if s.status != "ended":
        accrue_session(s)
        s.status = "ended"
        s.ended_at = utcnow()
        db.add(
            LearningEvent(
                kind="study",
                category_id=s.category_id,
                content_id=s.content_id,
                task_id=s.task_id,
                duration_seconds=s.elapsed_seconds,
                data={"study_id": s.id},
            )
        )
        audit(db, "study.stop", "study", id, {"seconds": s.elapsed_seconds})
        db.commit()
    return study_view(s)


@router.patch("/study/{id}")
def correct_study(id: int, payload: StudyPatch, db: Session = Depends(get_db)):
    s = require_item(db, StudySession, id)
    if s.status != "ended":
        raise HTTPException(409, "请先结束计时，再修正学习记录")
    if payload.started_at is not None:
        started = aware(payload.started_at)
        if started > utcnow():
            raise HTTPException(422, "学习开始时间不能在未来")
        s.started_at = started
    if payload.elapsed_seconds is not None:
        s.elapsed_seconds = payload.elapsed_seconds
    if payload.elapsed_seconds is not None or payload.started_at is not None:
        start = aware(s.started_at)
        end = start + timedelta(seconds=s.elapsed_seconds)
        if end > utcnow():
            raise HTTPException(422, "学习结束时间不能在未来")
        s.segments = [{"start": start.isoformat(), "end": end.isoformat(), "seconds": s.elapsed_seconds}]
        s.ended_at = end
        for event in db.scalars(select(LearningEvent).where(LearningEvent.kind == "study")):
            if event.data.get("study_id") == id:
                event.duration_seconds = s.elapsed_seconds
                event.created_at = end
    if payload.title is not None:
        s.title = payload.title
    if payload.note is not None:
        s.note = payload.note
    audit(db, "study.correct", "study", id, {"seconds": s.elapsed_seconds})
    db.commit()
    return study_view(s)
