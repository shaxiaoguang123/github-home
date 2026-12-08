"""FSRS 6 scheduling and resumable, idempotent active-recall practice."""

import random
from datetime import datetime, time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fsrs import Card, Rating, Scheduler
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import audit, descendants, get_settings, require_item, serialize
from .content import content_view
from .db import get_db
from .models import (
    Category,
    Content,
    LearningEvent,
    PersonalState,
    PracticeAnswer,
    PracticePreset,
    PracticeSession,
    ReviewCard,
    ReviewLog,
    utcnow,
)
from .schemas import AnswerIn, PracticeIn, PracticePatch, PracticeTimeIn, PresetIn, ReviewIn, ReviewPatch

router = APIRouter(prefix="/api", tags=["learning and review"], dependencies=[Depends(require_admin)])


def reviewable_content():
    return (
        Content.kind.in_(("question", "algorithm")),
        Content.deleted_at.is_(None),
        Content.status != "archived",
    )


def review_view(db, c):
    data = content_view(db, c)
    card = db.get(ReviewCard, c.id)
    data["card"] = card.card if card else None
    data["review_count"] = card.review_count if card else 0
    data["lapse_count"] = card.lapse_count if card else 0
    return data


def apply_review(db, c, payload, practice_id=None):
    if c.kind not in ("question", "algorithm") or c.deleted_at:
        raise HTTPException(422, "仅能复习未删除的题目或算法笔记")
    # A new card has no scheduler row to lock. Acquire the parent row before reading
    # either the idempotency key or FSRS state, preserving its editorial timestamp.
    locked = db.execute(
        update(Content)
        .where(Content.id == c.id, Content.deleted_at.is_(None))
        .values(updated_at=Content.updated_at)
        .execution_options(synchronize_session=False)
    )
    if not locked.rowcount:
        raise HTTPException(422, "仅能复习未删除的题目或算法笔记")
    if payload.request_id:
        existing = db.scalar(select(ReviewLog).where(ReviewLog.request_id == payload.request_id))
        if existing:
            if (existing.content_id, existing.rating, existing.answer, existing.duration_seconds) != (
                c.id,
                payload.rating,
                payload.answer,
                payload.duration_seconds,
            ):
                raise HTTPException(409, "请求编号已用于不同的复习提交")
            state = db.get(PersonalState, c.id)
            record = db.get(ReviewCard, c.id)
            return {
                "content_id": c.id,
                "due": serialize(existing)["due_after"],
                "mastery": state.mastery if state else 0,
                "wrong": state.wrong if state else False,
                "card": record.card if record else None,
                "duplicate": True,
            }
    settings = get_settings(db)
    scheduler = Scheduler(desired_retention=settings["review_retention"], enable_fuzzing=False)
    record = db.get(ReviewCard, c.id)
    card = Card.from_dict(record.card) if record else Card(card_id=c.id)
    before = record.due if record else None
    updated, log = scheduler.review_card(
        card,
        Rating(payload.rating),
        review_datetime=utcnow(),
        review_duration=payload.duration_seconds * 1000,
    )
    if record is None:
        record = ReviewCard(content_id=c.id, card={}, due=updated.due, review_count=0, lapse_count=0)
        db.add(record)
    record.card = updated.to_dict()
    record.due = updated.due
    record.review_count += 1
    if payload.rating == 1:
        record.lapse_count += 1
    state = db.get(PersonalState, c.id)
    if state is None:
        state = PersonalState(content_id=c.id)
        db.add(state)
    # Human self-assessment is separate from FSRS stability and difficulty.
    state.mastery = payload.rating - 1
    state.wrong = payload.rating <= 2
    params = {
        "algorithm": "FSRS-6",
        "desired_retention": settings["review_retention"],
        "parameters": list(scheduler.parameters),
        "enable_fuzzing": False,
    }
    db.add(
        ReviewLog(
            content_id=c.id,
            rating=payload.rating,
            duration_seconds=payload.duration_seconds,
            answer=payload.answer,
            due_before=before,
            due_after=updated.due,
            algorithm_log=log.to_dict(),
            parameters=params,
            request_id=payload.request_id,
        )
    )
    db.add(
        LearningEvent(
            kind="practice" if practice_id else "review",
            content_id=c.id,
            category_id=c.category_id,
            duration_seconds=payload.duration_seconds,
            data={"rating": payload.rating, "practice_id": practice_id},
        )
    )
    audit(db, "review.rate", "content", c.id, {"rating": payload.rating, "due": updated.due.isoformat()})
    db.flush()
    return {
        "content_id": c.id,
        "due": updated.due.isoformat(),
        "mastery": state.mastery,
        "wrong": state.wrong,
        "card": record.card,
        "duplicate": False,
    }


@router.get("/reviews")
def reviews(
    scope: str = "due",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    category_id: int | None = None,
    db: Session = Depends(get_db),
):
    stmt = (
        select(Content)
        .outerjoin(ReviewCard, Content.id == ReviewCard.content_id)
        .where(*reviewable_content())
    )
    if scope == "suspended":
        stmt = stmt.where(ReviewCard.suspended.is_(True))
    elif scope != "all":
        stmt = stmt.where((ReviewCard.suspended.is_(False)) | (ReviewCard.content_id.is_(None)))
    if category_id is not None:
        stmt = stmt.where(Content.category_id.in_(descendants(db, Category, category_id)))
    if scope == "new":
        stmt = stmt.where(ReviewCard.content_id.is_(None))
    elif scope == "overdue":
        tz = ZoneInfo(get_settings(db)["timezone"])
        midnight = datetime.combine(utcnow().astimezone(tz).date(), time.min, tzinfo=tz)
        stmt = stmt.where(ReviewCard.due < midnight)
    elif scope == "due":
        stmt = stmt.where(ReviewCard.due <= utcnow())
    elif scope == "difficult":
        stmt = stmt.where(ReviewCard.lapse_count > 0)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    limit = min(page_size, get_settings(db)["review_daily_limit"]) if scope == "due" else page_size
    rows = db.scalars(
        stmt.order_by(ReviewCard.due.asc(), Content.id).offset((page - 1) * limit).limit(limit)
    ).all()
    return {"items": [review_view(db, c) for c in rows], "total": total}


@router.get("/reviews/{id}/history")
def review_history(id: int, db: Session = Depends(get_db)):
    require_item(db, Content, id)
    rows = db.scalars(select(ReviewLog).where(ReviewLog.content_id == id).order_by(ReviewLog.id.desc())).all()
    return {"items": [serialize(r) for r in rows], "total": len(rows)}


@router.post("/reviews/{id}")
def rate_review(id: int, payload: ReviewIn, db: Session = Depends(get_db)):
    result = apply_review(db, require_item(db, Content, id), payload)
    db.commit()
    return result


@router.patch("/reviews/{id}")
def patch_review(id: int, payload: ReviewPatch, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    if c.kind not in ("question", "algorithm"):
        raise HTTPException(422, "内容不是可复习题目")
    record = db.get(ReviewCard, id)
    if not record:
        card = Card(card_id=id)
        record = ReviewCard(content_id=id, card=card.to_dict(), due=card.due, review_count=0, lapse_count=0)
        db.add(record)
    if payload.reset:
        if not payload.confirm:
            raise HTTPException(409, "重置复习状态需要确认")
        card = Card(card_id=id)
        record.card = card.to_dict()
        record.due = card.due
        record.review_count = 0
        record.lapse_count = 0
        state = db.get(PersonalState, id)
        if state:
            state.mastery = 0
    if payload.suspended is not None:
        record.suspended = payload.suspended
    if payload.due is not None:
        from .common import aware

        record.due = aware(payload.due)
        data = dict(record.card)
        data["due"] = record.due.isoformat()
        record.card = data
    audit(db, "review.settings", "content", id, {"reset": payload.reset, "suspended": payload.suspended})
    db.commit()
    return review_view(db, c)


def practice_view(db, session):
    data = serialize(session)
    questions = []
    missing = []
    for id in session.question_ids:
        c = db.get(Content, id)
        if c and c.deleted_at is None:
            questions.append(content_view(db, c))
        else:
            missing.append(id)
    data["questions"] = questions
    data["missing_ids"] = missing
    answers = db.scalars(select(PracticeAnswer).where(PracticeAnswer.session_id == session.id)).all()
    data["answers"] = [serialize(a) for a in answers]
    data["completed_count"] = sum(
        a.rating is not None and a.content_id in session.question_ids for a in answers
    )
    data["historical_completed_count"] = sum(a.rating is not None for a in answers)
    return data


@router.get("/v3/practice/presets")
def presets(db: Session = Depends(get_db)):
    return [serialize(p) for p in db.scalars(select(PracticePreset).order_by(PracticePreset.name))]


@router.post("/v3/practice/presets")
def save_preset(data: PresetIn, db: Session = Depends(get_db)):
    name = data.name.strip()
    if not name:
        raise HTTPException(422, "请输入方案名称")
    if db.scalar(select(PracticePreset.id).where(PracticePreset.name == name)):
        raise HTTPException(409, "方案名称已存在")
    row = PracticePreset(name=name, options=data.options.model_dump(mode="json"))
    db.add(row)
    db.commit()
    return serialize(row)


@router.post("/practice", status_code=201)
def create_practice(payload: PracticeIn, db: Session = Depends(get_db)):
    stmt = (
        select(Content)
        .outerjoin(PersonalState, Content.id == PersonalState.content_id)
        .outerjoin(ReviewCard, Content.id == ReviewCard.content_id)
        .where(Content.kind == "question", Content.deleted_at.is_(None), Content.status != "archived")
    )
    if payload.project_id is not None:
        from .projects import training

        items = training(payload.project_id, db)["items"]
        permitted = [
            x["question_id"]
            for x in items
            if x["confirmed"]
            and (
                payload.project_answer == "any"
                or (payload.project_answer == "approved" and x["has_approved_answer"])
                or (payload.project_answer == "missing" and not x["has_answer"])
                or (payload.project_answer == "weak" and x["mastery"] < 2)
            )
        ]
        stmt = stmt.where(Content.id.in_(permitted))
    if payload.question_ids:
        stmt = stmt.where(Content.id.in_(payload.question_ids))
    if payload.category_ids:
        ids = set()
        for id in payload.category_ids:
            ids.update(descendants(db, Category, id))
        stmt = stmt.where(Content.category_id.in_(ids))
    if payload.difficulty:
        stmt = stmt.where(Content.difficulty == payload.difficulty)
    if payload.frequency:
        stmt = stmt.where(Content.frequency >= payload.frequency)
    if payload.favorite:
        stmt = stmt.where(PersonalState.favorite.is_(True))
    if payload.wrong:
        stmt = stmt.where(PersonalState.wrong.is_(True))
    if payload.new_only:
        stmt = stmt.where(ReviewCard.content_id.is_(None))
    if payload.due_only:
        stmt = stmt.where(ReviewCard.due <= utcnow(), ReviewCard.suspended.is_(False))
    if payload.order == "weak":
        stmt = stmt.order_by(func.coalesce(PersonalState.mastery, 0))
    if payload.order == "due":
        stmt = stmt.order_by(ReviewCard.due.asc().nulls_last())
    rows = db.scalars(stmt.order_by(Content.sort_order, Content.created_at, Content.id)).all()
    if payload.tags:
        rows = [c for c in rows if set(payload.tags).intersection(c.tags)]
    if payload.order == "random" or (payload.order == "default" and payload.mode in ("random", "selftest")):
        random.SystemRandom().shuffle(rows)
    if payload.quotas:
        if set(payload.quotas) != set(payload.category_ids):
            raise HTTPException(422, "请为每个选中分类设置配额")
        pools = {cid: descendants(db, Category, cid) for cid in payload.quotas}
        selected = set()
        shortages = []
        for cid, pool in sorted(pools.items(), key=lambda pair: len(pair[1])):
            wanted = payload.quotas[cid]
            found = [c.id for c in rows if c.category_id in pool and c.id not in selected][:wanted]
            selected.update(found)
            if len(found) < wanted:
                category = db.get(Category, cid)
                shortages.append(f"{category.name if category else cid} 可用 {len(found)}/{wanted}")
        if shortages and not payload.accept_shortfall:
            raise HTTPException(409, "配额不足：" + "，".join(shortages))
        ids = [c.id for c in rows if c.id in selected]
    else:
        ids = [c.id for c in (rows if payload.all_questions else rows[: payload.limit])]
    if not ids:
        raise HTTPException(422, "此范围没有可练习的题目")
    session = PracticeSession(mode=payload.mode, question_ids=ids, filters=payload.model_dump())
    db.add(session)
    db.flush()
    audit(db, "practice.start", "practice", session.id, {"count": len(ids)})
    db.commit()
    return practice_view(db, session)


@router.get("/practice")
def list_practice(
    page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=100), db: Session = Depends(get_db)
):
    rows = db.scalars(
        select(PracticeSession)
        .order_by(PracticeSession.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [practice_view(db, s) for s in rows],
        "total": db.scalar(select(func.count()).select_from(PracticeSession)),
    }


@router.get("/practice/{id}")
def get_practice(id: int, db: Session = Depends(get_db)):
    return practice_view(db, require_item(db, PracticeSession, id))


@router.patch("/practice/{id}")
def patch_practice(id: int, payload: PracticePatch, db: Session = Depends(get_db)):
    session = require_item(db, PracticeSession, id)
    if payload.position is not None:
        if payload.position >= len(session.question_ids):
            raise HTTPException(422, "题目位置越界")
        session.position = payload.position
    if payload.status:
        session.status = payload.status
        session.finished_at = utcnow() if payload.status == "completed" else None
    db.commit()
    return practice_view(db, session)


@router.post("/v3/practice/{id}/time")
def save_practice_time(id: int, payload: PracticeTimeIn, db: Session = Depends(get_db)):
    db.execute(
        update(PracticeSession)
        .where(PracticeSession.id == id)
        .values(updated_at=PracticeSession.updated_at)
    )
    session = require_item(db, PracticeSession, id)
    if (
        session.status != "active"
        or session.position >= len(session.question_ids)
        or session.question_ids[session.position] != payload.content_id
    ):
        raise HTTPException(409, "练习状态或当前题目已变化")
    require_item(db, Content, payload.content_id)
    answer = db.scalar(
        select(PracticeAnswer).where(PracticeAnswer.session_id == id, PracticeAnswer.content_id == payload.content_id)
    )
    if answer and answer.rating is not None:
        raise HTTPException(409, "本题已评分")
    if not answer:
        answer = PracticeAnswer(session_id=id, content_id=payload.content_id, answer="", duration_seconds=0)
        db.add(answer)
    answer.duration_seconds = max(answer.duration_seconds or 0, payload.duration_seconds)
    db.commit()
    return {"duration_seconds": answer.duration_seconds}


@router.post("/practice/{id}/answer")
def answer_practice(id: int, payload: AnswerIn, db: Session = Depends(get_db)):
    if payload.expected_answer is not None:
        db.execute(
            update(PracticeSession)
            .where(PracticeSession.id == id)
            .values(updated_at=PracticeSession.updated_at)
        )
    session = require_item(db, PracticeSession, id)
    if payload.content_id not in session.question_ids:
        raise HTTPException(422, "题目不属于本次练习")
    c = require_item(db, Content, payload.content_id)
    old = db.scalar(
        select(PracticeAnswer).where(PracticeAnswer.session_id == id, PracticeAnswer.content_id == c.id)
    )
    if payload.expected_answer is not None and (old.answer if old else "") not in (
        payload.expected_answer,
        payload.answer,
    ):
        raise HTTPException(409, "其他设备已修改回答，请复制本地草稿并刷新后比较")
    if old and old.rating is not None:
        if payload.expected_answer is not None and old.answer != payload.answer:
            raise HTTPException(409, "这道题已在其他设备评分，请保留本地草稿并刷新")
        if payload.rating is not None and old.rating != payload.rating:
            raise HTTPException(409, "本轮自评已提交；如需重学请新建练习")
        return {
            "answer": serialize(old),
            "review": None,
            "session": practice_view(db, session),
            "duplicate": True,
        }
    if not old:
        old = PracticeAnswer(session_id=id, content_id=c.id)
        db.add(old)
    old.answer = payload.answer
    old.duration_seconds = max(old.duration_seconds or 0, payload.duration_seconds)
    review = None
    if payload.rating is not None:
        old.rating = payload.rating
        review = apply_review(
            db,
            c,
            ReviewIn(
                rating=payload.rating,
                answer=payload.answer,
                duration_seconds=payload.duration_seconds,
                request_id=f"practice:{id}:question:{c.id}",
            ),
            practice_id=id,
        )
    session.updated_at = utcnow()
    db.flush()
    rated = db.scalar(
        select(func.count())
        .select_from(PracticeAnswer)
        .where(
            PracticeAnswer.session_id == id,
            PracticeAnswer.rating.is_not(None),
            PracticeAnswer.content_id.in_(session.question_ids),
        )
    )
    if rated >= len(session.question_ids):
        session.status = "completed"
        session.finished_at = utcnow()
    db.commit()
    return {
        "answer": serialize(old),
        "review": review,
        "session": practice_view(db, session),
        "duplicate": False,
    }
