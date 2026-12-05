"""Export the selected reference and its inline images only. Never traverse private project links."""

import hashlib
import io
import json
import re
import zipfile

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .answer_models import AnswerEntry
from .answers import entries_stmt
from .auth import require_admin
from .db import get_db
from .files import attachment_path
from .models import Attachment, Category, Content, ImportJob
from .notebook_archive import IMAGE, LIMIT, LOCAL, safe

router = APIRouter(prefix="/api/v3", dependencies=[Depends(require_admin)])


def archive(db, ids):
    out = io.BytesIO()
    manifest = []
    assets = {}
    size = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:

        def image(m):
            nonlocal size
            local = LOCAL.fullmatch(m[2])
            if not local:
                raise HTTPException(409, "存在站外或无法打包的图片，请先改为站内附件")
            aid = int(local[1])
            if aid not in assets:
                a = db.get(Attachment, aid)
                if (
                    not a
                    or a.mime_type not in ("image/png", "image/jpeg", "image/webp")
                    or not attachment_path(a).is_file()
                ):
                    raise HTTPException(409, "图片不可用，未导出")
                size += a.size
                if size > LIMIT:
                    raise HTTPException(413, "请分批导出")
                raw = attachment_path(a).read_bytes()
                if hashlib.sha256(raw).hexdigest() != a.sha256:
                    raise HTTPException(409, "图片校验失败")
                assets[aid] = f"assets/{aid}." + a.mime_type.split("/")[1]
                z.writestr(assets[aid], raw)
            return m[1] + assets[aid]

        for q in db.scalars(
            select(Content)
            .where(Content.id.in_(ids), Content.kind == "question", Content.deleted_at.is_(None))
            .order_by(Content.id)
        ):
            pair = db.execute(
                entries_stmt(q.id)
                .where(AnswerEntry.answer_type.in_(["source", "ai"]), AnswerEntry.status != "archived")
                .order_by(
                    AnswerEntry.preferred.desc(),
                    (AnswerEntry.status == "approved").desc(),
                    AnswerEntry.id.desc(),
                )
            ).first()
            text = "# " + q.title + "\n\n" + q.body
            if pair:
                e, r = pair
                text += (
                    "\n\n## "
                    + ("来源答案" if e.answer_type == "source" else "AI 参考答案")
                    + ("（草稿）" if e.status == "draft" else "")
                    + "\n\n"
                    + r.body_md
                )
            # Preserve literal Markdown examples inside fenced code.
            fence = None
            lines = []
            for line in text.splitlines(keepends=True):
                marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
                if marker:
                    if not fence:
                        fence = marker[1]
                    elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                        fence = None
                lines.append(line if fence or marker else IMAGE.sub(image, line))
            body = "".join(lines).encode()
            size += len(body)
            if size > LIMIT or len(z.filelist) >= 4999:
                raise HTTPException(413, "请分批导出")
            filename = safe(q.title) + f"~{q.id}.md"
            z.writestr(filename, body)
            manifest.append(
                dict(
                    id=q.id,
                    file=filename,
                    category=db.scalar(select(Category.name).where(Category.id == q.category_id)),
                    tags=q.tags,
                    reference=pair[0].answer_type if pair else None,
                )
            )
        if not manifest:
            raise HTTPException(404, "没有可导出的题目")
        z.writestr("index.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return Response(
        out.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=questions.zip", "Cache-Control": "no-store"},
    )


@router.get("/questions/{qid}/export")
def export_one(qid: int, db: Session = Depends(get_db)):
    return archive(db, [qid])


@router.get("/imports/{jid}/export")
def export_file(jid: int, db: Session = Depends(get_db)):
    f = db.get(ImportJob, jid)
    return archive(db, f.result_ids if f else [])


@router.get("/imports/batches/{batch}/export")
def export_batch(batch: str, db: Session = Depends(get_db)):
    from .imports import batch_files

    return archive(db, [qid for f in batch_files(db, batch) for qid in f.result_ids])
