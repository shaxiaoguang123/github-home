from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import require_admin
from .bootstrap import seed_demo
from .common import audit, require_item, serialize
from .content import content_view, create_content, update_content
from .db import get_db
from .models import AuditLog, Content
from .schemas import ContentIn, ContentPatch, StrictModel, TaskIn

router = APIRouter(prefix="/api", tags=["administration"], dependencies=[Depends(require_admin)])


@router.get("/admin/audit")
def logs(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AuditLog).order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {
        "items": [serialize(x) for x in rows],
        "total": db.scalar(select(func.count()).select_from(AuditLog)),
    }


@router.post("/admin/seed-demo")
def demo(db: Session = Depends(get_db)):
    return seed_demo(db)


class QuestionConversion(StrictModel):
    title: str = Field(min_length=1, max_length=500)
    body: str = Field(default="", max_length=2_000_000)
    answer: str = Field(default="", max_length=1_000_000)
    category_id: int | None = Field(default=None, gt=0)

    @field_validator("title")
    @classmethod
    def nonblank(cls, value):
        return ContentIn.nonblank(value)


@router.post("/interviews/{id}/convert-question", status_code=201)
def convert_question(id: int, payload: QuestionConversion, db: Session = Depends(get_db)):
    interview = require_item(db, Content, id)
    if interview.kind != "interview":
        raise HTTPException(422, "内容不是面试记录")
    question = create_content(
        db,
        ContentIn(kind="question", **payload.model_dump(), extra={"interview_id": id}),
        reason="interview-convert",
    )
    extra = {
        **interview.extra,
        "related_question_ids": list(
            dict.fromkeys([*interview.extra.get("related_question_ids", []), question.id])
        ),
    }
    update_content(db, interview, ContentPatch(extra=extra), reason="link-question")
    db.commit()
    return content_view(db, question)


@router.post("/interviews/{id}/create-task", status_code=201)
def interview_task(id: int, payload: TaskIn, db: Session = Depends(get_db)):
    interview = require_item(db, Content, id)
    if interview.kind != "interview":
        raise HTTPException(422, "内容不是面试记录")
    values = payload.model_dump()
    values["content_id"] = id
    # One transaction includes task and interview linkage.
    from .models import Task
    from .planning import check_task_refs, complete_task, task_view
    from .schemas import TaskIn as ValidTask

    checked = ValidTask.model_validate(values)
    values = checked.model_dump(mode="json")
    check_task_refs(db, values)
    task = Task(**values)
    db.add(task)
    db.flush()
    if task.status == "done":
        complete_task(db, task)
    extra = {
        **interview.extra,
        "related_task_ids": list(dict.fromkeys([*interview.extra.get("related_task_ids", []), task.id])),
    }
    update_content(db, interview, ContentPatch(extra=extra), reason="link-task")
    audit(db, "interview.create-task", "content", id, {"task_id": task.id})
    db.commit()
    return task_view(db, task)


class SummaryIn(StrictModel):
    title: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=1_000_000)

    @field_validator("title")
    @classmethod
    def nonblank(cls, value):
        return ContentIn.nonblank(value)


@router.post("/interviews/{id}/publish-summary", status_code=201)
def publish_summary(id: int, payload: SummaryIn, db: Session = Depends(get_db)):
    interview = require_item(db, Content, id)
    if interview.kind != "interview":
        raise HTTPException(422, "内容不是面试记录")
    article = create_content(
        db,
        ContentIn(
            kind="interview",
            title=payload.title,
            body=payload.body,
            status="published",
            visibility="public",
            tags=["面试经验"],
        ),
        reason="publish-summary",
    )
    update_content(
        db,
        interview,
        ContentPatch(
            extra={
                **interview.extra,
                "published_summary_ids": [*interview.extra.get("published_summary_ids", []), article.id],
            }
        ),
        reason="link-summary",
    )
    db.commit()
    return content_view(db, article)
