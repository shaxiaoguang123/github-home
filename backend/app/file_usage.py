"""Resolve local attachment links in user content and its retained revisions."""

import json
import re

from sqlalchemy import select

from .models import Attachment, RevisionFile

FILE_URL = re.compile(r"/api/files/(\d+)/download")
PROFILE_FIELDS = ("avatar", "logo", "favicon")


def inline_ids(value):
    return {int(n) for n in FILE_URL.findall(json.dumps(value, ensure_ascii=False))}


def profile_ids(settings):
    return {
        key: int(match[1])
        for key in PROFILE_FIELDS
        if (match := FILE_URL.fullmatch(str(settings.get(key, ""))))
    }


def record_files(db, revision, ids, *, answer=False):
    if not ids:
        return
    db.flush()
    known = db.scalars(select(Attachment.id).where(Attachment.id.in_(ids)))
    field = "answer_revision_id" if answer else "revision_id"
    db.add_all(RevisionFile(attachment_id=fid, **{field: revision.id}) for fid in known)


def replace_unavailable(value, missing):
    if isinstance(value, str):
        return FILE_URL.sub(lambda m: f"#missing-attachment-{m[1]}" if int(m[1]) in missing else m[0], value)
    if isinstance(value, list):
        return [replace_unavailable(v, missing) for v in value]
    if isinstance(value, dict):
        return {k: replace_unavailable(v, missing) for k, v in value.items()}
    return value
