"""Versioned Markdown content, dedicated public projections, and FTS5 search."""

import hashlib
import io
import json
import re
import zipfile
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy import String, case, cast, func, or_, select, text
from sqlalchemy.orm import Session

from .answer_models import AnswerEntry, AnswerRevision, QuestionReflection
from .answers import entries_stmt, followup_text, public_answer, sync_legacy
from .auth import require_admin
from .common import audit, descendants, ensure_foreign, module_open, require_item, serialize
from .db import get_db
from .file_usage import inline_ids, record_files, replace_unavailable
from .models import (
    Attachment,
    AttachmentReference,
    Category,
    Content,
    ContentCreateReceipt,
    ContentRevision,
    LearningEvent,
    PersonalState,
    PublicFileReuse,
    ReviewCard,
    ReviewLog,
    RevisionFile,
    SiteSetting,
    Tag,
    utcnow,
)
from .schemas import BatchContent, ContentIn, ContentPatch, PersonalPatch

router = APIRouter(prefix="/api/content", tags=["content"], dependencies=[Depends(require_admin)])
CONTENT_FIELDS = list(ContentIn.model_fields)
PUBLIC_FIELDS = {
    "id",
    "kind",
    "title",
    "body",
    "answer",
    "oral_answer",
    "explanation",
    "followups",
    "code",
    "category_id",
    "tags",
    "difficulty",
    "frequency",
    "visibility",
    "status",
    "pinned",
    "sort_order",
    "created_at",
    "updated_at",
}
PUBLIC_EXTRA = {
    "summary",
    "cover",
    "images",
    "tech_stack",
    "github_url",
    "demo_url",
    "project_status",
    "problem_url",
    "problem_number",
    "time_complexity",
    "space_complexity",
    "solutions",
    "language",
    "approach",
    "boundaries",
}


def setup_fts(connection):
    if connection.dialect.name == "sqlite":
        connection.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS content_fts USING fts5(title,body,tags,private_text, tokenize='trigram')"
            )
        )


def index_content(db, c):
    if db.bind.dialect.name != "sqlite":
        return
    db.execute(text("DELETE FROM content_fts WHERE rowid=:id"), {"id": c.id})
    if c.deleted_at is not None:
        return
    body = "\n".join(
        [
            c.body or "",
            c.answer or "",
            c.oral_answer or "",
            c.explanation or "",
            c.followups or "",
            c.code or "",
        ]
    )
    private = "\n".join(
        [
            c.personal_notes or "",
            c.pitfalls or "",
            c.source or "",
            json.dumps(c.extra or {}, ensure_ascii=False),
        ]
    )
    if c.kind == "question":
        public_projection = public_answer(db, c.id)
        body = "\n".join([c.body or "", c.code or "", *public_projection.values()])
        for entry, revision in db.execute(entries_stmt(c.id)):
            private += "\n" + "\n".join(
                [
                    entry.label,
                    revision.body_md,
                    revision.oral_md,
                    revision.explanation_md,
                    revision.pitfalls_md,
                    followup_text(revision.followups),
                ]
            )
        private += "\n" + "\n".join(
            db.scalars(select(QuestionReflection.body_md).where(QuestionReflection.question_id == c.id))
        )
    if c.kind == "project":
        from .projects import project_index_text

        private += "\n" + project_index_text(db, c.id)
    db.execute(
        text(
            "INSERT INTO content_fts(rowid,title,body,tags,private_text) VALUES (:id,:title,:body,:tags,:private)"
        ),
        {"id": c.id, "title": c.title, "body": body, "tags": " ".join(c.tags or []), "private": private},
    )


def rebuild_fts(db):
    if db.bind.dialect.name != "sqlite":
        return
    db.execute(text("DELETE FROM content_fts"))
    for c in db.scalars(select(Content).where(Content.deleted_at.is_(None))):
        index_content(db, c)


def content_search_condition(db, q, public=False):
    q = q.strip()[:200]
    if len(q) >= 3 and db.bind.dialect.name == "sqlite":
        phrase = '"' + q.replace('"', '""') + '"'
        if public:
            phrase = "{title body tags} : " + phrase
        return Content.id.in_(
            select(text("rowid"))
            .select_from(text("content_fts"))
            .where(text("content_fts MATCH :search_query"))
            .params(search_query=phrase)
        )
    fields = [
        Content.title,
        Content.body,
        Content.code,
    ]
    if not public:
        fields.extend([Content.personal_notes, Content.pitfalls, Content.source])
    conditions = [field.icontains(q, autoescape=True) for field in fields]
    legacy_hit = or_(
        *(
            f.icontains(q, autoescape=True)
            for f in (Content.answer, Content.oral_answer, Content.explanation, Content.followups)
        )
    )
    conditions.append((Content.kind != "question") & legacy_hit)
    ans = entries_stmt(Content.id).where(
        or_(
            *(
                f.icontains(q, autoescape=True)
                for f in (
                    AnswerRevision.body_md,
                    AnswerRevision.oral_md,
                    AnswerRevision.explanation_md,
                    cast(AnswerRevision.followups, String),
                )
            )
        )
    )
    if public:
        ans = ans.where(AnswerEntry.status == "approved", AnswerEntry.visibility == "public")
    else:
        conditions.append(
            select(QuestionReflection.id)
            .where(
                QuestionReflection.question_id == Content.id,
                QuestionReflection.body_md.icontains(q, autoescape=True),
            )
            .exists()
        )
    conditions.append(ans.exists())
    conditions.append(tag_condition(db, q))
    if not public:
        if db.bind.dialect.name == "sqlite":
            values = func.json_tree(Content.extra).table_valued("value", "type")
            conditions.append(
                select(1)
                .where(values.c.type == "text", values.c.value.icontains(q, autoescape=True))
                .exists()
            )
        else:
            conditions.append(cast(Content.extra, String).icontains(q, autoescape=True))
    return or_(*conditions)


def tag_condition(db, value, exact=False):
    if db.bind.dialect.name == "sqlite":
        tags = func.json_each(Content.tags).table_valued("value")
        condition = tags.c.value == value if exact else tags.c.value.icontains(value, autoescape=True)
        return select(1).where(condition).exists()
    return cast(Content.tags, String).icontains(
        json.dumps(value, ensure_ascii=False) if exact else value, autoescape=True
    )


def attach_references(db, c, ids):
    ids = set(ids)
    c.extra = {**(c.extra or {}), "_explicit_attachment_ids": sorted(ids)}
    ids.update(
        inline_ids(
            [
                c.body,
                c.answer,
                c.oral_answer,
                c.explanation,
                c.followups,
                c.code,
                c.personal_notes,
                c.pitfalls,
                c.extra,
            ]
        )
    )
    for id in ids:
        ensure_foreign(db, Attachment, id)
    existing = {
        r.attachment_id: r
        for r in db.scalars(select(AttachmentReference).where(AttachmentReference.content_id == c.id))
    }
    for id, ref in existing.items():
        if id not in ids:
            db.delete(ref)
    for id in ids - existing.keys():
        db.add(
            AttachmentReference(content_id=c.id, attachment_id=id, public=bool(db.get(PublicFileReuse, id)))
        )


def register_tags(db, tags):
    for name in tags:
        if not db.scalar(select(Tag.id).where(Tag.name == name)):
            db.add(Tag(name=name))


def snapshot(db, c):
    result = {field: getattr(c, field) for field in CONTENT_FIELDS if field != "attachment_ids"}
    result["attachment_ids"] = list((c.extra or {}).get("_explicit_attachment_ids", []))
    return result


def record_revision(db, c, reason):
    data = snapshot(db, c)
    revision = ContentRevision(content_id=c.id, snapshot=data, reason=reason)
    db.add(revision)
    record_files(db, revision, set(data["attachment_ids"]) | inline_ids(data))


def content_view(db, c, public=False):
    values = serialize(c)
    if public:
        result = {k: v for k, v in values.items() if k in PUBLIC_FIELDS}
        if c.kind == "question":
            result.update(public_answer(db, c.id))
        result["extra"] = {k: v for k, v in (c.extra or {}).items() if k in PUBLIC_EXTRA}
        # Extra is extensible for private editing. Public solutions have their own nested projection.
        if "solutions" in result["extra"]:
            solutions = result["extra"]["solutions"]
            keys = ("title", "language", "approach", "code", "time_complexity", "space_complexity")
            result["extra"]["solutions"] = [
                {k: row[k] for k in keys if isinstance(row.get(k), str)}
                for row in (solutions if isinstance(solutions, list) else [])
                if isinstance(row, dict)
            ]
        result["category_name"] = (
            db.get(Category, c.category_id).name
            if c.category_id and db.get(Category, c.category_id)
            else None
        )
        return result
    state = db.get(PersonalState, c.id)
    card = db.get(ReviewCard, c.id)
    values.update(
        {
            "favorite": state.favorite if state else False,
            "wrong": state.wrong if state else False,
            "mastery": state.mastery if state else 0,
            "private_note": state.notes if state else "",
            "review_due": serialize(card)["due"] if card else None,
            "review_suspended": card.suspended if card else False,
            "is_published_summary": bool((c.extra or {}).get("_published_summary")),
            "attachment_ids": list((c.extra or {}).get("_explicit_attachment_ids", [])),
            "category_name": db.get(Category, c.category_id).name
            if c.category_id and db.get(Category, c.category_id)
            else None,
        }
    )
    values["extra"] = {k: v for k, v in (c.extra or {}).items() if not k.startswith("_")}
    return values


def retire_content_links(db, content_id):
    """Keep unfinished queues and goal links usable while preserving past review logs."""
    from .models import Plan, PracticeSession

    for plan in db.scalars(select(Plan)):
        extra = dict(plan.extra or {})
        changed = False
        for key in ("related_question_ids", "related_note_ids", "related_content_ids"):
            if content_id in extra.get(key, []):
                extra[key] = [id for id in extra[key] if id != content_id]
                changed = True
        if changed:
            plan.extra = extra
    for session in db.scalars(
        select(PracticeSession).where(PracticeSession.status.in_(["active", "paused"]))
    ):
        if content_id not in session.question_ids:
            continue
        old_ids = list(session.question_ids)
        index = old_ids.index(content_id)
        kept = [id for id in old_ids if id != content_id]
        session.filters = {
            **session.filters,
            "removed_question_ids": list(
                dict.fromkeys([*session.filters.get("removed_question_ids", []), content_id])
            ),
        }
        session.question_ids = kept
        session.position = max(
            0, min(session.position - (1 if index < session.position else 0), len(kept) - 1)
        )
        if not kept:
            session.status = "completed"
            session.finished_at = utcnow()


def create_content(db, payload, reason="create"):
    if not isinstance(payload, ContentIn):
        payload = ContentIn.model_validate(payload)
    ensure_foreign(db, Category, payload.category_id)
    if payload.kind == "interview" and payload.visibility == "public" and reason != "publish-summary":
        raise HTTPException(422, "面试原始记录保持私有；请单独发布整理后的面试总结")
    values = payload.model_dump()
    values["extra"] = {k: v for k, v in values["extra"].items() if not k.startswith("_")}
    if reason == "publish-summary":
        values["extra"]["_published_summary"] = True
    ids = values.pop("attachment_ids")
    # SQLite may recycle its largest deleted rowid; historical JSON links must not bind to a new object.
    floor = db.get(SiteSetting, "purged_content_id_floor")
    if floor and db.bind.dialect.name == "sqlite":
        maximum = func.coalesce(func.max(Content.id), 0)
        values["id"] = select(
            case((maximum > int(floor.value), maximum), else_=int(floor.value)) + 1
        ).scalar_subquery()
    c = Content(**values)
    db.add(c)
    db.flush()
    attach_references(db, c, ids)
    register_tags(db, c.tags)
    db.flush()
    record_revision(db, c, reason)
    db.add(PersonalState(content_id=c.id))
    sync_legacy(db, c, create=True, reason=reason)
    index_content(db, c)
    audit(db, f"content.{reason}", c.kind, c.id, {"title": c.title})
    db.add(
        LearningEvent(
            kind="content_created",
            content_id=c.id,
            category_id=c.category_id,
            data={"kind": c.kind, "actor": "user", "origin": reason},
        )
    )
    return c


def update_content(db, c, payload, reason="save"):
    values = payload.model_dump(exclude_unset=True)
    expected = values.pop("version", None)
    if expected is not None and expected != c.version:
        raise HTTPException(
            409, {"message": "内容已在其他窗口更新，请重新加载", "current_version": c.version}
        )
    merged = snapshot(db, c)
    merged.update(values)
    try:
        checked = ContentIn.model_validate(merged)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_context=False)) from exc
    ensure_foreign(db, Category, checked.category_id)
    if c.kind == "interview" and checked.visibility == "public" and not c.extra.get("_published_summary"):
        raise HTTPException(422, "面试原始记录保持私有；请发布独立整理稿")
    private_metadata = {k: v for k, v in c.extra.items() if k.startswith("_")}
    for field, value in checked.model_dump().items():
        if field == "extra":
            value = {**{k: v for k, v in value.items() if not k.startswith("_")}, **private_metadata}
        if field != "attachment_ids":
            setattr(c, field, value)
    sync_legacy(db, c, reason=reason)
    c.version += 1
    c.updated_at = utcnow()
    attach_references(db, c, checked.attachment_ids)
    register_tags(db, c.tags)
    db.flush()
    record_revision(db, c, reason)
    index_content(db, c)
    audit(db, f"content.{reason}", c.kind, c.id, {"version": c.version})
    return c


def content_statement(
    db,
    kind=None,
    q="",
    category_id=None,
    tag=None,
    difficulty=None,
    favorite=None,
    wrong=None,
    status=None,
    visibility=None,
    deleted=False,
    public=False,
    mastery=None,
    frequency=None,
):
    stmt = select(Content).where(Content.deleted_at.is_not(None) if deleted else Content.deleted_at.is_(None))
    if kind:
        stmt = stmt.where(Content.kind == kind)
    if q.strip():
        condition = content_search_condition(db, q, public)
        aliases = [
            tag.name
            for tag in db.scalars(select(Tag))
            if q.strip().casefold() in {alias.casefold() for alias in tag.aliases}
        ]
        if aliases:
            condition = or_(
                condition,
                *(tag_condition(db, name, exact=True) for name in aliases),
            )
        stmt = stmt.where(condition)
    if category_id is not None:
        stmt = stmt.where(Content.category_id.in_(descendants(db, Category, category_id)))
    if tag:
        stmt = stmt.where(tag_condition(db, tag, exact=True))
    if difficulty:
        stmt = stmt.where(Content.difficulty == difficulty)
    if frequency is not None:
        stmt = stmt.where(Content.frequency == frequency)
    if not public and (favorite is not None or wrong is not None or mastery is not None):
        stmt = stmt.outerjoin(PersonalState, Content.id == PersonalState.content_id)
        if favorite is not None:
            stmt = stmt.where(func.coalesce(PersonalState.favorite, False).is_(favorite))
        if wrong is not None:
            stmt = stmt.where(func.coalesce(PersonalState.wrong, False).is_(wrong))
        if mastery is not None:
            stmt = stmt.where(func.coalesce(PersonalState.mastery, 0) == mastery)
    if status:
        stmt = stmt.where(Content.status == status)
    if visibility:
        stmt = stmt.where(Content.visibility == visibility)
    if public:
        allowed = [
            k
            for k in ("article", "note", "project", "question", "algorithm", "interview", "page")
            if module_open(db, k)
        ]
        stmt = stmt.where(
            Content.kind.in_(allowed),
            Content.status == "published",
            Content.visibility == "public",
            or_(Content.kind != "interview", Content.extra["_published_summary"].as_boolean().is_(True)),
        )
    return stmt


def list_content_data(
    db,
    kind=None,
    q="",
    category_id=None,
    tag=None,
    difficulty=None,
    favorite=None,
    wrong=None,
    status=None,
    visibility=None,
    deleted=False,
    page=1,
    page_size=30,
    sort="updated_at",
    public=False,
    mastery=None,
    frequency=None,
    question_state=None,
):
    stmt = content_statement(
        db,
        kind,
        q,
        category_id,
        tag,
        difficulty,
        favorite,
        wrong,
        status,
        visibility,
        deleted,
        public,
        mastery=mastery,
        frequency=frequency,
    )
    if question_state:
        stmt = stmt.where(Content.kind == "question")
        if question_state == "unpracticed":
            stmt = stmt.where(~select(ReviewLog.id).where(ReviewLog.content_id == Content.id).exists())
        else:
            stmt = stmt.where(
                ~select(AnswerEntry.id)
                .where(
                    AnswerEntry.question_id == Content.id,
                    AnswerEntry.answer_type.in_(["source", "ai"]),
                    AnswerEntry.status != "archived",
                )
                .exists()
            )
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = {
        "created_at": Content.created_at.desc(),
        "title": Content.title.asc(),
        "sort_order": Content.sort_order.asc(),
        "difficulty": case(
            (Content.difficulty == "easy", 0), (Content.difficulty == "medium", 1), else_=2
        ).asc(),
        "frequency": Content.frequency.desc(),
    }.get(sort, Content.updated_at.desc())
    if sort == "mastery" and not public:
        personal_mastery = (
            select(PersonalState.mastery)
            .where(PersonalState.content_id == Content.id)
            .correlate(Content)
            .scalar_subquery()
        )
        order = func.coalesce(personal_mastery, 0).asc()
    rows = db.scalars(
        stmt.order_by(Content.pinned.desc(), order, Content.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {"items": [content_view(db, c, public) for c in rows], "total": total}


@router.get("")
def list_contents(
    kind: str | None = None,
    q: str = Query("", max_length=200),
    category_id: int | None = None,
    tag: str | None = None,
    difficulty: str | None = None,
    favorite: bool | None = None,
    wrong: bool | None = None,
    status: str | None = None,
    visibility: str | None = None,
    deleted: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    sort: str = "updated_at",
    mastery: int | None = Query(None, ge=0, le=3),
    frequency: int | None = Query(None, ge=1, le=5),
    question_state: Literal["unpracticed", "missing"] | None = None,
    db: Session = Depends(get_db),
):
    return list_content_data(
        db,
        kind,
        q,
        category_id,
        tag,
        difficulty,
        favorite,
        wrong,
        status,
        visibility,
        deleted,
        page,
        page_size,
        sort,
        mastery=mastery,
        frequency=frequency,
        question_state=question_state,
    )


@router.post("", status_code=201)
def add_content(
    payload: ContentIn,
    db: Session = Depends(get_db),
    draft_id: Annotated[UUID | None, Header(alias="X-Margin-Draft-Id")] = None,
):
    if draft_id is not None:
        fingerprint = hashlib.sha256(json.dumps(payload.model_dump(), sort_keys=True).encode()).hexdigest()
        existing = db.get(ContentCreateReceipt, str(draft_id))
        if existing:
            content = db.get(Content, existing.content_id)
            if (
                existing.request_hash != fingerprint
                or content.version != existing.base_version
                or content.deleted_at
            ):
                raise HTTPException(
                    409, {"message": "此草稿已创建且内容发生变化，请保留本地修改", "content_id": content.id}
                )
            return content_view(db, content)
    c = create_content(db, payload)
    if draft_id is not None:
        db.add(
            ContentCreateReceipt(
                request_id=str(draft_id), request_hash=fingerprint, content_id=c.id, base_version=c.version
            )
        )
    db.commit()
    return content_view(db, c)


def markdown_export(c):
    front = (
        "---\n"
        + f"title: {json.dumps(c.title, ensure_ascii=False)}\nkind: {c.kind}\ntags: {json.dumps(c.tags, ensure_ascii=False)}\nvisibility: {c.visibility}\n---\n\n"
    )
    sections = [f"# {c.title}\n\n{c.body}"]
    for field, label in [
        ("answer", "标准答案"),
        ("oral_answer", "口述版"),
        ("explanation", "原理"),
        ("followups", "追问"),
        ("code", "代码"),
        ("personal_notes", "学习笔记"),
        ("pitfalls", "易错点"),
    ]:
        if getattr(c, field):
            sections.append(f"## {label}\n\n{getattr(c, field)}")
    if c.extra:
        sections.append(
            "## 扩展记录\n\n```json\n" + json.dumps(c.extra, ensure_ascii=False, indent=2) + "\n```"
        )
    return front + "\n\n".join(sections) + "\n"


@router.get("/export")
def export_contents(
    kind: str | None = None,
    category_id: int | None = None,
    format: str = "markdown",
    db: Session = Depends(get_db),
):
    contents = db.scalars(content_statement(db, kind=kind, category_id=category_id)).all()
    if format == "json":
        raw = json.dumps(
            {"version": 1, "items": [content_view(db, c) for c in contents]}, ensure_ascii=False, indent=2
        )
        return Response(
            raw,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="contents.json"'},
        )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for c in contents:
            name = re.sub(r"[^\w .-]", "_", c.title)[:100]
            archive.writestr(f"{c.kind}/{c.id}-{name}.md", markdown_export(c))
        referenced = set(
            db.scalars(
                select(AttachmentReference.attachment_id).where(
                    AttachmentReference.content_id.in_([c.id for c in contents])
                )
            )
        )
        from .files import attachment_path

        for id in referenced:
            a = db.get(Attachment, id)
            if a and attachment_path(a).is_file():
                archive.write(attachment_path(a), f"attachments/{a.id}-{a.name}")
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="contents-markdown.zip"'},
    )


@router.post("/batch")
def batch_contents(payload: BatchContent, db: Session = Depends(get_db)):
    allowed = {"category_id", "tags", "visibility", "status", "pinned", "sort_order"}
    if set(payload.changes) - allowed:
        raise HTTPException(422, "批量修改含不支持的字段")
    rows = [require_item(db, Content, id) for id in set(payload.ids)]
    for c in rows:
        if payload.action == "delete":
            c.deleted_at = utcnow()
            retire_content_links(db, c.id)
            index_content(db, c)
        elif payload.action == "restore":
            restore_item(db, c)
        else:
            update_content(db, c, ContentPatch.model_validate(payload.changes), reason="batch")
    audit(db, "content.batch", "content", details={"action": payload.action, "ids": payload.ids})
    db.commit()
    return {"updated": len(rows)}


@router.get("/{id}/revisions")
def revisions(id: int, db: Session = Depends(get_db)):
    require_item(db, Content, id)
    rows = db.scalars(
        select(ContentRevision).where(ContentRevision.content_id == id).order_by(ContentRevision.id.desc())
    ).all()
    return {"items": [serialize(r) for r in rows], "total": len(rows)}


@router.post("/{id}/restore/{revision_id}")
def restore_revision(
    id: int, revision_id: int, db: Session = Depends(get_db), expected_version: int | None = None
):
    c = require_item(db, Content, id)
    r = require_item(db, ContentRevision, revision_id)
    if r.content_id != id:
        raise HTTPException(404, "版本不存在")
    fields = {k: v for k, v in r.snapshot.items() if k != "kind"}
    warnings = []
    ids = set(fields.get("attachment_ids", [])) | inline_ids(fields)
    available = set(db.scalars(select(RevisionFile.attachment_id).where(RevisionFile.revision_id == r.id)))
    missing = ids - available
    if missing:
        fields = replace_unavailable(fields, missing)
        fields["attachment_ids"] = [i for i in fields.get("attachment_ids", []) if i not in missing]
        warnings.append("缺失的附件保留为占位链接：" + "、".join(f"#{i}" for i in sorted(missing)))
    if fields.get("category_id") is not None:
        category = db.get(Category, fields["category_id"])
        if category is None or category.created_at > r.created_at:
            fields["category_id"] = c.category_id
            warnings.append("历史分类已移除，保留当前分类")
    # Restoring old writing never implicitly publishes a now-private record.
    if (fields.get("visibility"), fields.get("status")) != (c.visibility, c.status):
        warnings.append("已沿用当前可见性和发布状态")
    fields.update(visibility=c.visibility, status=c.status, version=expected_version)
    update_content(db, c, ContentPatch.model_validate(fields), reason="restore-version")
    db.commit()
    return {**content_view(db, c), "restore_warnings": warnings}


@router.get("/{id}/export")
def export_content(id: int, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    return Response(
        markdown_export(c),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{c.kind}-{c.id}.md"'},
    )


@router.post("/{id}/duplicate", status_code=201)
def duplicate_content(id: int, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    payload = snapshot(db, c)
    payload.update({"title": c.title + "（副本）", "visibility": "private", "status": "draft"})
    result = create_content(db, ContentIn.model_validate(payload), reason="duplicate")
    db.commit()
    return content_view(db, result)


def restore_item(db, c):
    from .models import NotebookFolder, NoteLocation

    loc = db.get(NoteLocation, c.id)
    if loc and loc.folder_id and db.get(NotebookFolder, loc.folder_id).trash_batch:
        raise HTTPException(409, "请先在我的文档中恢复所属文件夹")
    c.deleted_at = None
    index_content(db, c)


@router.post("/{id}/restore-trash")
def restore_trash(id: int, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    restore_item(db, c)
    audit(db, "content.restore-trash", c.kind, id)
    db.commit()
    return content_view(db, c)


@router.delete("/{id}/purge")
def purge_content(id: int, confirm: bool = False, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    if not confirm or not c.deleted_at:
        raise HTTPException(409, "请先移入回收站，再确认永久删除")
    if db.bind.dialect.name == "sqlite":
        db.execute(text("DELETE FROM content_fts WHERE rowid=:id"), {"id": id})
    floor = db.get(SiteSetting, "purged_content_id_floor")
    if floor is None:
        db.add(SiteSetting(key="purged_content_id_floor", value=id))
    elif int(floor.value) < id:
        floor.value = id
    audit(db, "content.purge", c.kind, id)
    db.delete(c)
    db.commit()
    return {"ok": True}


@router.patch("/{id}/personal")
def update_personal(id: int, payload: PersonalPatch, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    state = db.get(PersonalState, id)
    if not state:
        state = PersonalState(content_id=id)
        db.add(state)
    for k, v in payload.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(state, k, v)
    audit(db, "content.personal", c.kind, id)
    db.commit()
    return content_view(db, c)


@router.get("/{id}")
def get_content(id: int, db: Session = Depends(get_db)):
    return content_view(db, require_item(db, Content, id))


@router.patch("/{id}")
def patch_content(id: int, payload: ContentPatch, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    update_content(db, c, payload)
    db.commit()
    return content_view(db, c)


@router.delete("/{id}")
def delete_content(id: int, db: Session = Depends(get_db)):
    c = require_item(db, Content, id)
    c.deleted_at = utcnow()
    retire_content_links(db, c.id)
    index_content(db, c)
    audit(db, "content.delete", c.kind, id)
    db.commit()
    return {"ok": True}
