import hashlib

import pytest
from sqlalchemy import func, select

from app import ingestion
from app.answer_models import AnswerEntry, AnswerRevision
from app.document_ir import read_ir
from app.ingestion import assigned
from app.models import Content, ReviewCard
from app.ocr_worker import process_job
from app.v2_models import ImportReview


@pytest.fixture
def document(admin_client, db):
    data = b"1. Why RAII?\nAcquire in constructor.\nRelease in destructor.\n2. What is a mutex?"
    response = admin_client.post("/api/import", files={"file": ("questions.md", data, "text/markdown")})
    jid = response.json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    assert hashlib.sha256(data).hexdigest() == ir["file_sha256"]
    ids = [b["id"] for b in ir["blocks"]]
    units = ingestion.chunk_units(ir, [], "standard")
    result = {
        "questions": [
            {"question": ids[0], "answers": [{"start": ids[1], "end": ids[2]}]},
            {"question": ids[3], "answers": []},
        ]
    }
    from types import SimpleNamespace

    job = SimpleNamespace(
        payload={"import_id": jid, "document_version": ir["document_version"], "expected_revision": 0},
        units=units,
    )
    ingestion.finish_extraction(db, job, [result])
    db.commit()
    return jid, ir, ids


def test_partial_confirm_replay_and_conflict(admin_client, db, document):
    jid, ir, ids = document

    def confirm(data):
        return admin_client.post(f"/api/import/{jid}/confirm", json=data)

    rev = admin_client.get(f"/api/v2/import/{jid}/review").json()["version"]
    data = {
        "items": [{"draft_id": ids[0], "action": "create_question"}],
        "expected_draft_revision": rev,
        "idempotency_key": "first",
    }
    r = confirm(data)
    assert r.status_code == 200, r.text
    assert r.json()["remaining_draft_count"] == 1
    assert confirm(data).json() == r.json()
    assert confirm({**data, "items": [{"draft_id": ids[3], "action": "skip"}]}).status_code == 409
    assert confirm({**data, "idempotency_key": "stale"}).status_code == 409
    rev = admin_client.get(f"/api/v2/import/{jid}/review").json()["version"]
    last = confirm(
        {
            **data,
            "idempotency_key": "second",
            "expected_draft_revision": rev,
            "items": [{"draft_id": ids[3], "action": "create_question"}],
        }
    )
    assert last.status_code == 200, last.text
    assert last.json()["created_answer_ids"] == []
    assert db.scalar(select(func.count()).select_from(Content)) == 2
    assert db.scalar(select(func.count()).select_from(AnswerEntry)) == 1
    assert db.scalar(select(func.count()).select_from(ReviewCard)) == 0
    revision = db.scalar(select(AnswerRevision))
    assert revision.provenance["block_ids"] == ids[1:3]
    assert revision.provenance["file_sha256"] == ir["file_sha256"]
    assert revision.provenance["raw_text"] == "Acquire in constructor.\nRelease in destructor."


def test_range_assignment_guards_and_continuation():
    unit = {"primary_block_ids": ["p002-b001", "p002-b002"], "categories": []}
    output = {
        "questions": [{"question": "p001-b003", "answers": [{"start": "p002-b001", "end": "p002-b002"}]}]
    }
    assert assigned(unit, output, "p001-b003")[0][0]["answer_block_ids"] == unit["primary_block_ids"]
    with pytest.raises(ValueError):
        assigned(unit, output)
    with pytest.raises(ValueError):
        assigned(
            unit,
            {**output, "ignored": [{"start": "p002-b001", "end": "p002-b001", "reason": "header"}]},
            "p001-b003",
        )


def test_private_note_deduplicated(admin_client, document, db):
    jid, ir, ids = document
    payload = {"kind": "article", "title": "Notes", "document_version": ir["document_version"]}
    path = f"/api/v2/import/{jid}/content"
    first = admin_client.post(path, json=payload)
    assert first.status_code == 200, first.text
    assert first.json() == admin_client.post(path, json=payload).json()
    c = db.get(Content, first.json()["id"])
    assert (c.visibility, c.status) == ("private", "draft")
    assert ir["blocks"][1]["raw_text"] in c.body
    assert db.get(ImportReview, jid).drafts


@pytest.mark.parametrize(
    "path",
    [
        "/ai/config",
        "/ai/config/export",
        "/ai/jobs",
        "/ai/prompts",
        "/v2/projects/1",
        "/v2/projects/1/evidence",
        "/v2/projects/1/training",
        "/v2/import/1/review",
        "/answers/1",
        "/answers/1/reflections",
        "/import/1/ir",
    ],
)
def test_v2_private_routes(client, path):
    assert client.get("/api" + path).status_code in (401, 403, 404)
