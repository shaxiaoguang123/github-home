"""Private calendar. Count a document once per local day regardless of saves."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .analytics import study_days
from .auth import require_admin
from .common import aware, get_settings
from .db import get_db
from .models import Content, ContentRevision, ImportJob, PracticeSession, ReviewLog, Task, utcnow

router = APIRouter(prefix="/api/v3", dependencies=[Depends(require_admin)])


@router.get("/overview")
def overview(year: int | None = Query(None, ge=1900, le=9998), db: Session = Depends(get_db)):
    tz = ZoneInfo(get_settings(db)["timezone"])
    now = utcnow()
    today = now.astimezone(tz).date()
    monday = today - timedelta(days=today.weekday())
    start, end = (date(year, 1, 1), date(year, 12, 31)) if year else (today - timedelta(days=364), today)

    def midnight(day):
        return datetime.combine(day, time.min, tz)

    lo, hi = midnight(start), midnight(end + timedelta(days=1))

    def day_of(t):
        return aware(t).astimezone(tz).date().isoformat()

    days = defaultdict(lambda: dict(notes=0, reviews=0, tasks=0, seconds=0))
    notes = (Content.deleted_at.is_(None), Content.kind.in_(["note", "algorithm", "interview"]))
    edits = set()
    for table, key in [(Content, Content.id), (ContentRevision, ContentRevision.content_id)]:
        stmt = select(key, table.created_at)
        if table is ContentRevision:
            stmt = stmt.join(Content, Content.id == key)
        for ident, stamp in db.execute(stmt.where(*notes, table.created_at >= lo, table.created_at < hi)):
            edits.add((ident, day_of(stamp)))
    for _, day in edits:
        days[day]["notes"] += 1
    for column, name, conditions in [
        (ReviewLog.created_at, "reviews", ()),
        (Task.completed_at, "tasks", (Task.status == "done",)),
    ]:
        for stamp in db.scalars(select(column).where(*conditions, column >= lo, column < hi)):
            days[day_of(stamp)][name] += 1
    focus, _ = study_days(db, start, end, tz, now)
    for day, row in focus.items():
        days[day]["seconds"] = row["seconds"]
    week, _ = study_days(db, monday, today, tz, now)

    def count(*conditions):
        return db.scalar(select(func.count()).where(*conditions))

    tasks = db.execute(
        select(Task.id, Task.title)
        .where(Task.status != "done", Task.due_date <= today.isoformat())
        .order_by(Task.due_date, Task.id)
        .limit(6)
    )
    note = (
        db.execute(
            select(Content.id, Content.title)
            .where(*notes, Content.status != "archived")
            .order_by(Content.updated_at.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    practice = db.scalar(
        select(PracticeSession.id)
        .where(PracticeSession.status.in_(["active", "paused"]))
        .order_by(PracticeSession.updated_at.desc())
        .limit(1)
    )
    return dict(
        today=today,
        start=start,
        end=end,
        days=dict(days),
        notes=count(*notes),
        questions=count(Content.kind == "question", Content.deleted_at.is_(None)),
        reviews=count(ReviewLog.created_at >= midnight(today), ReviewLog.created_at <= now),
        seconds=sum(r["seconds"] for r in week.values()),
        tasks=list(tasks.mappings()),
        note=note,
        practice=practice,
        pending=count(ImportJob.status == "ready"),
    )


@router.get("/activity")
def activity(day: date, db: Session = Depends(get_db)):
    if not 1900 <= day.year <= 9998:
        from fastapi import HTTPException

        raise HTTPException(422, "日期超出范围")
    tz = ZoneInfo(get_settings(db)["timezone"])
    lo = datetime.combine(day, time.min, tz)
    hi = datetime.combine(day + timedelta(days=1), time.min, tz)
    edited = select(ContentRevision.content_id).where(
        ContentRevision.created_at >= lo, ContentRevision.created_at < hi
    )
    notes = db.execute(
        select(Content.id, Content.title)
        .where(
            Content.kind.in_(["note", "algorithm", "interview"]),
            Content.deleted_at.is_(None),
            Content.id.in_(edited) | ((Content.created_at >= lo) & (Content.created_at < hi)),
        )
        .order_by(Content.title)
    )
    reviews = db.execute(
        select(Content.id, Content.title, ReviewLog.rating)
        .outerjoin(Content, Content.id == ReviewLog.content_id)
        .where(ReviewLog.created_at >= lo, ReviewLog.created_at < hi)
        .order_by(ReviewLog.created_at.desc())
    )
    tasks = db.execute(
        select(Task.id, Task.title).where(
            Task.status == "done", Task.completed_at >= lo, Task.completed_at < hi
        )
    )
    return dict(notes=list(notes.mappings()), reviews=list(reviews.mappings()), tasks=list(tasks.mappings()))
