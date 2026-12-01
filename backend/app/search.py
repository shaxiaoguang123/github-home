"""Literal substring search: trigram FTS5 for >=3 chars, escaped short fallback."""

import re
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .answers import public_answer
from .auth import require_admin
from .content import content_statement
from .db import get_db
from .models import Category, Content, Tag, Task

router = APIRouter(prefix="/api", tags=["search"])


class SearchHit(BaseModel):
    id: int
    kind: Literal[
        "article", "note", "project", "question", "algorithm", "interview", "page", "category", "tag", "task"
    ]
    title: str
    excerpt: str
    match_ranges: list[tuple[int, int]]
    url: str


class SearchResult(BaseModel):
    items: list[SearchHit]
    total: int
    query: str


def excerpt_for(c, q, public, db):
    fields = [c.title, c.body, c.answer, c.oral_answer, c.explanation, c.followups, c.code, " ".join(c.tags)]
    if public and c.kind == "question":
        fields = [c.title, c.body, *public_answer(db, c.id).values(), c.code, " ".join(c.tags)]
    if not public:
        fields.extend([c.personal_notes, c.pitfalls, c.source])
    text = next((s for s in fields if q.casefold() in (s or "").casefold()), c.body or c.title)
    text = re.sub(r"\s+", " ", text)
    pos = text.casefold().find(q.casefold())
    start = max(0, pos - 45)
    excerpt = text[start : start + 200]
    ranges = []
    offset = 0
    while q and (at := excerpt.casefold().find(q.casefold(), offset)) >= 0:
        ranges.append([at, at + len(q)])
        offset = at + len(q)
    return excerpt, ranges


def search_data(db, q, kind=None, limit=30, public=False):
    if not q.strip():
        return {"items": [], "total": 0, "query": q}
    q = q.strip()[:200]
    rows = db.scalars(
        content_statement(db, kind=kind, q=q, public=public)
        .order_by(Content.pinned.desc(), Content.updated_at.desc())
        .limit(limit)
    ).all()
    items = []
    for c in rows:
        excerpt, ranges = excerpt_for(c, q, public, db)
        items.append(
            {
                "id": c.id,
                "kind": c.kind,
                "title": c.title,
                "excerpt": excerpt,
                "match_ranges": ranges,
                "url": f"/{dict(article='blog', note='notes', project='projects', question='knowledge', algorithm='algorithms', interview='interviews', page='pages')[c.kind]}/{c.id}"
                if public
                else f"/workspace/editor/{c.id}",
            }
        )
    if not public and not kind:
        for model, kind_name, url in [
            (Category, "category", "/workspace/categories?selected="),
            (Tag, "tag", "/workspace/tags?selected="),
            (Task, "task", "/workspace/tasks?task="),
        ]:
            field = model.title if model is Task else model.name
            matches = db.scalars(select(model).where(field.icontains(q, autoescape=True)).limit(8)).all()
            for item in matches:
                label = item.title if model is Task else item.name
                items.append(
                    {
                        "id": item.id,
                        "kind": kind_name,
                        "title": label,
                        "excerpt": "",
                        "match_ranges": [],
                        "url": url + str(item.id),
                    }
                )
    return {"items": items[:limit], "total": len(items), "query": q}


@router.get("/search", dependencies=[Depends(require_admin)], response_model=SearchResult)
def private_search(
    q: str = Query("", max_length=200),
    kind: str | None = None,
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return search_data(db, q, kind, limit)


@router.get("/public/search", response_model=SearchResult)
def public_search(
    q: str = Query("", max_length=200),
    kind: str | None = None,
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
):
    return search_data(db, q, kind, limit, True)
