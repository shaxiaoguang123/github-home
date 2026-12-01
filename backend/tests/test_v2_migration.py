"""Migrate and restore an actual V1 database containing study history and a file."""

import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import zipfile

from fsrs import Card
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.backup import SCHEMA_VERSION, V1_TABLES, restore_backup, validate_backup
from app.config import DB_PATH, ROOT, UPLOAD_DIR
from app.models import (
    Attachment,
    AttachmentReference,
    Category,
    Content,
    PersonalState,
    Plan,
    PracticeAnswer,
    PracticeSession,
    ReviewCard,
    ReviewLog,
    Task,
    utcnow,
)


def migrate(path, revision):
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", revision],
        cwd=ROOT,
        env={**os.environ, "WORKSPACE_DATA_DIR": str(path.parent), "DATABASE_URL": f"sqlite:///{path}"},
        capture_output=True,
        check=True,
    )


def snapshot(path):
    with sqlite3.connect(path) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        return {t: con.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall() for t in V1_TABLES}


def old_archive(path):
    migrate(path, "0001_initial")
    engine = create_engine(f"sqlite:///{path}")
    raw = b"original fixture, private"
    with Session(engine) as db:
        db.add(Category(id=4, name="C++"))
        db.flush()
        q = Content(
            id=23,
            kind="question",
            title="RAII?",
            body="Explain scope",
            answer="release resources",
            category_id=4,
            oral_answer="scope end",
            followups="What about exceptions?",
            explanation="unwind",
            personal_notes="my private notes",
            visibility="public",
            status="published",
        )
        a = Attachment(
            id=9,
            name="fixture.txt",
            storage_key="fixture.txt",
            mime_type="text/plain",
            size=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
        )
        card = Card()
        db.add_all([q, a, Plan(id=6, title="Plan"), PracticeSession(id=11, question_ids=[23])])
        db.flush()
        db.add_all(
            [
                AttachmentReference(attachment_id=9, content_id=23),
                ReviewCard(content_id=23, card=card.to_dict(), due=card.due),
                ReviewLog(content_id=23, rating=3, due_after=utcnow(), answer="recall"),
                PersonalState(content_id=23, mastery=2),
                PracticeAnswer(session_id=11, content_id=23, answer="practice"),
                Task(title="Study", plan_id=6, content_id=23),
            ]
        )
        db.commit()
    engine.dispose()
    with sqlite3.connect(path) as con:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    buf = io.BytesIO()
    files = {"database.sqlite3": path.read_bytes(), "uploads/fixture.txt": raw}
    manifest = {
        "format": "folio-workspace",
        "version": 1,
        "schema_version": "0001_initial",
        "files": [
            {"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in files.items()
        ],
    }
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(manifest))
    return buf.getvalue()


def test_upgrade_and_restore_v1(tmp_path):
    path = tmp_path / "old.sqlite3"
    archive = old_archive(path)
    prior = snapshot(path)
    assert validate_backup(archive)["schema_version"] == "0001_initial"
    migrate(path, "head")
    migrate(path, "head")
    assert snapshot(path) == prior
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT question_id,origin_kind,visibility FROM answer_entries").fetchall() == [
            (23, "legacy_unverified", "public")
        ]
        assert con.execute("SELECT revision_number,body_md FROM answer_revisions").fetchall() == [
            (1, "release resources")
        ]
    assert restore_backup(archive)["ok"]
    assert (UPLOAD_DIR / "fixture.txt").read_bytes() == b"original fixture, private"
    with sqlite3.connect(DB_PATH) as con:
        assert con.execute("SELECT version_num FROM alembic_version").fetchone() == (SCHEMA_VERSION,)
        assert con.execute("SELECT COUNT(*) FROM answer_entries").fetchone() == (1,)
    restored = snapshot(DB_PATH)
    assert all(prior[t] == restored[t] for t in prior if t != "audit_logs")


def test_backup_requires_private_import_snapshot(admin_client, db):
    import pytest
    from fastapi import HTTPException

    from app.backup import BACKUP_DIR, create_backup
    from app.document_ir import read_ir
    from app.ocr_worker import process_job

    job = admin_client.post("/api/import", files={"file": ("sample.md", b"1. Q\nAnswer: A")}).json()["id"]
    process_job(job)
    ir = read_ir(db, job)
    complete = BACKUP_DIR / create_backup()["filename"]
    assert validate_backup(complete.read_bytes())["version"] == 2
    path = UPLOAD_DIR / f"import-{job}" / (ir["document_version"] + ".json")
    path.unlink()
    invalid = BACKUP_DIR / create_backup()["filename"]
    with pytest.raises(HTTPException) as exc:
        validate_backup(invalid.read_bytes())
    assert exc.value.status_code == 422
