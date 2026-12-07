import json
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


def add_review_source(c, qid, answer, *, action):
    r = c.post(
        "/api/import",
        files={"file": ("another-source.md", f"Explain a ring buffer.\n\n{answer}".encode(), "text/markdown")},
    )
    r.raise_for_status()
    jid = r.json()["id"]
    process_job(jid)
    ir = c.get(f"/api/import/{jid}/ir").json()
    q, a = [b["id"] for b in ir["blocks"]]
    path = f"/api/v2/import/{jid}/review"
    initial = c.post(path, json={"document_version": ir["document_version"]}).json()
    review = c.patch(
        path,
        json=dict(
            expected_draft_revision=initial["version"],
            drafts=[dict(id=q, title="Explain a ring buffer.", question_block_ids=[q], answer_block_ids=[a], answer=answer)],
        ),
    ).json()
    c.post(
        f"/api/import/{jid}/confirm",
        json=dict(
            idempotency_key=str(uuid4()),
            expected_draft_revision=review["version"],
            items=[dict(draft_id=q, action=action, target_question_id=qid, expected_duplicate_id=qid)],
        ),
    ).raise_for_status()
    return jid


def review_url(c, qid, jid):
    sources = c.get(f"/api/answers/{qid}/document-sources").json()["items"]
    sid = next(s["id"] for s in sources if s["document_id"] == jid)
    return f"/api/v3/answers/{qid}/document-sources/{sid}/audit"


def test_saved_source_review_replays_only_selected_answer_even_after_import_is_stopped(
    admin_client, candidate_demo, monkeypatch,
):
    c = admin_client
    jid, _, draft_path, _, _, qid, _, profile = candidate_demo
    other = add_review_source(c, qid, "Other document: use a contiguous fixed capacity.", action="append_source_answer")
    c.post(
        f"/api/v3/answers/{qid}", json=dict(kind="personal", label="Own", body_md="Private personal recollection.")
    ).raise_for_status()
    project = c.post("/api/content", json=dict(kind="project", title="Local project fixture")).json()["id"]
    c.post(
        f"/api/v3/answers/{qid}",
        json=dict(kind="project", label="Project", project_ids=[project], body_md="Private project implementation."),
    ).raise_for_status()
    key = f"file:{jid}"
    preview = c.get("/api/v3/imports/control/preview", params={"key": key}).json()
    c.post(
        "/api/v3/imports/control",
        json=dict(key=key, action="cancel", expected_revision=preview["revision"],
                  preview_hash=preview["preview_hash"], idempotency_key=str(uuid4())),
    ).raise_for_status()
    q_url, a_url = f"/api/content/{qid}", f"/api/answers/{qid}"
    original = c.get(q_url).json()
    initial_answers = c.get(a_url).json()
    initial_import = c.get(f"/api/import/{jid}").json()
    path = review_url(c, qid, jid)
    before = c.get(path).json()
    assert before["jobs"] == []
    source_entry = before["versions"]["answer_entry_id"]
    assert source_entry and before["versions"]["answer_version"] == 1
    assert c.get(review_url(c, qid, other)).json()["versions"]["answer_entry_id"] != source_entry
    wrong = c.post("/api/content", json=dict(kind="question", title="Unrelated question")).json()["id"]
    assert c.get(path.replace(f"/answers/{qid}/", f"/answers/{wrong}/")).status_code == 404
    guest = TestClient(app)
    try:
        assert guest.get(path).status_code == 401
        assert guest.post(path, json=dict(expected=before["expected"], profile=profile, operation="private-1")).status_code == 401
    finally:
        guest.close()
    calls = []

    def respond(_profile, prompt, unit, **kw):
        candidate, = unit["candidates"]
        assert candidate["has_linked_answer"] is True and len(candidate["answer"]) == 1
        assert candidate["saved"]["title"] == original["title"]
        assert "Wrap offsets." in [text for _, text in candidate["blocks"]]
        assert not any(text in json.dumps(unit) for text in ("Other document", "Private personal", "Private project"))
        calls.append(candidate["saved"]["answer"])
        assert prompt["group"] == "import_quality"
        return dict(verdicts=[dict(id=candidate["id"], decision="accept", reason="Only this source was reviewed.")]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    request = dict(expected=before["expected"], profile=profile, operation="source-first")
    assert c.post(path, json={**request, "profile": "0" * 64}).status_code == 409
    first = c.post(path, json=request).json()["job_id"]
    assert c.post(path, json=request).json()["job_id"] == first
    assert ai.run_next() and not ai.run_next()
    assert c.get(a_url).json() == initial_answers
    assert c.get(path).json()["jobs"][0]["current"] is True
    assert c.post(f"{draft_path}/{first}/adopt").status_code == 409
    revised = "Advance the read and write offsets modulo the fixed capacity."
    c.post(f"{a_url}/entries/{source_entry}/revisions", json=dict(expected_revision=1, body_md=revised)).raise_for_status()
    history = c.get(path).json()
    old, = history["jobs"]
    assert old["current"] is False and old["versions"]["answer_version"] == 1
    assert history["versions"]["answer_version"] == 2
    assert c.post(path, json={**request, "operation": "use-old-snapshot"}).status_code == 409
    changed_answers = c.get(a_url).json()
    next_request = {**request, "expected": history["expected"], "operation": "source-second"}
    second = c.post(path, json=next_request).json()["job_id"]
    assert ai.run_next() and not ai.run_next()
    result, old = c.get(path).json()["jobs"]
    assert result["current"] and result["id"] == second and result["versions"]["answer_version"] == 2
    assert old["id"] == first and old["current"] is False
    assert calls == ["Wrap offsets.", revised]
    assert c.get(q_url).json() == original and c.get(a_url).json() == changed_answers
    assert c.get(f"/api/import/{jid}").json()["result_ids"] == initial_import["result_ids"]


def test_source_audit_never_substitutes_a_linked_question_answer_from_another_document(
    admin_client, candidate_demo, monkeypatch,
):
    c = admin_client
    _, _, _, _, _, qid, _, profile = candidate_demo
    jid = add_review_source(c, qid, "This document was linked without adopting its answer.", action="link_existing")
    path = review_url(c, qid, jid)
    scope = c.get(path).json()
    assert scope["versions"]["has_original_answer"] and scope["versions"]["answer_entry_id"] is None

    def respond(_profile, _prompt, unit, **kw):
        row, = unit["candidates"]
        assert row["answer"] and row["saved"]["answer"] == "" and not row["has_linked_answer"]
        assert "Wrap offsets" not in json.dumps(unit)
        return dict(verdicts=[dict(id=row["id"], decision="review", reason="No answer is linked.")]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    c.post(path, json=dict(expected=scope["expected"], profile=profile, operation="unbound-source")).raise_for_status()
    assert ai.run_next()
    assert c.get(path).json()["jobs"][0]["result"]["decision"] == "review"


@pytest.mark.parametrize("changed", ["before_send", "while_running"])
def test_saved_source_review_guards_a_changed_answer_version(admin_client, candidate_demo, monkeypatch, changed):
    c = admin_client
    jid, _, _, _, _, qid, _, profile = candidate_demo
    path = review_url(c, qid, jid)
    scope = c.get(path).json()
    response = c.post(path, json=dict(expected=scope["expected"], profile=profile, operation="changed-source"))
    response.raise_for_status()

    def edit():
        entry = scope["versions"]["answer_entry_id"]
        c.post(
            f"/api/answers/{qid}/entries/{entry}/revisions",
            json=dict(expected_revision=1, body_md="Maintained in the question library."),
        ).raise_for_status()

    calls = []

    def respond(_profile, _prompt, unit, **kw):
        calls.append(True)
        edit()
        return dict(verdicts=[dict(id=unit["candidates"][0]["id"], decision="accept", reason="Older answer.")]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    if changed == "before_send":
        edit()
    assert ai.run_next()
    result = c.get(f"/api/ai/jobs/{response.json()['job_id']}").json()
    if changed == "before_send":
        assert not calls and result["error_code"] == "source_changed"
    else:
        assert calls == [True] and result["results"][0]["validation"] == "superseded"
    latest = c.get(path).json()
    assert latest["versions"]["answer_version"] == 2 and not latest["jobs"][0]["current"]
