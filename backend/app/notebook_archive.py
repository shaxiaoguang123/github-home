"""Portable Markdown directories. Read ZIP members in memory, never extract their paths."""

import io
import json
import posixpath
import re
import stat
import zipfile
from pathlib import PurePosixPath
from urllib.parse import quote, unquote

from fastapi import Depends, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from .content import create_content
from .db import get_db
from .files import attachment_path, store_upload
from .models import Attachment, Content, NotebookFolder, NoteLocation
from .notebooks import kinds, router
from .schemas import ContentIn

LIMIT = 100 * 1024 * 1024
IMAGE = re.compile(r"(!\[[^\]\n]*\]\()([^\s)]+)")
LOCAL = re.compile(r"/api/files/(\d+)/download")


def safe(name):
    return re.sub(r'[\x00-\x1f/\\:*?"<>|]', "_", name).strip(" .")[:65] or "未命名"


@router.get("/archive")
def export_tree(folder: int | None = None, db: Session = Depends(get_db)):
    folders = {
        f.id: f for f in db.scalars(select(NotebookFolder).where(NotebookFolder.trash_batch.is_(None)))
    }
    if folder and folder not in folders:
        raise HTTPException(404, "目录不存在")
    paths = {folder: ""}
    todo = [folder]
    out = io.BytesIO()
    size = 0
    assets = {}
    titles = {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        while todo:
            pid = todo.pop()
            for f in folders.values():
                if f.parent_id == pid and f.id not in paths:
                    paths[f.id] = paths[pid] + safe(f.name) + f"~{f.id}/"
                    titles[paths[f.id].rstrip("/")] = f.name
                    z.writestr(paths[f.id], b"")
                    todo.append(f.id)

        def replace(m):
            nonlocal size
            match = LOCAL.fullmatch(m[2])
            if not match:
                return m[0]
            aid = int(match[1])
            if aid not in assets:
                a = db.get(Attachment, aid)
                if not a or not a.mime_type.startswith("image/") or not attachment_path(a).is_file():
                    raise HTTPException(409, "引用图片缺失，请先检查附件")
                size += a.size
                if size > LIMIT:
                    raise HTTPException(413, "请分目录导出")
                assets[aid] = f"_images/{aid}" + attachment_path(a).suffix
                z.write(attachment_path(a), assets[aid])
            return m[1] + quote(posixpath.relpath(assets[aid], prefix or "."))

        stmt = (
            select(Content, NoteLocation.folder_id)
            .outerjoin(NoteLocation, Content.id == NoteLocation.content_id)
            .where(Content.kind.in_(kinds), Content.deleted_at.is_(None))
        )
        for c, pid in db.execute(stmt):
            if pid not in paths:
                continue
            prefix = paths[pid]
            body = IMAGE.sub(replace, c.body).encode()
            size += len(body)
            if size > LIMIT or len(z.filelist) >= 4999:
                raise HTTPException(413, "请分目录导出")
            filename = prefix + safe(c.title) + f"~{c.id}.md"
            titles[filename] = c.title
            z.writestr(filename, body)
        z.writestr(".margin-names.json", json.dumps(titles, ensure_ascii=False))
    return Response(
        out.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=notes.zip"},
    )


@router.post("/archive")
async def import_tree(file: UploadFile, folder: int | None = None, db: Session = Depends(get_db)):
    if folder and (not db.get(NotebookFolder, folder) or db.get(NotebookFolder, folder).trash_batch):
        raise HTTPException(404, "目录不存在")
    raw = await file.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise HTTPException(413, "压缩包过大")
    written = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = z.infolist()
            if len(entries) > 5000 or sum(i.file_size for i in entries) > LIMIT:
                raise ValueError
            names = set()
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if (
                    not path.parts
                    or path.is_absolute()
                    or ".." in path.parts
                    or "\\" in entry.filename
                    or ":" in entry.filename
                    or entry.filename in names
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.flag_bits & 1
                ):
                    raise ValueError
                names.add(entry.filename)
            titles = json.loads(z.read(".margin-names.json")) if ".margin-names.json" in names else {}
            if not isinstance(titles, dict) or not all(isinstance(v, str) for v in titles.values()):
                raise ValueError
            dirs = {".": folder}
            images = {}
            count = 0
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if not entry.is_dir() and path.suffix.lower() != ".md":
                    continue
                current = PurePosixPath(".")
                for part in (path if entry.is_dir() else path.parent).parts:
                    parent = dirs[str(current)]
                    current = current / part
                    if str(current) not in dirs:
                        name = titles.get(str(current), part)
                        if (
                            not name
                            or len(name) > 120
                            or name in (".", "..")
                            or any(c in name for c in "/\\\x00")
                        ):
                            raise ValueError
                        f = NotebookFolder(name=name, parent_id=parent)
                        db.add(f)
                        db.flush()
                        dirs[str(current)] = f.id
                if entry.is_dir():
                    continue
                text = z.read(entry).decode("utf-8-sig")
                if "\x00" in text or LOCAL.search(text):
                    raise ValueError
                for match in IMAGE.finditer(text):
                    url = match[2]
                    if url.startswith(("https://", "http://")):
                        continue
                    target = posixpath.normpath(posixpath.join(str(path.parent), unquote(url)))
                    if target not in names or not target.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                        raise ValueError
                    if target not in images:
                        a = await store_upload(
                            db,
                            UploadFile(io.BytesIO(z.read(target)), filename=PurePosixPath(target).name),
                            created_paths=written,
                        )
                        if not a.mime_type.startswith("image/"):
                            raise ValueError
                        images[target] = a.id

                def replace(m):
                    target = posixpath.normpath(posixpath.join(str(path.parent), unquote(m[2])))
                    return m[1] + f"/api/files/{images[target]}/download" if target in images else m[0]

                note = create_content(
                    db,
                    ContentIn(
                        kind="note",
                        title=titles.get(entry.filename, path.stem),
                        body=IMAGE.sub(replace, text),
                    ),
                )
                db.add(NoteLocation(content_id=note.id, folder_id=dirs[str(path.parent)]))
                count += 1
            if not count and len(dirs) == 1:
                raise ValueError
        db.commit()
        return {"count": count}
    except Exception as exc:
        db.rollback()
        for path in written:
            path.unlink(missing_ok=True)
        if isinstance(exc, HTTPException):
            raise
        if isinstance(exc, (ValueError, zipfile.BadZipFile, NotImplementedError, RuntimeError)):
            raise HTTPException(422, "请检查 ZIP 路径、Markdown 编码和本地图片，未导入任何内容") from exc
        raise
