"""Read-only visitor projections; module and per-item policy both apply."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .common import KIND_MODULE, get_settings, module_open
from .content import content_statement, content_view, list_content_data
from .db import get_db
from .models import Category, Content, Plan
from .planning import plan_view

router = APIRouter(prefix="/api/public", tags=["public"])


@router.get("/settings")
def public_settings(db: Session = Depends(get_db)):
    settings = get_settings(db)
    keys = {
        "site_name",
        "description",
        "nickname",
        "bio",
        "about",
        "hero_title",
        "hero_subtitle",
        "avatar",
        "logo",
        "favicon",
        "github",
        "contact",
        "social_links",
        "skills",
        "education",
        "footer",
        "theme",
        "accent_color",
        "font",
        "density",
        "motion",
        "modules",
        "home_modules",
        "nav_order",
        "navigation",
        "page_titles",
    }
    data = {k: v for k, v in settings.items() if k in keys}
    data["nav_order"] = [x for x in data["nav_order"] if data["modules"].get(x, False)]
    data["home_modules"] = [x for x in data["home_modules"] if x == "intro" or data["modules"].get(x, False)]
    if not data["modules"].get("home") and not data["modules"].get("about"):
        for key in ("nickname", "bio", "about", "avatar", "contact", "github", "hero_title", "hero_subtitle"):
            data[key] = ""
        for key in ("social_links", "skills", "education"):
            data[key] = []
    return data


@router.get("/content")
def public_contents(
    kind: str | None = None,
    q: str = Query("", max_length=200),
    category_id: int | None = None,
    tag: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=100),
    sort: str = "updated_at",
    db: Session = Depends(get_db),
):
    if kind and not module_open(db, kind):
        raise HTTPException(404, "模块未公开")
    return list_content_data(
        db,
        kind=kind,
        q=q,
        category_id=category_id,
        tag=tag,
        page=page,
        page_size=page_size,
        sort=sort,
        public=True,
    )


@router.get("/content/{id}")
def public_content(id: int, db: Session = Depends(get_db)):
    c = db.get(Content, id)
    if (
        not c
        or (c.kind == "interview" and not c.extra.get("_published_summary"))
        or c.deleted_at
        or c.visibility != "public"
        or c.status != "published"
        or not module_open(db, c.kind)
    ):
        raise HTTPException(404, "内容不存在")
    result = content_view(db, c, public=True)
    related = db.scalars(
        content_statement(db, kind=c.kind, category_id=c.category_id, public=True)
        .where(Content.id != id)
        .order_by(Content.created_at.desc())
        .limit(5)
    ).all()
    result["related"] = [{"id": x.id, "kind": x.kind, "title": x.title} for x in related]
    all_same = db.scalars(
        content_statement(db, kind=c.kind, public=True).order_by(Content.created_at, Content.id)
    ).all()
    index = next((i for i, x in enumerate(all_same) if x.id == id), 0)
    result["previous"] = (
        {"id": all_same[index - 1].id, "title": all_same[index - 1].title} if index > 0 else None
    )
    result["next"] = (
        {"id": all_same[index + 1].id, "title": all_same[index + 1].title}
        if index + 1 < len(all_same)
        else None
    )
    return result


@router.get("/categories")
def public_categories(db: Session = Depends(get_db)):
    contents = db.scalars(content_statement(db, public=True)).all()
    ids = {c.category_id for c in contents if c.category_id}
    for id in list(ids):
        current = db.get(Category, id)
        while current and current.parent_id:
            ids.add(current.parent_id)
            current = db.get(Category, current.parent_id)
    rows = db.scalars(select(Category).where(Category.id.in_(ids)).order_by(Category.sort_order)).all()
    return {
        "items": [
            {
                "id": x.id,
                "name": x.name,
                "parent_id": x.parent_id,
                "color": x.color,
                "icon": x.icon,
                "sort_order": x.sort_order,
                "count": sum(c.category_id == x.id for c in contents),
            }
            for x in rows
        ],
        "total": len(rows),
    }


@router.get("/plans")
def public_plans(db: Session = Depends(get_db)):
    if not module_open(db, "plans"):
        raise HTTPException(404, "模块未公开")
    rows = db.scalars(select(Plan).where(Plan.visibility == "public", Plan.status != "archived")).all()
    return {
        "items": [
            {
                k: v
                for k, v in plan_view(db, p).items()
                if k in ("id", "title", "kind", "body", "start_date", "end_date", "progress", "status")
            }
            for p in rows
        ],
        "total": len(rows),
    }


@router.get("/analytics")
def public_analytics(db: Session = Depends(get_db)):
    if not module_open(db, "analytics"):
        raise HTTPException(404, "模块未公开")
    # Never publish focus sessions, review history, calendar or private counts.
    rows = db.scalars(content_statement(db, public=True)).all()
    return {
        "published_contents": len(rows),
        "by_kind": {k: sum(c.kind == k for c in rows) for k in KIND_MODULE},
    }


@router.get("/articles/index")
def article_index(db: Session = Depends(get_db)):
    if not module_open(db, "article"):
        raise HTTPException(404, "模块未公开")
    stmt = (
        content_statement(db, kind="article", public=True)
        .with_only_columns(
            Content.id, Content.title, Content.tags, Category.name.label("category"), Content.created_at
        )
        .outerjoin(Category, Category.id == Content.category_id)
        .order_by(Content.created_at.desc())
    )
    return list(db.execute(stmt).mappings())
