from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app import ai, ai_config
from app.ai_models import Dispatch
from app.main import app
from app.ocr_worker import process_job


@pytest.fixture
def candidate_demo(admin_client, db):
    c = admin_client
    registry = dict(
        providers=[
            dict(
                id="review-service",
                name="test reviewer",
                protocol="openai_responses",
                base_url="http://localhost:9981",
                credential_ref="none",
            )
        ],
        models=[dict(id="reviewer", provider_id="review-service", model_id="reviewer")],
        roles={"review": "reviewer"},
    )
    ai_config.put_private(db, "ai_registry", registry)
    db.commit()
    filename = "source.md"
    text = "Explain external merge sort.\n\nSequential input and output.\n\nExplain a ring buffer.\n\nWrap offsets."
    uploaded = c.post("/api/import", files={"file": (filename, text.encode(), "text/markdown")})
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    process_job(jid)
    ir = c.get(f"/api/import/{jid}/ir").json()
    path = f"/api/v2/import/{jid}/review"
    audit = f"/api/v3/imports/{jid}/candidate-audit"
    q1, a1, q2, a2 = [b["id"] for b in ir["blocks"]]
    started = c.post(path, json={"document_version": ir["document_version"]}).json()
    editable = [
        dict(id=q, title=title, question_block_ids=[q], answer_block_ids=[a], answer=answer)
        for q, a, title, answer in (
            (q1, a1, "Explain external merge sort.", "Sequential input and output."),
            (q2, a2, "Explain a ring buffer.", "Wrap offsets."),
        )
    ]
    review = c.patch(path, json=dict(expected_draft_revision=started["version"], drafts=editable)).json()
    protected = c.post(
        f"/api/import/{jid}/confirm",
        json=dict(
            idempotency_key=str(uuid4()),
            expected_draft_revision=review["version"],
            items=[dict(draft_id=q2, action="create_question")],
        ),
    ).json()["created_question_ids"][0]
    profile = c.get("/api/ai/config").json()["active_profiles"]["reviewer"]
    return jid, path, audit, q1, a1, protected, editable[0], profile


def test_candidate_audit_can_rerun_a_successful_step_and_resume_only_one_result(
    admin_client, candidate_demo, db, monkeypatch,
):
    c = admin_client
    jid, path, audit, qid, aid, protected, editable, profile = candidate_demo
    review = c.get(path).json()
    request = dict(candidate=qid, revision=review["version"], operation="attempt-1", profile=profile)
    guest = TestClient(app)
    try:
        assert guest.get(audit, params={"candidate": qid}).status_code == 401
        assert guest.post(audit, json=request).status_code == 401
    finally:
        guest.close()
    assert c.post(audit, json={**request, "profile": "0" * 64}).status_code == 409
    first = c.post(audit, json=request).json()["job_id"]
    assert c.post(audit, json=request).json() == {"job_id": first}
    assert c.post(audit, json={**request, "operation": "attempt-other"}).status_code == 409
    calls = []

    def respond(profile, prompt, unit, **kw):
        item, = unit["candidates"]
        assert item["id"] == qid and item["stem"] == [qid] and item["answer"] == [aid]
        assert item["next_block_is_question"] is True
        assert all(text != "Wrap offsets." for _, text in item["blocks"])
        assert prompt["group"] == "import_quality" and prompt["audit_protocol"] == 2
        calls.append(item["saved"]["title"])
        if len(calls) == 2:
            raise ai.ai_provider.ProviderError("http_502")
        verdict = "review" if len(calls) == 1 else "accept"
        return dict(verdicts=[dict(id=qid, decision=verdict, reason=f"Assessment {len(calls)}")]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    assert ai.run_next() and not ai.run_next()
    assert c.get(path).json()["drafts"] == review["drafts"]
    updated = c.patch(
        path,
        json=dict(expected_draft_revision=review["version"], drafts=[{**editable, "title": "Revised title"}]),
    ).json()
    assert c.post(f"{audit}/{first}/adopt").status_code == 409
    assert c.get(audit, params={"candidate": qid}).json()[0]["current"] is False

    second = c.post(
        audit, json={**request, "revision": updated["version"], "operation": "attempt-2"}
    ).json()["job_id"]
    assert ai.run_next()
    failed, old = c.get(audit, params={"candidate": qid}).json()
    assert failed["id"] == second and failed["error"] == "result_unknown"
    assert old["id"] == first and old["result"]["decision"] == "review"
    resend = f"/api/v3/ai/jobs/{second}/resend"
    assert c.post(resend, json=dict(attempt=failed["attempt"], confirm_possible_charge=False)).status_code == 409
    assert c.post(resend, json=dict(attempt=failed["attempt"], confirm_possible_charge=True)).is_success
    assert c.get(audit, params={"candidate": qid}).json()[0]["prior_slot_seconds"] > 0
    assert not ai.run_next()
    db.execute(update(Dispatch).where(Dispatch.job_id == second).values(expires=0))
    db.commit()
    assert ai.run_next() and not ai.run_next()
    assert calls == ["Explain external merge sort.", "Revised title", "Revised title"]
    assert c.get(path).json()["drafts"] == updated["drafts"]
    adoption = f"{audit}/{second}/adopt"
    assert c.post(adoption).json() == c.post(adoption).json() == {"job_id": second}
    fresh = c.get(path).json()
    adopted, = fresh["drafts"]
    assert adopted["manual_audit_job"] == second
    assert adopted["audit"]["decision"] == "accept" and adopted["certainty"] == "review"
    for key in ("title", "question_block_ids", "answer_block_ids", "answer", "format_id", "category_id", "tags"):
        assert adopted[key] == updated["drafts"][0][key]
    assert c.get(audit, params={"candidate": qid}).json()[0]["current"] is True
    assert c.get(f"/api/import/{jid}").json()["result_ids"] == [protected]


@pytest.mark.parametrize("changed", ["before_send", "while_running"])
def test_candidate_audit_cannot_apply_an_outdated_snapshot(admin_client, candidate_demo, monkeypatch, changed):
    c = admin_client
    _, path, audit, qid, _, _, editable, profile = candidate_demo
    review = c.get(path).json()
    response = c.post(
        audit, json=dict(candidate=qid, revision=review["version"], operation="stale-check", profile=profile)
    )
    response.raise_for_status()
    job = response.json()["job_id"]
    called = []

    def edit():
        r = c.patch(
            path,
            json=dict(expected_draft_revision=review["version"], drafts=[{**editable, "answer": "Owner draft"}]),
        )
        r.raise_for_status()

    def respond(*args, **kw):
        called.append(True)
        edit()
        return dict(verdicts=[dict(id=qid, decision="accept", reason="Old material")]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    if changed == "before_send":
        edit()
    assert ai.run_next()
    result = c.get(f"/api/ai/jobs/{job}").json()
    if changed == "before_send":
        assert not called and result["error_code"] == "source_changed"
    else:
        assert called and result["results"][0]["validation"] == "superseded"
    assert c.post(f"{audit}/{job}/adopt").status_code == 409
    row, = c.get(path).json()["drafts"]
    assert row["answer"] == "Owner draft" and "audit" not in row
