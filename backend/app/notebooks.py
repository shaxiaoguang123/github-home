"""Independent private document tree. Content IDs survive moves."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .auth import require_admin
from .content import create_content, update_content
from .db import get_db
from .models import BlogSnapshot, Content, NoteLocation, PersonalState
from .models import NotebookFolder as Folder
from .schemas import ContentIn, ContentPatch, StrictModel

router = APIRouter(prefix="/api/v3/notebooks", dependencies=[Depends(require_admin)])
kinds = ("note", "algorithm", "interview")


class Place(StrictModel):
    parent_id: int | None = Field(None, gt=0)
    position: int = Field(0, ge=0, le=2147483647)


class Named(Place):
    name: str = Field(min_length=1, max_length=120)


def parent(db, data, ident=None):
    db.execute(update(Folder).where(Folder.id == data.parent_id).values(position=Folder.position))
    cursor = data.parent_id
    seen = {ident}
    while cursor:
        node = db.get(Folder, cursor)
        if not node or node.trash_batch or cursor in seen:
            raise HTTPException(409, "目录不存在或移动会形成循环")
        seen.add(cursor)
        cursor = node.parent_id


def name_of(data):
    name = data.name.strip()
    if name in ("", ".", "..") or any(c in name for c in "/\\\x00"):
        raise HTTPException(422, "名称无效")
    return name


@router.get("")
def tree(db: Session = Depends(get_db)):
    folders = db.execute(
        select(Folder.id, Folder.name, Folder.parent_id, Folder.position)
        .where(Folder.trash_batch.is_(None))
        .order_by(Folder.position, Folder.id)
    )
    notes = db.execute(
        select(
            Content.id,
            Content.title,
            Content.kind,
            NoteLocation.folder_id,
            NoteLocation.position,
            PersonalState.favorite,
            Content.updated_at,
        )
        .outerjoin(NoteLocation, NoteLocation.content_id == Content.id)
        .outerjoin(PersonalState, PersonalState.content_id == Content.id)
        .where(Content.kind.in_(kinds), Content.deleted_at.is_(None))
        .order_by(NoteLocation.position, Content.updated_at.desc())
    )
    trashed = list(db.scalars(select(Folder).where(Folder.trash_batch.is_not(None))))
    batches = {f.id: f.trash_batch for f in trashed}
    return dict(
        folders=list(folders.mappings()),
        notes=list(notes.mappings()),
        trash=[dict(id=f.id, name=f.name) for f in trashed if batches.get(f.parent_id) != f.trash_batch],
    )


@router.post("/folders")
@router.put("/folders/{ident}")
def folder(data: Named, ident: int | None = None, db: Session = Depends(get_db)):
    parent(db, data, ident)
    row = db.get(Folder, ident) if ident else Folder()
    if not row or row.trash_batch:
        raise HTTPException(404, "目录不存在")
    row.name = name_of(data)
    row.parent_id = data.parent_id
    row.position = data.position
    db.add(row)
    db.commit()
    return dict(id=row.id)


@router.post("/notes")
def create(data: Named, db: Session = Depends(get_db)):
    parent(db, data)
    note = create_content(db, ContentIn(kind="note", title=name_of(data)))
    db.add(NoteLocation(content_id=note.id, folder_id=data.parent_id, position=data.position))
    db.commit()
    return dict(id=note.id)


@router.put("/notes/{ident}")
def move(ident: int, data: Place, db: Session = Depends(get_db)):
    parent(db, data)
    note = db.get(Content, ident)
    if not note or note.kind not in kinds or note.deleted_at:
        raise HTTPException(404, "文档不存在")
    db.merge(NoteLocation(content_id=ident, folder_id=data.parent_id, position=data.position))
    db.commit()
    return dict(id=ident)


@router.get("/notes/{ident}/article")
def linked_article(ident: int, db: Session = Depends(get_db)):
    link = db.get(BlogSnapshot, ident)
    article = db.get(Content, link.article_id) if link else None
    if not article or article.deleted_at:
        return None
    return dict(
        id=article.id,
        version=article.version,
        note_version=link.note_version,
        live=article.visibility == "public" and article.status == "published",
    )


class Snapshot(StrictModel):
    article_version: int | None = Field(None, ge=1)
    replace_published: bool = False
    version: int = Field(ge=1)


@router.post("/notes/{ident}/article")
def article(ident: int, data: Snapshot, db: Session = Depends(get_db)):
    note = db.get(Content, ident)
    if not note or note.kind not in kinds or note.deleted_at:
        raise HTTPException(404, "笔记不存在")
    if note.version != data.version:
        raise HTTPException(409, "笔记已更新，请刷新后再创建文章")
    current = linked_article(ident, db)
    if current:
        if current["version"] != data.article_version or (current["live"] and not data.replace_published):
            raise HTTPException(409, "请刷新并确认要更新的文章版本及公开状态")
        article = db.get(Content, current["id"])
        update_content(
            db,
            article,
            ContentPatch(title=note.title, body=note.body, version=data.article_version),
            reason="blog-snapshot",
        )
    else:
        if data.article_version is not None:
            raise HTTPException(409, "原文章已移除")
        article = create_content(
            db,
            ContentIn(kind="article", title=note.title, body=note.body, visibility="private", status="draft"),
            reason="blog-snapshot",
        )
    db.merge(BlogSnapshot(note_id=ident, article_id=article.id, note_version=note.version))
    db.commit()
    return dict(id=article.id)


class Reorder(StrictModel):
    folders: bool
    parent_id: int | None = Field(None, gt=0)
    ids: list[int] = Field(min_length=1, max_length=5000)


@router.put("/order")
def reorder(data: Reorder, db: Session = Depends(get_db)):
    db.execute(update(Folder).where(Folder.id == data.parent_id).values(position=Folder.position))
    if data.folders:
        rows = {
            f.id: f
            for f in db.scalars(
                select(Folder).where(Folder.parent_id == data.parent_id, Folder.trash_batch.is_(None))
            )
        }
    else:
        ids = db.scalars(
            select(Content.id)
            .outerjoin(NoteLocation, NoteLocation.content_id == Content.id)
            .where(
                Content.kind.in_(kinds),
                Content.deleted_at.is_(None),
                NoteLocation.folder_id == data.parent_id,
            )
        )
        rows = {i: None for i in ids}
    if set(data.ids) != rows.keys() or len(data.ids) != len(rows):
        raise HTTPException(409, "目录内容已变化，请刷新后重新排序")
    for pos, ident in enumerate(data.ids):
        if data.folders:
            rows[ident].position = pos
        else:
            db.merge(NoteLocation(content_id=ident, folder_id=data.parent_id, position=pos))
    db.commit()
    return {"ok": True}


@router.post("/folders/{ident}/trash")
@router.post("/folders/{ident}/restore")
def change_trash(ident: int, request: Request, db: Session = Depends(get_db)):
    from uuid import uuid4

    from .common import audit, descendants
    from .content import index_content
    from .models import utcnow

    db.execute(update(Folder).where(Folder.id == ident).values(position=Folder.position))
    root = db.get(Folder, ident)
    restore = request.url.path.endswith("/restore")
    if not root or bool(root.trash_batch) != restore:
        raise HTTPException(409, "目录状态已变化")
    token = root.trash_batch if restore else str(uuid4())
    if restore:
        group = list(db.scalars(select(Folder).where(Folder.trash_batch == token)))
        if root.parent_id and db.get(Folder, root.parent_id).trash_batch:
            raise HTTPException(409, "请先恢复上级目录")
    else:
        group = list(
            db.scalars(
                select(Folder).where(
                    Folder.id.in_(descendants(db, Folder, ident)), Folder.trash_batch.is_(None)
                )
            )
        )
    for f in group:
        f.trash_batch = None if restore else token
    notes = db.scalars(
        select(Content)
        .join(NoteLocation, NoteLocation.content_id == Content.id)
        .where(NoteLocation.folder_id.in_([f.id for f in group]))
    )
    count = 0
    for note in notes:
        extra = dict(note.extra or {})
        if restore:
            if extra.pop("_folder_trash", None) != token or not note.deleted_at:
                continue
            note.deleted_at = None
            note.visibility = "private"
            note.status = "draft"
        else:
            if note.deleted_at:
                continue
            extra["_folder_trash"] = token
            note.deleted_at = utcnow()
        note.extra = extra
        index_content(db, note)
        count += 1
    audit(db, "folder.restore" if restore else "folder.trash", "folder", ident, {"notes": count})
    db.commit()
    return {"notes": count}
