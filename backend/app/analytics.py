"""Database-derived statistics with explicit units and timezone-aware boundaries."""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import aware, get_settings, serialize
from .db import get_db
from .models import (
    Attachment,
    Category,
    Content,
    ImportJob,
    LearningEvent,
    PersonalState,
    Plan,
    ReviewCard,
    ReviewLog,
    StudySession,
    Task,
    utcnow,
)
from .planning import effective_segments, plan_view, task_views
from .research_models import ResearchRun
from .reviews import reviewable_content

router = APIRouter(prefix="/api/analytics", tags=["analytics"], dependencies=[Depends(require_admin)])


class ResumeItem(BaseModel):
    id: int
    title: str


class Workbench(BaseModel):
    review_import: ResumeItem | None
    recent_note: ResumeItem | None
    recent_research: ResumeItem | None


@router.get("/workbench", response_model=Workbench)
def workbench(db: Session = Depends(get_db)):
    # Select only list fields: a scanned book or a report can contain megabytes of evidence.
    pending = (
        select(ImportJob.id, Attachment.name.label("title"))
        .join(Attachment, ImportJob.attachment_id == Attachment.id)
        .where(ImportJob.status == "ready")
        .order_by(ImportJob.updated_at.desc(), ImportJob.id.desc())
    )
    notes = (
        select(Content.id, Content.title)
        .where(Content.kind == "note", Content.deleted_at.is_(None), Content.status != "archived")
        .order_by(Content.updated_at.desc(), Content.id.desc())
    )
    research = select(ResearchRun.id, ResearchRun.question.label("title")).order_by(
        ResearchRun.updated_at.desc(), ResearchRun.id.desc()
    )
    return {
        key: db.execute(query.limit(1)).mappings().first()
        for key, query in (("review_import", pending), ("recent_note", notes), ("recent_research", research))
    }


def study_days(db, start, end, tz, now, category_ids=None):
    lower = datetime.combine(start, time.min, tzinfo=tz).astimezone(UTC)
    upper = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    stmt = select(StudySession).where(
        StudySession.started_at < upper,
        StudySession.ended_at.is_(None) | (StudySession.ended_at >= lower),
    )
    if category_ids is not None:
        stmt = stmt.where(StudySession.category_id.in_(category_ids))
    days = defaultdict(lambda: {"seconds": 0, "study_sessions": 0})
    by_category = defaultdict(int)
    for session in db.scalars(stmt):
        started = aware(session.started_at)
        if lower <= started < upper:
            days[started.astimezone(tz).date().isoformat()]["study_sessions"] += 1
        for segment in effective_segments(session, now):
            segment_start = aware(datetime.fromisoformat(segment["start"])).astimezone(UTC)
            cursor = max(lower, segment_start)
            stop = min(upper, aware(datetime.fromisoformat(segment["end"])).astimezone(UTC))
            while cursor < stop:
                day = cursor.astimezone(tz).date()
                midnight = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
                boundary = min(stop, midnight)
                # Cumulative rounding preserves whole elapsed seconds across a fractional local midnight.
                seconds = int((boundary - segment_start).total_seconds()) - int(
                    (cursor - segment_start).total_seconds()
                )
                days[day.isoformat()]["seconds"] += seconds
                by_category[session.category_id] += seconds
                cursor = boundary
    return days, by_category


@router.get("/study-days")
def calendar_activity(start: date, end: date, db: Session = Depends(get_db)):
    if not 0 <= (end - start).days < 62 or end == date.max:
        raise HTTPException(422, "日期范围应为 1 至 62 天")
    dates, _ = study_days(db, start, end, ZoneInfo(get_settings(db)["timezone"]), utcnow())
    return dates


def analytics_data(db, days=365, category_id=None):
    tz = ZoneInfo(get_settings(db)["timezone"])
    now = utcnow()
    today = now.astimezone(tz).date()
    start = today - timedelta(days=days - 1)
    lower = datetime.combine(start, time.min, tzinfo=tz)
    per_day = {}
    for offset in range(days):
        d = (start + timedelta(days=offset)).isoformat()
        per_day[d] = {
            "date": d,
            "count": 0,
            "seconds": 0,
            "reviews": 0,
            "questions": 0,
            "tasks": 0,
            "wrong": 0,
            "study_sessions": 0,
        }
    contents = db.scalars(select(Content).where(Content.deleted_at.is_(None))).all()
    if category_id is not None:
        from .common import descendants

        category_ids = descendants(db, Category, category_id)
        contents = [c for c in contents if c.category_id in category_ids]
    else:
        category_ids = None
    by_id = {c.id: c for c in contents}
    content_ids = by_id.keys()
    categories = db.scalars(select(Category).order_by(Category.sort_order, Category.id)).all()
    category_stats = {
        c.id: {
            "id": c.id,
            "name": c.name,
            "parent_id": c.parent_id,
            "total": 0,
            "mastered": 0,
            "seconds": 0,
            "reviews": 0,
        }
        for c in categories
    }
    states = {s.content_id: s for s in db.scalars(select(PersonalState))}
    mastery = [{"name": name, "value": 0} for name in ("未学习", "回答困难", "基本掌握", "熟练掌握")]
    questions = [c for c in contents if c.kind == "question"]
    for c in questions:
        state = states.get(c.id)
        level = state.mastery if state else 0
        mastery[level]["value"] += 1
        if c.category_id in category_stats:
            category_stats[c.category_id]["total"] += 1
            if level >= 2:
                category_stats[c.category_id]["mastered"] += 1
    activity, seconds_by_category = study_days(db, start, today, tz, now, category_ids)
    for day, counts in activity.items():
        per_day[day].update(counts)
    for cid, seconds in seconds_by_category.items():
        if cid in category_stats:
            category_stats[cid]["seconds"] = seconds
    events = db.scalars(
        select(LearningEvent)
        .where(LearningEvent.created_at >= lower)
        .order_by(LearningEvent.created_at.desc())
    ).all()
    if category_ids is not None:
        events = [e for e in events if e.category_id in category_ids]
    for e in events:
        key = aware(e.created_at).astimezone(tz).date().isoformat()
        if key in per_day:
            per_day[key]["count"] += 1
    logs = db.scalars(select(ReviewLog).where(ReviewLog.created_at >= lower)).all()
    if category_ids is not None:
        logs = [log for log in logs if log.content_id in content_ids]
    today_reviewed = set()
    latest_review = {}
    difficult_counts = defaultdict(int)
    for log in logs:
        key = aware(log.created_at).astimezone(tz).date().isoformat()
        if key in per_day:
            per_day[key]["reviews"] += 1
            if log.rating <= 2:
                per_day[key]["wrong"] += 1
        c = db.get(Content, log.content_id) if log.content_id else None
        if c and c.kind == "question" and c.deleted_at is None and c.status != "archived" and key in per_day:
            if log.rating <= 2:
                difficult_counts[c.id] += 1
            last = latest_review.get(c.id)
            if last is None or (log.created_at, log.id) > (last.created_at, last.id):
                latest_review[c.id] = log
        if c and c.category_id in category_stats:
            category_stats[c.category_id]["reviews"] += 1
        if key == today.isoformat() and log.content_id is not None:
            today_reviewed.add(log.content_id)
    for c in contents:
        key = aware(c.created_at).astimezone(tz).date().isoformat()
        if key in per_day and c.kind == "question":
            per_day[key]["questions"] += 1
    tasks = db.scalars(select(Task)).all()
    if category_ids is not None:
        tasks = [t for t in tasks if t.category_id in category_ids]
    for t in tasks:
        if t.completed_at and t.status == "done":
            key = aware(t.completed_at).astimezone(tz).date().isoformat()
            if key in per_day:
                per_day[key]["tasks"] += 1
    all_cards = db.scalars(select(ReviewCard).join(Content).where(*reviewable_content())).all()
    reviewed_content_ids = {card.content_id for card in all_cards}
    cards = [card for card in all_cards if not card.suspended and card.content_id in content_ids]
    due_cards = [c for c in cards if aware(c.due) <= now]
    overdue = [c for c in due_cards if aware(c.due).astimezone(tz).date() < today]
    due_ids = {c.content_id for c in due_cards}
    active_dates = {k for k, v in per_day.items() if v["count"] or v["seconds"]}
    cursor = today if today.isoformat() in active_dates else today - timedelta(days=1)
    streak = 0
    while cursor.isoformat() in active_dates:
        streak += 1
        cursor -= timedelta(days=1)
    weekly = defaultdict(lambda: {"seconds": 0, "reviews": 0, "tasks": 0})
    monthly = defaultdict(lambda: {"seconds": 0, "reviews": 0, "tasks": 0})
    for d in per_day.values():
        parsed = datetime.fromisoformat(d["date"]).date()
        week = (parsed - timedelta(days=parsed.weekday())).isoformat()
        for k in ("seconds", "reviews", "tasks"):
            weekly[week][k] += d[k]
            monthly[d["date"][:7]][k] += d[k]
    week_start = today - timedelta(days=today.weekday())
    summary = {
        "questions": len(questions),
        "notes": sum(c.kind == "note" for c in contents),
        "articles": sum(c.kind == "article" for c in contents),
        "projects": sum(c.kind == "project" for c in contents),
        "algorithms": sum(c.kind == "algorithm" for c in contents),
        "interviews": sum(c.kind == "interview" for c in contents),
        "mastered": sum(states[c.id].mastery >= 2 for c in questions if c.id in states),
        "favorites": sum(states[c.id].favorite for c in contents if c.id in states),
        "wrong": sum(states[c.id].wrong for c in questions if c.id in states),
        "due": len(due_cards),
        "overdue": len(overdue),
        "new_questions": sum(c.status != "archived" and c.id not in reviewed_content_ids for c in questions),
        "tasks_done": sum(t.status == "done" for t in tasks),
        "tasks_total": len(tasks),
        "today_seconds": per_day[today.isoformat()]["seconds"],
        "week_seconds": sum(d["seconds"] for d in per_day.values() if d["date"] >= week_start.isoformat()),
        "total_seconds": sum(d["seconds"] for d in per_day.values()),
        "streak": streak,
        "review_count": len(logs),
        "unique_reviewed": len({log.content_id for log in logs if log.content_id is not None}),
        "practice_count": sum(e.kind == "practice" for e in events),
        "learning_events": len(events),
        "today_reviews": len(today_reviewed),
    }
    goal_rows = db.scalars(select(Plan).where(Plan.status == "active").order_by(Plan.created_at.desc())).all()
    if category_ids is not None:
        goal_rows = [p for p in goal_rows if p.category_id in category_ids]
    return {
        "summary": summary,
        "heatmap": list(per_day.values()),
        "trend": list(per_day.values()),
        "weekly": [{"date": k, **v} for k, v in sorted(weekly.items())],
        "monthly": [{"date": k, **v} for k, v in sorted(monthly.items())],
        "categories": [v for v in category_stats.values() if category_ids is None or v["id"] in category_ids],
        "mastery": mastery,
        "goals": [plan_view(db, p) for p in goal_rows],
        "recent": [serialize(e) for e in events[:20]],
        "tasks": task_views(
            db,
            [t for t in tasks if t.status != "done" and (not t.due_date or t.due_date <= today.isoformat())][
                :20
            ],
        ),
        "focus_questions": [
            {
                "id": log.content_id,
                "title": by_id[log.content_id].title,
                "log_id": log.id,
                "rating": log.rating,
                "created_at": log.created_at,
                "difficult_count": difficult_counts[log.content_id],
            }
            for log in sorted(
                (row for row in latest_review.values() if row.rating <= 2),
                key=lambda row: (difficult_counts[row.content_id], row.created_at, row.id),
                reverse=True,
            )[:5]
        ],
        "review_completion": {
            "done": len(today_reviewed),
            "due": len(due_ids),
            "ratio": round(len(today_reviewed) / len(today_reviewed | due_ids), 3)
            if today_reviewed | due_ids
            else 0,
        },
        "task_completion": {
            "done": summary["tasks_done"],
            "total": len(tasks),
            "ratio": round(summary["tasks_done"] / len(tasks), 3) if tasks else 0,
        },
        "timezone": str(tz),
        "range": {"start": start.isoformat(), "end": today.isoformat()},
        "definitions": {
            "seconds": "专注计时区间按配置时区跨日切分；不重复计入答题用时",
            "reviews": "每次已提交的FSRS评价",
            "unique_reviewed": "时间范围内独立题目数量",
            "mastery": "最近一次人工自评映射0到3，与FSRS状态分离",
            "wrong": "当前错题标记；趋势wrong是当日困难/忘记评价次数",
            "review_completion": "今日已评独立题目 / 今日已评与当前到期题目的并集",
            "count": "真实学习事件条数",
        },
    }


@router.get("")
def analytics(
    days: int = Query(365, ge=1, le=730), category_id: int | None = None, db: Session = Depends(get_db)
):
    return analytics_data(db, days, category_id)
