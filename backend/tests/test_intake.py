import hashlib
import io
import zipfile
from uuid import uuid4

import pytest
from sqlalchemy import select

from app import ai, ai_config
from app.intake import CHUNK
from app.models import Content
from app.ocr_worker import process_job
from app.v2_models import IntakePart


def test_resume_exact_file_and_repeat_finish(admin_client, db):
    c = admin_client
    content = b"x" * CHUNK + b"end"

    def digest(x):
        return hashlib.sha256(x).hexdigest()

    base = "/api/v3/imports"
    manifest = dict(
        batch=str(uuid4()), files=[dict(name="study.txt", size=len(content), sha256=digest(content))]
    )
    row = c.post(base + "/batches", json=manifest).json()[0]
    assert c.post(base + "/batches", json=manifest).json() == [row]
    # A batch may be held before its first file finishes uploading.
    key = "batch:" + manifest["batch"]
    assert c.get(base + "/control/preview", params={"key": key}).json()["files"] == 0
    assert c.post(
        base + "/control",
        json=dict(key=key, action="pause", expected_revision=0, idempotency_key=str(uuid4())),
    ).is_success
    path = base + "/uploads/" + str(row["id"])

    def part(offset, raw, checksum=None):
        return c.put(
            path + "/part",
            params=dict(offset=offset, sha256=checksum or digest(raw)),
            files={"file": ("part", raw)},
        )

    assert part(CHUNK, b"end").status_code == 409
    assert part(0, content[:CHUNK], "0" * 64).status_code == 422
    for _ in range(2):
        assert part(0, content[:CHUNK]).json()["received"] == CHUNK
    assert c.post(path + "/finish").status_code == 409
    assert c.get(base + "/uploads").json()[0]["received"] == CHUNK
    assert part(CHUNK, b"end").is_success
    result = c.post(path + "/finish").json()
    assert result["status"] == "queued"
    assert c.get(base + f"/{result['id']}/stages").json()["scopes"][-1]["state"] == "paused"
    assert c.post(path + "/finish").json()["id"] == result["id"]
    assert c.get(base + "/uploads").json() == []
    assert not db.scalar(select(IntakePart))


def test_export_excludes_private_answers(admin_client):
    c = admin_client
    q = c.post("/api/content", json=dict(kind="question", title="Code?", body="~~~cpp\nint x;\n~~~")).json()[
        "id"
    ]
    c.post(
        f"/api/v3/answers/{q}", json=dict(kind="personal", label="private", body_md="DO NOT EXPORT")
    ).raise_for_status()
    archive = c.get(f"/api/v3/questions/{q}/export")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        assert len(z.namelist()) == 2
        assert b"DO NOT EXPORT" not in b"".join(z.read(n) for n in z.namelist())
        assert b"~~~cpp" in z.read(z.namelist()[0])


@pytest.mark.parametrize("link", ["none", "citation", "answer_key"])
def test_complete_text_sections_are_independent_of_other_unknown_blocks(admin_client, db, monkeypatch, link):
    c = admin_client
    registry = dict(
        providers=[
            dict(
                id="p",
                name="test",
                protocol="openai_responses",
                base_url="http://localhost:9981",
                credential_ref="none",
            )
        ],
        models=[dict(id="m", provider_id="p", model_id="m")],
        roles={"text": "m"},
    )
    ai_config.put_private(db, "ai_registry", registry)
    db.commit()
    questions = ["What is a weak reference?", "What remains unresolved?", "How does a queue preserve order?"]
    first_answer = "It does not own the object."
    if link == "citation":
        first_answer += " (See the previous question.)"
    data = "\n\n".join(
        title + "\n--------------------------------" + "\n\n" + body
        for title, body in zip(
            questions,
            [first_answer, "This gap needs review.", "First in, first out."],
            strict=True,
        )
    )
    if link == "answer_key":
        data += "\n\nAnswer key\n\nA detached answer could belong to any of the questions."
    uploaded = c.post(
        "/api/v3/imports",
        params=dict(
            batch=str(uuid4()), model="m", profile=c.get("/api/ai/config").json()["active_profiles"]["m"]
        ),
        files={"file": ("sections.txt", data, "text/plain")},
    )
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    process_job(jid)

    def extract(profile, prompt, unit, **kwargs):
        first, rule1, answer1, skipped, rule2, gap, last, rule3, answer3, *_ = unit["primary_block_ids"]
        assert unit["source_layout_ids"] == [rule1, rule2, rule3]
        if link == "answer_key":
            assert "source_question_ids" not in unit
        else:
            assert unit["source_question_ids"] == [first, skipped, last]
        return dict(
            questions=[
                dict(
                    question=first,
                    title_end=rule1,
                    answers=[dict(start=answer1, end=answer1)],
                    new_category="Programming",
                    certainty="high",
                    rationale="Source heading",
                ),
                dict(
                    question=last,
                    answers=[dict(start=rule3, end=answer3)],
                    new_category="Programming",
                    certainty="high",
                    rationale="Source heading",
                ),
            ]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next() and not ai.run_next()
    ids = c.get(f"/api/import/{jid}").json()["result_ids"]
    review = c.get(f"/api/v2/import/{jid}/review").json()
    assert len([b for b in review["ignored"] if b["reason"] == "source_layout"]) == 3
    if link == "answer_key":
        assert ids == []
        assert all("page_unassigned" in d["auto_hold"]["reasons"] for d in review["drafts"])
    else:
        expected = questions[::2]
        if link == "citation":
            expected = questions[2:]
            assert review["drafts"][0]["title"] == questions[0]
            assert "page_unassigned" in review["drafts"][0]["auto_hold"]["reasons"]
        assert [db.get(Content, ident).title for ident in ids] == expected
        assert len(review["unassigned"]) == 2
