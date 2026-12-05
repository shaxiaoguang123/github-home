from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import audit, descendants, prevent_cycle, require_item, serialize
from .content import index_content
from .db import get_db
from .models import Category, CategoryAlias, Content, PersonalState, Tag
from .schemas import CategoryIn, CategoryPatch, MergeIn, OrderIn, TagIn

router = APIRouter(prefix="/api", tags=["taxonomy"], dependencies=[Depends(require_admin)])


def save_aliases(db, c, aliases):
    from .common import taxonomy_key as key

    # The caller already holds the write transaction. Same-named subfolders remain valid.
    owner = db.get(CategoryAlias, key(c.name))
    if owner and owner.category_id != c.id:
        raise HTTPException(409, "分类名称已用作其他分类的别名")
    if aliases is None:
        return
    requested = {key(name): name.strip() for name in aliases}
    if "" in requested:
        raise HTTPException(422, "分类别名不能为空")
    if requested:
        occupied = {key(n) for n in db.scalars(select(Category.name).where(Category.id != c.id))}
        occupied.update(db.scalars(select(CategoryAlias.key).where(CategoryAlias.category_id != c.id)))
        if requested.keys() & occupied:
            raise HTTPException(409, "别名与已有分类或别名冲突")
    db.execute(delete(CategoryAlias).where(CategoryAlias.category_id == c.id))
    db.add_all(CategoryAlias(key=k, name=n, category_id=c.id) for k, n in requested.items())


def category_view(db, c, aliases=None):
    result = serialize(c)
    result["aliases"] = (
        aliases
        if aliases is not None
        else list(
            db.scalars(
                select(CategoryAlias.name)
                .where(CategoryAlias.category_id == c.id)
                .order_by(CategoryAlias.name)
            )
        )
    )
    ids = descendants(db, Category, c.id)
    result["count"] = db.scalar(
        select(func.count())
        .select_from(Content)
        .where(Content.category_id.in_(ids), Content.deleted_at.is_(None))
    )
    result["mastered"] = db.scalar(
        select(func.count())
        .select_from(Content)
        .join(PersonalState, Content.id == PersonalState.content_id)
        .where(Content.category_id.in_(ids), Content.deleted_at.is_(None), PersonalState.mastery >= 2)
    )
    return result


@router.get("/categories")
def categories(db: Session = Depends(get_db)):
    rows = db.scalars(select(Category).order_by(Category.sort_order, Category.id)).all()
    aliases = defaultdict(list)
    for cid, name in db.execute(
        select(CategoryAlias.category_id, CategoryAlias.name).order_by(CategoryAlias.name)
    ):
        aliases[cid].append(name)
    return {"items": [category_view(db, c, aliases[c.id]) for c in rows], "total": len(rows)}


@router.post("/categories", status_code=201)
def add_category(payload: CategoryIn, db: Session = Depends(get_db)):
    prevent_cycle(db, Category, None, payload.parent_id)
    c = Category(**payload.model_dump(exclude={"aliases"}))
    db.add(c)
    db.flush()
    save_aliases(db, c, payload.aliases)
    audit(db, "category.create", "category", c.id)
    db.commit()
    return category_view(db, c)


@router.post("/categories/reorder")
def reorder_categories(payload: OrderIn, db: Session = Depends(get_db)):
    for i, id in enumerate(payload.ids):
        require_item(db, Category, id).sort_order = i
    audit(db, "category.reorder", "category", details={"ids": payload.ids})
    db.commit()
    return {"ok": True}


@router.get("/categories/{id}/impact")
def category_impact(id: int, db: Session = Depends(get_db)):
    c = require_item(db, Category, id)
    return {
        "id": id,
        "name": c.name,
        "content_count": db.scalar(
            select(func.count()).select_from(Content).where(Content.category_id == id)
        ),
        "child_count": db.scalar(select(func.count()).select_from(Category).where(Category.parent_id == id)),
    }


@router.patch("/categories/{id}")
def patch_category(id: int, payload: CategoryPatch, db: Session = Depends(get_db)):
    db.execute(
        update(Category).where(Category.id == id).values(name=Category.name, updated_at=Category.updated_at)
    )
    c = require_item(db, Category, id)
    values = payload.model_dump(exclude_unset=True, exclude={"aliases"})
    if "parent_id" in values:
        prevent_cycle(db, Category, id, values["parent_id"])
    for k, v in values.items():
        if v is not None or k == "parent_id":
            setattr(c, k, v)
    save_aliases(db, c, payload.aliases)
    audit(db, "category.update", "category", id)
    db.commit()
    return category_view(db, c)


def migrate_category(db, id, target):
    require_item(db, Category, target)
    if target in descendants(db, Category, id):
        raise HTTPException(409, "不能迁移至自身或子分类")
    db.execute(update(CategoryAlias).where(CategoryAlias.category_id == id).values(category_id=target))
    for c in db.scalars(select(Content).where(Content.category_id == id)):
        c.category_id = target
    for child in db.scalars(select(Category).where(Category.parent_id == id)):
        child.parent_id = target
    from .models import LearningEvent, Plan, StudySession, Task

    for model in (Plan, Task, StudySession, LearningEvent):
        for obj in db.scalars(select(model).where(model.category_id == id)):
            obj.category_id = target


@router.post("/categories/{id}/merge")
def merge_category(id: int, payload: MergeIn, db: Session = Depends(get_db)):
    source = require_item(db, Category, id)
    migrate_category(db, id, payload.target_id)
    db.flush()
    db.delete(source)
    audit(db, "category.merge", "category", id, {"target_id": payload.target_id})
    db.commit()
    return {"ok": True}


@router.delete("/categories/{id}")
def delete_category(id: int, move_to: int | None = None, db: Session = Depends(get_db)):
    c = require_item(db, Category, id)
    impact = category_impact(id, db)
    if (impact["content_count"] or impact["child_count"]) and move_to is None:
        raise HTTPException(409, {"message": "分类包含内容或子分类，请选择迁移目标", **impact})
    if move_to is not None:
        migrate_category(db, id, move_to)
        db.flush()
    db.delete(c)
    audit(db, "category.delete", "category", id)
    db.commit()
    return {"ok": True}


@router.get("/tags")
def tags(db: Session = Depends(get_db)):
    rows = db.scalars(select(Tag).order_by(Tag.name)).all()
    return {"items": [serialize(t) for t in rows], "total": len(rows)}


@router.post("/tags", status_code=201)
def add_tag(payload: TagIn, db: Session = Depends(get_db)):
    if db.scalar(select(Tag.id).where(Tag.name == payload.name)):
        raise HTTPException(409, "标签已存在")
    t = Tag(**payload.model_dump())
    db.add(t)
    db.flush()
    audit(db, "tag.create", "tag", t.id)
    db.commit()
    return serialize(t)


@router.patch("/tags/{id}")
def patch_tag(id: int, payload: TagIn, db: Session = Depends(get_db)):
    t = require_item(db, Tag, id)
    old = t.name
    if db.scalar(select(Tag.id).where(Tag.name == payload.name, Tag.id != id)):
        raise HTTPException(409, "标签名称重复，请使用合并")
    for k, v in payload.model_dump().items():
        setattr(t, k, v)
    for c in db.scalars(select(Content)):
        if old in c.tags:
            c.tags = list(dict.fromkeys(payload.name if x == old else x for x in c.tags))
            index_content(db, c)
    audit(db, "tag.update", "tag", id)
    db.commit()
    return serialize(t)


@router.post("/tags/{id}/merge")
def merge_tag(id: int, payload: MergeIn, db: Session = Depends(get_db)):
    if id == payload.target_id:
        raise HTTPException(409, "不能合并至自身")
    source = require_item(db, Tag, id)
    target = require_item(db, Tag, payload.target_id)
    target.aliases = list(dict.fromkeys([*target.aliases, *source.aliases, source.name]))
    for c in db.scalars(select(Content)):
        if source.name in c.tags:
            c.tags = list(dict.fromkeys(target.name if x == source.name else x for x in c.tags))
            index_content(db, c)
    db.delete(source)
    audit(db, "tag.merge", "tag", id, {"target_id": target.id})
    db.commit()
    return serialize(target)


@router.delete("/tags/{id}")
def delete_tag(id: int, db: Session = Depends(get_db)):
    t = require_item(db, Tag, id)
    for c in db.scalars(select(Content)):
        if t.name in c.tags:
            c.tags = [x for x in c.tags if x != t.name]
            index_content(db, c)
    db.delete(t)
    audit(db, "tag.delete", "tag", id)
    db.commit()
    return {"ok": True}
