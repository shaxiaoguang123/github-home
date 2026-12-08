"""Domain-named REST collections reuse the content service and validators."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import require_item
from .content import content_view, create_content, delete_content, list_content_data, update_content
from .db import get_db
from .models import Content
from .schemas import ContentIn, ContentPatch


def collection_router(path, kind):
    router = APIRouter(prefix=f"/api/{path}", tags=[path], dependencies=[Depends(require_admin)])

    @router.get("")
    def listing(
        q: str = Query("", max_length=200),
        category_id: int | None = None,
        tag: str | None = None,
        difficulty: str | None = None,
        mastery: int | None = Query(None, ge=0, le=3),
        frequency: int | None = Query(None, ge=1, le=5),
        favorite: bool | None = None,
        wrong: bool | None = None,
        status: str | None = None,
        visibility: str | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(30, ge=1, le=200),
        sort: str = "updated_at",
        view: Literal["full", "summary"] = "full",
        deleted: bool = False,
        db: Session = Depends(get_db),
    ):
        return list_content_data(
            db,
            kind=kind,
            q=q,
            category_id=category_id,
            tag=tag,
            difficulty=difficulty,
            favorite=favorite,
            wrong=wrong,
            status=status,
            visibility=visibility,
            page=page,
            page_size=page_size,
            mastery=mastery,
            frequency=frequency,
            sort=sort,
            view=view,
            deleted=deleted,
        )

    @router.post("", status_code=201)
    def adding(payload: dict, db: Session = Depends(get_db)):
        if payload.get("kind", kind) != kind:
            raise HTTPException(422, "内容类型与接口不一致")
        try:
            data = ContentIn.model_validate({**payload, "kind": kind})
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_context=False)) from exc
        item = create_content(db, data)
        db.commit()
        return content_view(db, item)

    def typed_item(db, id):
        item = require_item(db, Content, id)
        if item.kind != kind:
            raise HTTPException(404, "此分类下的内容不存在")
        return item

    @router.get("/{id}")
    def reading(id: int, db: Session = Depends(get_db)):
        return content_view(db, typed_item(db, id))

    @router.patch("/{id}")
    def editing(id: int, payload: ContentPatch, db: Session = Depends(get_db)):
        item = update_content(db, typed_item(db, id), payload)
        db.commit()
        return content_view(db, item)

    @router.delete("/{id}")
    def removing(id: int, db: Session = Depends(get_db)):
        typed_item(db, id)
        return delete_content(id, db)

    return router
