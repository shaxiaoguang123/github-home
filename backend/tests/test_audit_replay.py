from uuid import uuid4

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import ai, ai_config
from app.ai_models import AIJob, Dispatch
from app.main import app
from app.ocr_worker import process_job

QA = [
    (
        "How does reference counting know when to reclaim an object?",
        "Reclaim an object when its reference count falls to zero.",
    ),
    ("What does round-robin scheduling do?", "It gives runnable jobs time slices in rotation."),
    ("Why are checksums included in packets?", "A checksum helps detect corrupted data."),
    (
        "Where does the operating system store open file handles?",
        "Handles are indexed in a per-process descriptor table.",
    ),
    ("What is a write-ahead log used for?", "A WAL records changes before applying them to the data files."),
]


@pytest.fixture
def audited(admin_client, db, monkeypatch):
    c = admin_client
    ai_config.put_private(
        db,
        "ai_registry",
        dict(
            providers=[
                dict(
                    id="p",
                    name="review fixture",
                    protocol="openai_responses",
                    base_url="http://localhost:9981",
                    credential_ref="none",
                )
            ],
            models=[dict(id="m", provider_id="p", model_id="m")],
            roles=dict(text="m", review="m"),
        ),
    )
    db.commit()
    profile = c.get("/api/ai/config").json()["active_profiles"]["m"]
    content = "\n\n".join(f"{i}. {q}\n\nA: {a}" for i, (q, a) in enumerate(QA, 1))
    up = c.post(
        "/api/v3/imports",
        params=dict(batch=str(uuid4()), model="m", profile=profile, reviewer="m", reviewer_profile=profile),
        files={"file": ("audit-round.md", content.encode(), "text/markdown")},
    )
    up.raise_for_status()
    jid = up.json()["id"]
    process_job(jid)

    def model(profile, prompt, unit, **kwargs):
        if prompt["group"] == "qa_extraction":
            texts = {text: bid for bid, text in unit["blocks"]}
            return dict(
                questions=[
                    dict(
                        question=next(bid for text, bid in texts.items() if q in text),
                        answers=[dict(start=texts["A: " + a], end=texts["A: " + a])],
                        category_id=None,
                        new_category="Computer Science",
                        certainty="high",
                        rationale="Explicit source labels",
                    )
                    for q, a in QA
                ]
            ), {}
        return dict(
            verdicts=[
                dict(
                    id=item["id"],
                    decision="review"
                    if any(QA[1][0] in raw for bid, raw in item["blocks"] if bid == item["id"])
                    else "accept",
                    reason="Original check",
                )
                for item in unit["candidates"]
            ]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", model)
    while ai.run_next():
        pass
    db.expire_all()
    audit = db.scalar(select(AIJob).where(AIJob.kind == "import_audit"))
    assert audit and len(audit.results) == 2 and len(audit.units[0]["candidates"]) == 4
    records = c.get(f"/api/import/{jid}").json()
    assert len(records["result_ids"]) == 4, records
    path = f"/api/v2/import/{jid}/review"
    review = c.get(path).json()
    assert len(review["drafts"]) == 1
    first = {item["id"]: item for item in audit.units[0]["candidates"]}
    confirmed = {
        q: next(r["id"] for r in records["result_items"] if q in r["title"]) for q, _ in QA if q != QA[1][0]
    }
    return jid, path, audit.id, first, confirmed, review


def read_opinions(c, jid, job):
    return c.get(f"/api/v3/imports/{jid}/units/{job}/0").json()["audit_replay_result"]


def library(c, question):
    result = c.get(f"/api/answers/{question}")
    result.raise_for_status()
    return result.json()["entries"]


def test_replay_does_not_resend_prior_semantic_comparison(admin_client, audited, db, monkeypatch):
    jid, _, original, _, _, _ = audited
    old = db.get(AIJob, original)
    first, *tail = old.units
    candidate, *other_candidates = first["candidates"]
    old.units = [{**first, "candidates": [
        {**candidate, "related_questions": [{"id": 123, "title": "unrelated-private-title", "stem": "secret-stem"}]},
        *other_candidates,
    ]}, *tail]
    old.prompt_snapshot = {**old.prompt_snapshot, "semantic_duplicates": True}
    db.commit()
    path = f"/api/v3/imports/{jid}/units/{original}/0/audit-replay"
    expected = admin_client.get(path).json()["plan"]["expected"]
    response = admin_client.post(path, json={"expected": expected, "operation": str(uuid4())})
    response.raise_for_status()
    job = db.get(AIJob, response.json()["job_id"])
    assert "related_questions" not in str(job.units)
    assert "unrelated-private-title" not in str(job.units) and "secret-stem" not in str(job.units)
    assert not job.prompt_snapshot.get("semantic_duplicates")
    seen = []

    def model(_profile, _prompt, unit, **_kwargs):
        seen.append(unit)
        return {"verdicts": [dict(id=row["id"], decision="accept", reason="Original source")
                             for row in unit["candidates"]]}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", model)
    assert ai.run_next() and not ai.run_next()
    assert len(seen) == 1 and "related_questions" not in str(seen)


def test_review_replay_uses_current_draft_and_exact_confirmed_source(admin_client, audited, db, monkeypatch):
    c = admin_client
    jid, review_path, original, group, confirmed, review = audited
    first, *tail = list(group)
    old_draft = review["drafts"][0]
    assert old_draft["id"] == tail[0]
    r = c.patch(
        review_path,
        json={
            "expected_draft_revision": review["version"],
            "drafts": [
                {k: old_draft[k] for k in ("id", "title", "question_block_ids", "answer_block_ids")}
                | {"answer": "Edited Markdown explanation from the owner."}
            ],
        },
    )
    r.raise_for_status()
    edited = r.json()
    qid = confirmed[QA[0][0]]
    other_answers = [
        dict(kind="source", label="Unrelated source", body_md="Do not use this alternate reference."),
        dict(
            kind="personal", label="Owner's private answer", body_md="The model must not receive this answer."
        ),
    ]
    for body in other_answers:
        c.post(f"/api/v3/answers/{qid}", json=body).raise_for_status()

    unit = f"/api/v3/imports/{jid}/units/{original}/0"
    path = unit + "/audit-replay"
    initial = c.get(path).json()
    plan = initial["plan"]
    assert not initial["skipped"] and len(plan["questions"]) == 4
    assert [q["kind"] for q in plan["questions"]] == ["stored", "draft", "stored", "stored"]
    assert plan["questions"][0]["versions"]["answer_version"] == 1
    assert c.get(unit).json()["audit_replays"] == []
    op = {"expected": plan["expected"], "operation": str(uuid4())}
    guest = TestClient(app)
    try:
        assert guest.get(path).status_code == 401
        assert guest.post(path, json=op).status_code == 401
    finally:
        guest.close()
    csrf = c.headers.pop("X-CSRF-Token")
    assert c.post(path, json=op).status_code == 403
    c.headers["X-CSRF-Token"] = csrf
    response = c.post(path, json=op)
    response.raise_for_status()
    created = response.json()["job_id"]
    assert c.post(path, json=op).json() == {"job_id": created}
    assert c.post(path, json={**op, "operation": str(uuid4())}).status_code == 409
    assert c.get(unit).json()["audit_replays"][0]["id"] == created
    assert c.get(f"/api/v3/imports/{jid}/units/{created}/0/audit-replay").status_code == 409
    before = c.get(f"/api/import/{jid}").json()
    earlier = c.get(unit).json()["result"]
    count = len(db.scalars(select(Dispatch.id)).all())
    correct_answer = next(x for x in library(c, qid) if QA[0][1] in x["current"]["body_md"])
    sent = []

    def model(profile, prompt, sent_unit, **kwargs):
        assert prompt["group"] == "import_quality"
        items = sent_unit["candidates"]
        assert [q["id"] for q in items] == list(group)
        assert items[0]["saved"]["answer"] == "A: " + QA[0][1]
        assert items[1]["saved"]["answer"] == "Edited Markdown explanation from the owner."
        assert "The model must not receive" not in str(sent_unit)
        assert "Do not use this alternate reference" not in str(sent_unit)
        assert QA[4][1] not in str(sent_unit)
        c.post(
            f"/api/answers/{qid}/entries/{correct_answer['id']}/revisions",
            json=dict(expected_revision=1, body_md="Owner maintained the binding during the request."),
        ).raise_for_status()
        sent.append([r["id"] for r in items])
        return dict(
            verdicts=[dict(id=r["id"], decision="accept", reason="Current group opinion") for r in items]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", model)
    assert ai.run_next() and not ai.run_next()
    assert sent == [list(group)]
    opinions = read_opinions(c, jid, created)
    assert len(opinions["verdicts"]) == len(opinions["previous"]) == 4
    assert opinions["stale"] == [first]
    assert db.get(AIJob, created).results[0]["stale_candidates"] == [first]
    assert len(db.scalars(select(Dispatch.id)).all()) == count + 1
    assert c.get(unit).json()["result"] == earlier
    assert c.get(review_path).json()["drafts"] == edited["drafts"]
    assert c.get(f"/api/import/{jid}").json()["result_ids"] == before["result_ids"]
    assert len(library(c, qid)) == 3


def test_replay_guards_approval_or_dispatch_when_selected_source_changes(
    admin_client, audited, db, monkeypatch
):
    c = admin_client
    jid, review_path, original, group, confirmed, review = audited
    qid = confirmed[QA[0][0]]
    entry = library(c, qid)[0]["id"]
    url = f"/api/answers/{qid}/entries/{entry}/revisions"
    path = f"/api/v3/imports/{jid}/units/{original}/0/audit-replay"
    expected = c.get(path).json()["plan"]["expected"]
    c.post(url, json=dict(expected_revision=1, body_md="Locally revised evidence.")).raise_for_status()
    assert c.post(path, json=dict(expected=expected, operation=str(uuid4()))).status_code == 409

    current = c.get(path).json()["plan"]
    assert current["questions"][0]["versions"]["answer_version"] == 2
    queued = c.post(path, json=dict(expected=current["expected"], operation=str(uuid4())))
    queued.raise_for_status()
    qjob = queued.json()["job_id"]
    c.post(url, json=dict(expected_revision=2, body_md="An edit before dispatch.")).raise_for_status()
    calls = []
    monkeypatch.setattr(ai.ai_provider, "generate", lambda *a, **kw: calls.append(a))
    assert ai.run_next() and not ai.run_next()
    assert not calls and not db.scalar(select(Dispatch.id).where(Dispatch.job_id == qjob))
    assert db.get(AIJob, qjob).error_code == "source_changed"
    opinion = read_opinions(c, jid, qjob)
    assert not opinion["verdicts"]
    assert opinion["questions"][0]["versions"]["answer_version"] == 2
    assert c.get(review_path).json()["drafts"] == review["drafts"]
    assert len(c.get(f"/api/import/{jid}").json()["result_ids"]) == 4
