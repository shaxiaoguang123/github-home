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
from sqlalchemy import MetaData, Table, create_engine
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
            ]
        )
        tasks = Table("tasks", MetaData(), autoload_with=engine)
        db.execute(
            tasks.insert().values(
                title="Study",
                body="",
                plan_id=6,
                content_id=23,
                status="todo",
                priority="medium",
                estimated_minutes=25,
                sort_order=0,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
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
    # V3 appends one nullable FK. Assert every original field and its empty initial value.
    prior["tasks"] = [(*row, None) for row in prior["tasks"]]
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


def test_upgrade_backfills_only_surviving_source_references(tmp_path):

    from app.answer_models import AnswerRevision
    from app.models import ImportJob, utcnow

    path = tmp_path / "before.sqlite3"
    migrate(path, "0006_research")
    engine = create_engine("sqlite:///" + str(path))
    with Session(engine) as db:
        q = Content(kind="question", title="A historic question")
        linked = Content(kind="question", title="An old link without surviving ranges")
        a = Attachment(
            name="source.txt", storage_key="source.txt", mime_type="text/plain", size=1, sha256="a" * 64
        )
        db.add_all([q, linked, a])
        db.flush()
        j = ImportJob(attachment_id=a.id, status="imported", result_ids=[q.id, linked.id])
        # Build the historical fixture against its actual schema, independent of later ORM fields.
        entries = Table("answer_entries", MetaData(), autoload_with=engine)
        eid = db.execute(
            entries.insert().values(
                question_id=q.id,
                answer_type="source",
                origin_kind="document",
                label="imported",
                current_revision=1,
                preferred=False,
                locked=False,
                status="draft",
                visibility="private",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        ).inserted_primary_key[0]
        db.add(j)
        db.flush()
        ref = {
            "document_id": j.id,
            "document_version": "f" * 32,
            "question_block_ids": ["p001-b001"],
            "block_ids": ["p002-b002"],
        }
        db.add(
            AnswerRevision(
                answer_entry_id=eid,
                revision_number=1,
                body_md="the answer",
                created_by="import",
                provenance=ref,
            )
        )
        db.commit()
        qid = q.id
    engine.dispose()
    migrate(path, SCHEMA_VERSION)
    with sqlite3.connect(path) as conn:
        values = conn.execute(
            "select question_id,document_version,question_block_ids,answer_block_ids,citations"
            " from question_document_sources"
        ).fetchall()
        assert len(values) == 1
        assert values[0][:2] == (qid, "f" * 32)
        assert json.loads(values[0][2]) == ["p001-b001"] and json.loads(values[0][3]) == ["p002-b002"]
        assert json.loads(values[0][4]) == []
        assert conn.execute("select count(*) from contents").fetchone() == (2,)
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_rehearse_on_copy_and_reject_corrupt_upload(tmp_path):
    path = tmp_path / "workspace.sqlite3"
    with zipfile.ZipFile(io.BytesIO(old_archive(path))) as archive:
        original = archive.read("uploads/fixture.txt")
    migrate(path, "0007_question_sources")
    before = snapshot(path)
    uploads = tmp_path / "uploads"
    uploads.mkdir(exist_ok=True)
    attachment = uploads / "fixture.txt"
    attachment.write_bytes(original)
    command = [sys.executable, "scripts/v3_rehearse.py", str(tmp_path)]
    subprocess.run(command, cwd=ROOT, capture_output=True, check=True)
    attachment.write_bytes(b"!" * len(original))
    result = subprocess.run(command, cwd=ROOT, capture_output=True)
    assert result.returncode and b"checksum mismatch" in result.stderr
    assert snapshot(path) == before
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT version_num FROM alembic_version").fetchone() == ("0007_question_sources",)
