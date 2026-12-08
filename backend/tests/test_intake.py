import hashlib
import io
import zipfile
from uuid import uuid4

import pytest
from sqlalchemy import select

from app import ai, ai_config
from app.ai_models import AIJob, Dispatch
from app.intake import CHUNK
from app.models import Content
from app.ocr_worker import process_job
from app.v2_models import IntakePart


def install_model(c, db, url="http://localhost:9981"):
    registry = dict(
        providers=[
            dict(id="p", name="test", protocol="openai_responses", base_url=url, credential_ref="none")
        ],
        models=[dict(id="m", provider_id="p", model_id="m")],
        roles={"text": "m"},
    )
    ai_config.put_private(db, "ai_registry", registry)
    db.commit()
    return c.get("/api/ai/config").json()["active_profiles"]["m"]


def test_semantic_review_requires_authorized_reviewer_and_survives_manifest(admin_client, db):
    c = admin_client
    profile = install_model(c, db)
    raw = b"Why is a mutex useful?\nIt protects a critical section."
    batch = str(uuid4())
    base = "/api/v3/imports"
    manifest = dict(
        batch=batch,
        files=[dict(name="study.txt", size=len(raw), sha256=hashlib.sha256(raw).hexdigest())],
        automatic=dict(model="m", profile=profile, semantic_duplicates=True),
    )
    assert c.post(base + "/batches", json=manifest).status_code == 422
    assert c.post(base, params={"batch": batch, "model": "m", "profile": profile, "semantic_duplicates": True},
                  files={"file": ("study.txt", raw, "text/plain")}).status_code == 422
    manifest["automatic"].update(reviewer="m", reviewer_profile=profile)
    row = c.post(base + "/batches", json=manifest)
    assert row.is_success, row.text
    uploaded = c.post(
        base, params=dict(batch=batch, model="m", profile=profile, reviewer="m", reviewer_profile=profile,
                          semantic_duplicates=True),
        headers={"X-Intake-File": str(row.json()[0]["id"])}, files={"file": ("study.txt", raw, "text/plain")},
    )
    assert uploaded.is_success, uploaded.text
    process_job(uploaded.json()["id"])
    task = db.scalar(select(AIJob).where(AIJob.kind == "extract"))
    assert task.payload["request"]["semantic_duplicates"] is True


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
    batch_path = base + "/batches/" + manifest["batch"]
    initial = c.get(batch_path).json()
    assert initial["files"] == [] and initial["uploads"] == [row]
    assert initial["state"] == "等待上传" and initial["remaining_uploads"] == 1
    assert c.post(batch_path + "/withdraw?preview=true").status_code == 409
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
    held = c.get(batch_path).json()
    assert held["state"] == "暂停派发"
    assert held["uploads"][0]["received"] == CHUNK
    assert held["remaining_uploads"] == 1 and not held["files"]
    assert part(CHUNK, b"end").is_success
    result = c.post(path + "/finish").json()
    assert result["status"] == "queued"
    assert c.get(base + f"/{result['id']}/stages").json()["scopes"][-1]["state"] == "paused"
    assert c.post(path + "/finish").json()["id"] == result["id"]
    assert c.get(base + "/uploads").json() == []
    assert not db.scalar(select(IntakePart))


@pytest.mark.parametrize("upload", ["chunks", "multipart"])
def test_saved_manifest_can_finish_locally_after_model_changes(admin_client, db, monkeypatch, upload):
    c = admin_client
    old = install_model(c, db)
    base = "/api/v3/imports"
    batch = str(uuid4())
    name = "preserve-source.md"
    raw = b"# Explain idempotent writes\n\nAn operation can be safely repeated.\n"
    sha = hashlib.sha256(raw).hexdigest()
    manifest = dict(
        batch=batch,
        files=[dict(name=name, size=len(raw), sha256=sha)],
        automatic=dict(model="m", profile=old),
    )
    row = c.post(base + "/batches", json=manifest).json()[0]
    path = base + f"/uploads/{row['id']}"
    data = {"file": (name, raw, "text/markdown")}
    if upload == "chunks":
        c.put(path + "/part", params=dict(offset=0, sha256=sha), files=data).raise_for_status()
    new = install_model(c, db, "http://localhost:52011/v1")
    assert old != new
    assert c.post(base + "/batches", json=manifest).json()[0]["id"] == row["id"]
    assert c.post(base + "/batches", json={**manifest, "batch": str(uuid4())}).status_code == 409
    assert c.post(base, params=dict(batch=batch, model="m", profile=old), files=data).status_code == 409

    def finish():
        if upload == "chunks":
            return c.post(path + "/finish")
        return c.post(
            base,
            headers={"X-Intake-File": str(row["id"])},
            params=dict(batch=batch, model="m", profile=old),
            files=data,
        )

    original = finish()
    original.raise_for_status()
    fid = original.json()["id"]
    repeated = finish().json()
    assert repeated["id"] == fid and repeated["duplicate"] is False
    assert c.get(base + "/uploads").json() == []
    process_job(fid)
    stored = c.get(f"/api/import/{fid}").json()
    assert stored["status"] == "ready" and "Explain idempotent writes" in stored["raw_text"]
    assert "模型授权已失效" in stored["error"]
    assert not db.scalar(select(AIJob.id)) and not db.scalar(select(Dispatch.id))
    assert not ai.run_next()

    sent = []

    def generate(profile, prompt, unit, **kwargs):
        sent.append(profile["provider"]["base_url"])
        return {"questions": []}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    analyze = f"/api/v2/import/{fid}/analyze"
    assert c.post(analyze, json=dict(model_id="m")).status_code == 409
    assert c.post(analyze, json=dict(model_id="m", model_profile=old)).status_code == 409
    assert c.post(analyze, json=dict(model_id="unavailable", model_profile=new)).status_code == 422
    assert c.get(f"/api/import/{fid}").json()["error"] == stored["error"]
    c.post(analyze, json=dict(model_id="m", model_profile=new)).raise_for_status()
    assert ai.run_next() and not ai.run_next()
    assert sent == ["http://localhost:52011/v1"]
    updated = c.get(f"/api/import/{fid}").json()
    assert updated["error"] == ""
    assert updated["options"]["document_version"] == stored["options"]["document_version"]


def test_batch_distinguishes_child_scope_and_duplicate_receipt(admin_client):
    c = admin_client
    base = "/api/v3/imports"
    batch = str(uuid4())

    def file(name):
        return {"file": (name, name.encode(), "text/plain")}

    original = c.post("/api/import", files=file("already.txt")).json()["id"]
    files = [
        dict(name=name, size=len(name), sha256=hashlib.sha256(name.encode()).hexdigest())
        for name in ("held.txt", "free.txt", "already.txt")
    ]
    items = c.post(base + "/batches", json=dict(batch=batch, files=files)).json()
    ids = [
        c.post("/api/import", headers={"X-Intake-File": str(item["id"])}, files=file(item["name"])).json()[
            "id"
        ]
        for item in items
    ]
    assert ids[2] == original
    scope_key = f"file:{ids[0]}"
    c.post(
        base + "/control",
        json=dict(key=scope_key, action="pause", expected_revision=0, idempotency_key=str(uuid4())),
    ).raise_for_status()
    state = c.get(base + "/batches/" + batch).json()
    assert [file["id"] for file in state["files"]] == ids[:2]
    assert state["state"] == "处理中" and state["paused_files"] == 1
    assert state["scope"]["state"] == "active" and state["duplicates"] == 1
    assert state["uploads"][-1]["import_id"] == original and state["uploads"][-1]["duplicate"]
    process_job(ids[1])
    state = c.get(base + "/batches/" + batch).json()
    assert state["state"] == "有文件暂停" and state["paused_files"] == 1 and state["active"]

    pre = c.get(base + "/control/preview", params=dict(key=scope_key)).json()
    c.post(
        base + "/control",
        json=dict(
            key=scope_key,
            action="cancel",
            expected_revision=pre["revision"],
            preview_hash=pre["preview_hash"],
            idempotency_key=str(uuid4()),
        ),
    ).raise_for_status()
    state = c.get(base + "/batches/" + batch).json()
    assert state["state"] == "部分完成" and state["stopped_files"] == 1 and not state["active"]
    original_file = c.get(f"/api/import/{original}").json()
    assert original_file["status"] == "queued" and len(original_file["scopes"]) == 1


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
    profile = install_model(c, db)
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
        params=dict(batch=str(uuid4()), model="m", profile=profile),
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
