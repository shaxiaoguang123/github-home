import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from app import ai, ai_config, scheduling
from app.ai_models import Dispatch
from app.db import SessionLocal


def install(db):
    ai_config.put_private(
        db,
        "ai_registry",
        dict(
            providers=[
                dict(
                    id=p,
                    name=p,
                    base_url=f"http://localhost:{port}",
                    protocol="openai_responses",
                    credential_ref="none",
                )
                for p, port in [("local-api", 8101), ("local-api2", 8102)]
            ],
            models=[dict(id=p, provider_id=p, model_id="sample") for p in ("local-api", "local-api2")],
            roles={"text": "local-api2"},
        ),
    )
    db.commit()


def test_authored_headings_with_distinct_anchors_are_held(admin_client, db, monkeypatch):
    from uuid import uuid4

    from app.ocr_worker import process_job

    install(db)
    profile = admin_client.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    source = "\n---\n".join(
        f"###### What happens when the deadline expires? {{#question-{i}}}\n\n"
        "<details><summary><b>答案</b></summary>\n<p>\n"
        + "Explanation " * 250 + "\n</p>\n</details>\n"
        for i in (1, 2)
    )
    response = admin_client.post(
        "/api/v3/imports", params=dict(batch=str(uuid4()), model="local-api2", profile=profile, parallel=True),
        files={"file": ("anchors.md", source.encode(), "text/markdown")},
    )
    assert response.is_success
    jid = response.json()["id"]
    process_job(jid)

    def respond(_, prompt, unit, **kwargs):
        return {"questions": [dict(question=bid, new_category="Systems", certainty="high", rationale="Source")
                              for bid in unit["source_question_ids"]]}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    for _ in range(10):
        if not ai.run_next():
            break
    else:
        pytest.fail("Import did not finish")
    assert not admin_client.get(f"/api/import/{jid}").json()["result_ids"]
    drafts = admin_client.get(f"/api/v2/import/{jid}/review").json()["drafts"]
    assert len(drafts) == 2
    assert all("same_batch_similar" in d["auto_hold"]["reasons"] for d in drafts)


def queue(db, p="local-api2"):
    j = ai.enqueue(
        db,
        kind="inspect",
        role="text",
        model_id=p,
        prompt_group="content_normalization",
        payload={},
        units=[{"sample": 1}],
    )
    db.commit()
    return j


url = "/api/v3/ai/providers/local-api2/scheduling"


def test_runtime_private(client):
    assert client.get("/api/v3/ai/runtime").status_code == 401
    assert client.put(url, json={"expected_revision": 0}).status_code == 401


def test_admission_and_live_decrease(admin_client, db, monkeypatch):
    install(db)
    c = admin_client
    assert c.put(url.replace("api2", "api"), json=dict(expected_revision=0, limit=19)).status_code == 422
    assert c.put(url, json=dict(expected_revision=0, limit=2)).is_success
    assert c.put(url, json=dict(expected_revision=0, limit=3)).status_code == 409
    jobs = [queue(db) for _ in range(3)]
    ready = threading.Barrier(3)
    release = threading.Event()

    def respond(*a, **kw):
        ready.wait(8)
        assert release.wait(10)
        return {"body_md": "saved"}, {"tokens": 3}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    with ThreadPoolExecutor(2) as pool:
        work = [pool.submit(ai.run_next) for _ in range(2)]
        try:
            ready.wait(8)
            assert not ai.run_next()
            view = c.put(url, json=dict(expected_revision=1, limit=1)).json()
            assert view["inflight"] == 2 and view["effective"] == 1
            assert not ai.run_next()
        finally:
            release.set()
        assert all(f.result() for f in work)
    db.expire_all()
    assert [j.status for j in jobs] == ["completed", "completed", "queued"]


def test_replay_saved_without_second_call(db, monkeypatch):
    install(db)
    j = queue(db)
    calls = []

    def generate(*a, **kw):
        calls.append(1)
        return {"body_md": "retained"}, {"tokens": 3}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    with monkeypatch.context() as m:
        m.setattr(ai, "apply_saved", lambda _: None)
        assert ai.run_next()
    with SessionLocal.begin() as other:
        ai.recover_expired(other, startup=True)
    assert ai.run_next()
    db.refresh(j)
    assert calls == [1] and j.status == "completed" and j.results[0]["body_md"] == "retained"


def test_unknown_resend_is_scoped(admin_client, db, monkeypatch):
    install(db)
    j = queue(db)

    def lose(*a, **kw):
        raise ai.ai_provider.ProviderError("timeout")

    monkeypatch.setattr(ai.ai_provider, "generate", lose)
    assert ai.run_next() and not ai.run_next()
    db.refresh(j)
    assert j.error_code == "result_unknown"
    path = f"/api/v3/ai/jobs/{j.id}/resend"
    assert (
        admin_client.post(path, json=dict(attempt=j.attempt + 1, confirm_possible_charge=True)).status_code
        == 409
    )
    data = dict(attempt=j.attempt, confirm_possible_charge=True)
    assert admin_client.post(path, json=data).is_success
    assert admin_client.post(path, json=data).status_code == 409
    monkeypatch.setattr(ai.ai_provider, "generate", lambda *a, **k: ({"body_md": "ok"}, {}))
    assert ai.run_next()
    db.refresh(j)
    assert j.status == "completed" and len(j.runs) == 2


@pytest.mark.parametrize("error_code", ["http_502", "http_503"])
@pytest.mark.parametrize("invalid_at_provider", [False, True])
def test_unknown_response_does_not_consume_format_repair(
    admin_client, db, monkeypatch, error_code, invalid_at_provider
):
    install(db)
    job = queue(db)
    outcomes = []

    def respond(*_args, **_kwargs):
        outcomes.append(1)
        if len(outcomes) == 1:
            raise ai.ai_provider.ProviderError(error_code)
        if len(outcomes) == 2:
            if invalid_at_provider:
                raise ai.ai_provider.ProviderError("invalid_output")
            return {"body_md": []}, {}
        return {"body_md": "repaired"}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    assert ai.run_next() and not ai.run_next()
    db.refresh(job)
    assert job.error_code == "result_unknown"
    admin_client.post(
        f"/api/v3/ai/jobs/{job.id}/resend",
        json=dict(attempt=job.attempt, confirm_possible_charge=True),
    ).raise_for_status()
    assert ai.run_next()
    db.refresh(job)
    assert job.status == "queued" and len(job.results) == 0
    assert ai.run_next() and not ai.run_next()
    db.refresh(job)
    assert job.status == "completed" and job.results == [{"body_md": "repaired"}]
    assert len(outcomes) == 3


def test_cooldown_isolated_and_shared_cap(admin_client, db, monkeypatch):
    install(db)
    c = admin_client
    assert c.put(url, json=dict(expected_revision=0, limit=8, automatic=True)).is_success
    first = queue(db)
    second = queue(db, "local-api")

    def run(profile, *a, **kw):
        if profile["provider"]["id"] == "local-api2":
            raise ai.ai_provider.ProviderError("rate_limited", 35)
        return {"body_md": "ok"}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", run)
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    db.expire_all()
    assert first.status == "queued" and second.status == "completed"
    assert db.get(scheduling.ProviderSchedule, "local-api2").adaptive_limit == 2
    assert c.get("/api/v3/ai/runtime").json()["providers"][1]["cooldown_seconds"] >= 30
    assert db.scalar(select(Dispatch).where(Dispatch.job_id == first.id)).retry_at


def test_pause_during_request_saves_result_without_redispatch(db, monkeypatch):
    install(db)
    j = queue(db)

    def generate(*a, **kw):
        with SessionLocal() as other:
            ai.control(j.id, "pause", other)
        return {"body_md": "returned"}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    assert ai.run_next() and not ai.run_next()
    db.refresh(j)
    assert j.status == "paused" and not j.results
    ai.control(j.id, "resume", db)
    assert ai.run_next()
    db.refresh(j)
    assert j.status == "completed" and len(j.runs) == 1


def test_batch_and_file_pause_survive_resume(admin_client, db, monkeypatch):
    from uuid import uuid4

    from app.models import ImportJob
    from app.ocr_worker import process_job

    c = admin_client
    install(db)
    batch = str(uuid4())
    params = dict(
        batch=batch,
        model="local-api2",
        profile=c.get("/api/ai/config").json()["active_profiles"]["local-api2"],
    )
    jid = c.post(
        "/api/v3/imports", params=params, files={"file": ("q.md", b"Explain compilers", "text/markdown")}
    ).json()["id"]

    def act(key, action):
        pre = c.get("/api/v3/imports/control/preview", params=dict(key=key)).json()
        body = dict(
            key=key,
            action=action,
            expected_revision=pre["revision"],
            idempotency_key=str(uuid4()),
            preview_hash=pre["preview_hash"],
        )
        path = "/api/v3/imports/control"
        result = c.post(path, json=body)
        assert result.is_success, result.text
        assert c.post(path, json=body).json() == result.json()

    act("batch:" + batch, "pause")
    act(f"file:{jid}", "pause")
    act("batch:" + batch, "resume_safe")
    process_job(jid)
    assert db.get(ImportJob, jid).status == "queued"
    act(f"file:{jid}", "resume_safe")
    process_job(jid)
    act("batch:" + batch, "pause")
    assert not ai.run_next()
    act("batch:" + batch, "resume_safe")

    def generate(*args, **kwargs):
        act("batch:" + batch, "pause")
        return {"questions": []}, {"tokens": 1}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    assert ai.run_next() and not ai.run_next()
    assert db.scalar(select(Dispatch)).state == "saved"
    stage = c.get(f"/api/v3/imports/{jid}/stages").json()["jobs"][0]
    assert stage["requests"] == 1 and stage["request_seconds"] >= 0 and "停止派发" in stage["wait"]
    act("batch:" + batch, "resume_safe")
    assert ai.run_next()
    events = c.get(f"/api/v3/imports/{jid}/events").json()["items"]
    assert [e["action"] for e in events].count("model.sent") == 1
    assert events[-1]["action"] == "model.applied"
    unit = f"/api/v3/imports/{jid}/units/{stage['id']}/0"
    preview = c.get(unit).json()["replay"]
    assert preview["blocks"] == 1
    body = {"expected": preview["expected"]}
    replay = c.post(unit + "/replay", json=body)
    replay.raise_for_status()
    assert c.post(unit + "/replay", json=body).json() == replay.json()

    def recover(*args, **kwargs):
        return {"questions": [dict(question=args[2]["primary_block_ids"][0])]}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", recover)
    assert ai.run_next()
    reviewed = c.get(f"/api/v2/import/{jid}/review").json()
    assert len(reviewed["drafts"]) == 1 and not reviewed["unassigned"]
    assert c.post(unit + "/replay", json=body).status_code == 409
    assert c.get(f"/api/import/{jid}").json()["result_ids"] == []


@pytest.mark.parametrize("owner_deferred", [False, True])
def test_retained_source_is_actionable_until_replayed(admin_client, db, monkeypatch, owner_deferred):
    from uuid import uuid4

    from app.ocr_worker import process_job

    install(db)
    c = admin_client
    batch = str(uuid4())
    base = "/api/v3/imports"
    profile = c.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    uploaded = c.post(
        base,
        params=dict(batch=batch, model="local-api2", profile=profile),
        files={"file": ("source.txt", b"What is a cursor?\nA position in a result set.", "text/plain")},
    )
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    process_job(jid)
    path = f"{base}/{jid}"
    extracted = c.get(path + "/stages").json()["jobs"][0]["id"]

    def reject(*args, **kwargs):
        if owner_deferred:
            raise ai.ai_provider.ProviderError("output_filtered")
        return {"questions": [], "ignored": [], "validation": "unassigned_invalid_output"}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", reject)
    assert ai.run_next()
    unit = f"{path}/units/{extracted}/0"
    if owner_deferred:
        status = c.get(path + "/stages").json()["jobs"][0]
        assert status["status"] == "failed"
        c.post(
            f"{path}/units/{extracted}/defer",
            json=dict(attempt=status["attempt"], index=0, reason="核对原稿"),
        ).raise_for_status()
    else:
        assert c.get(path + "/stages").json()["jobs"][0]["done"] == 0
        assert ai.run_next()
    assert not ai.run_next()

    reason = "source_deferred" if owner_deferred else "invalid_result"
    stage = c.get(path + "/stages").json()["jobs"][0]
    assert stage["status"] == "completed" and stage["done"] == 1
    assert stage["review_units"] == [dict(index=0, reason=reason, blocks=2)]
    assert c.get(f"{base}/batches/{batch}").json()["state"] == "待处理"
    result = c.get(unit).json()
    assert result["review"] == dict(reason=reason, blocks=2)
    groups = c.get(base + "/issues").json()
    assert groups == [dict(code=reason, count=1, items=[dict(file=jid, job=extracted, unit=1, blocks=2)])]
    event = c.get(path + "/events").json()["items"][-1]
    assert event["action"] == ("unit.deferred" if owner_deferred else "unit.needs_review")

    def recover(profile, prompt, unit, **kwargs):
        question, answer = unit["primary_block_ids"]
        return {"questions": [dict(question=question, answers=[dict(start=answer, end=answer)])]}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", recover)
    body = dict(expected=result["replay"]["expected"])
    started = c.post(unit + "/replay", json=body)
    started.raise_for_status()
    assert c.post(unit + "/replay", json=body).json() == started.json()
    assert ai.run_next() and not ai.run_next()
    assert c.get(path + "/stages").json()["jobs"][0]["review_units"] == []
    assert c.get(unit).json()["review"] == dict(reason=reason, blocks=0)
    assert reason not in {g["code"] for g in c.get(base + "/issues").json()}
    assert c.get(f"/api/import/{jid}").json()["extraction"]["unassigned"] == 0


@pytest.mark.parametrize("owner_edits", [False, True])
def test_ordered_join_of_parallel_questions_and_independent_audits(
    admin_client, db, monkeypatch, owner_edits
):
    from uuid import uuid4

    from app.ai_models import AIJob
    from app.models import Content, ImportJob
    from app.ocr_worker import process_job

    install(db)
    c = admin_client
    model = "local-api2"
    profile = c.get("/api/ai/config").json()["active_profiles"][model]
    params = dict(
        batch=str(uuid4()),
        model=model,
        profile=profile,
        reviewer=model,
        reviewer_profile=profile,
        parallel=True,
    )
    names = [
        "virtual memory",
        "thread scheduling",
        "cache coherence",
        "binary trees",
        "query planning",
        "index scans",
    ]
    text = "\n".join(f"{i}. Explain {name}?\n" + ("evidence " * 280) for i, name in enumerate(names, 1))
    response = c.post(
        "/api/v3/imports", params=params, files={"file": ("parallel.md", text.encode(), "text/markdown")}
    )
    jid = response.json()["id"]
    process_job(jid)
    parent = db.scalar(select(AIJob).where(AIJob.kind == "extract"))
    assert len(parent.payload["children"]) == len(names)
    barrier = threading.Barrier(2)
    release = threading.Event()
    audits = []

    def respond(profile, prompt, unit, **kw):
        if "candidates" in unit:
            group = [x["id"] for x in unit["candidates"]]
            first_attempt = not audits
            audits.append(group)
            if first_attempt:
                raise ai.ai_provider.ProviderError("http_502")
            return dict(
                verdicts=[
                    dict(
                        id=rid,
                        decision="review" if len(group) == 2 and rid == group[-1] else "accept",
                        reason="needs a second look" if len(group) == 2 and rid == group[-1] else "ok",
                    )
                    for rid in group
                ]
            ), {}
        bid, answer = unit["primary_block_ids"]
        if unit["chunk_id"] <= 2:
            barrier.wait(8)
            if unit["chunk_id"] == 1:
                assert release.wait(8)
        return dict(
            questions=[
                dict(
                    question=bid,
                    answers=[dict(start=answer, end=answer)],
                    certainty="high",
                    new_category="Systems",
                    rationale="systems",
                )
            ]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(ai.run_next)
        second = pool.submit(ai.run_next)
        from concurrent.futures import FIRST_COMPLETED, wait

        try:
            done, _ = wait([first, second], timeout=7, return_when=FIRST_COMPLETED)
            assert len(done) == 1 and next(iter(done)).result()
            db.refresh(parent)
            assert parent.progress_done == 1 and not parent.results
            assert db.get(ImportJob, jid).result_ids == []
        finally:
            release.set()
        assert first.result() and second.result()
    for _ in names[2:]:
        assert ai.run_next()
    db.expire_all()
    assert parent.status == "completed"
    audit = db.get(AIJob, parent.payload["audit_job"])
    failed_id, delivered_id = audit.payload["children"]
    assert audit.payload["publish_by_part"]
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    db.expire_all()
    failed = db.get(AIJob, failed_id)
    assert failed.error_code == "result_unknown"
    assert audit.payload["published_parts"] == [delivered_id]
    detail = c.get(f"/api/import/{jid}").json()
    assert detail["extraction"]["stage"] == "独立复核"
    assert detail["extraction"]["parallel_delivered"] == 1
    assert detail["extraction"]["parallel_blocked"] == 1
    (early,) = detail["result_ids"]
    assert db.get(Content, early).title == f"5. Explain {names[4]}?"

    review_url = f"/api/v2/import/{jid}/review"
    if owner_edits:
        review = c.get(review_url).json()
        rows = [
            {
                k: row[k]
                for k in (
                    "id",
                    "title",
                    "question_block_ids",
                    "answer_block_ids",
                    "answer",
                    "category_id",
                    "tags",
                )
            }
            for row in review["drafts"]
        ]
        assert rows[0]["id"] == audits[0][0]
        rows[0]["title"] = "Edited after audit was dispatched"
        saved = c.patch(review_url, json=dict(expected_draft_revision=review["version"], drafts=rows))
        assert saved.is_success, saved.text
    resend = f"/api/v3/ai/jobs/{failed_id}/resend"
    assert c.post(resend, json=dict(attempt=failed.attempt, confirm_possible_charge=True)).is_success
    assert ai.run_next() and not ai.run_next()
    db.expire_all()
    assert audit.status == "completed" and audit.payload["published_parts"] == [delivered_id, failed_id]
    assert audits == [audits[0], audits[1], audits[0]]
    ids = db.get(ImportJob, jid).result_ids
    assert ids[-1] == early
    assert [db.get(Content, i).title for i in ids] == [
        f"{i}. Explain {name}?" for i, name in enumerate(names[:-1], 1) if not (owner_edits and i == 1)
    ]
    pending = {d["id"]: d for d in c.get(review_url).json()["drafts"]}
    vetoed = pending[audits[1][-1]]
    assert vetoed["audit"]["decision"] == "review" and "audit_review" in vetoed["auto_hold"]["reasons"]
    if owner_edits:
        changed = pending[audits[0][0]]
        assert changed["title"] == "Edited after audit was dispatched" and "audit" not in changed
        events = c.get(f"/api/v3/imports/{jid}/events").json()["items"]
        assert any(e["action"] == "audit.superseded" and e["details"]["candidates"] == 1 for e in events)


@pytest.mark.parametrize("parallel", [False, True])
@pytest.mark.parametrize("corrected", [False, True])
def test_import_repairs_an_explicit_language_conflict_before_writing(
    admin_client, db, monkeypatch, parallel, corrected
):
    from uuid import uuid4

    from app.ai_models import AIJob
    from app.models import Category, Content, ImportJob
    from app.ocr_worker import process_job

    install(db)
    c = admin_client
    python = c.post("/api/categories", json={"name": "Python"})
    python.raise_for_status()
    cid = python.json()["id"]
    profile = c.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    titles = ["Rust 中什么是借用？", "Python 中如何解包元组？", "Rust 中读写 Python 生成的文件要注意什么？"]
    wrong = titles[0]
    body = "\n---\n".join(
        f"###### {number}. {title}\n\n<details><summary><b>答案</b></summary>\n<p>\n"
        + ("\n".join(["Source explanation. " * 150, "</p>", "</details>", ""]))
        for number, title in enumerate(titles, 1)
    )
    uploaded = c.post(
        "/api/v3/imports",
        params=dict(
            batch=str(uuid4()),
            model="local-api2",
            profile=profile,
            parallel=parallel,
            reviewer="local-api2",
            reviewer_profile=profile,
        ),
        files={"file": ("cold-start.md", body.encode(), "text/markdown")},
    )
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    process_job(jid)
    extraction = db.scalar(select(AIJob).where(AIJob.kind == "extract"))
    assert bool(extraction.payload.get("publish_by_part")) == parallel
    sent = []

    def generate(profile, prompt, unit, **kwargs):
        if unit.get("classification_retry"):
            (candidate,) = unit["candidates"]
            assert candidate["language_evidence"] == "Rust"
            assert candidate["category_name"] == "Python"
            assert [bid for bid, _ in candidate["blocks"]] == candidate["stem"] + candidate["answer"]
            assert wrong in candidate["blocks"][0][1]
            sent.append(candidate["id"])
            assert all(
                wrong not in item["title"] for item in c.get(f"/api/import/{jid}").json()["result_items"]
            )
            return dict(
                corrections=[
                    dict(
                        id=candidate["id"],
                        category_id=None,
                        new_category="Rust" if corrected else "Programming",
                        certainty="high",
                        rationale="Language correction",
                    )
                ]
            ), {}
        if unit.get("candidates"):
            for item in unit["candidates"]:
                head = dict(item["blocks"])[item["id"]]
                expected = "Rust" if wrong in head and corrected else "Python"
                assert item["category_name"] == expected
            return dict(
                verdicts=[
                    dict(id=item["id"], decision="accept", reason="Checked model fixture")
                    for item in unit["candidates"]
                ]
            ), {}
        return dict(
            questions=[
                dict(
                    question=bid,
                    category_id=cid,
                    new_category="",
                    certainty="high",
                    rationale="Assumed Python was a general programming category",
                )
                for bid in unit["source_question_ids"]
            ]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    while ai.run_next():
        pass
    db.expire_all()
    assert len(sent) == 1, (
        [(j.kind, j.status, j.error_code) for j in db.scalars(select(AIJob))],
        [
            (d["title"], d.get("auto_hold"), d.get("flags"))
            for d in c.get(f"/api/v2/import/{jid}/review").json().get("drafts", [])
        ],
    )
    [candidate] = sent
    stages = c.get(f"/api/v3/imports/{jid}/stages").json()["jobs"]
    source = next(row for row in stages if row["id"] == extraction.id)
    classification = source["classification_unit"]
    q = c.get(f"/api/v3/imports/{jid}/units/{extraction.id}/{classification}")
    q.raise_for_status()
    (summary,) = q.json()["classification"]
    assert summary["id"] == candidate and wrong in summary["title"]
    assert summary["previous"] == "Python"
    assert summary["proposed"] == ("Rust" if corrected else "Programming")
    assert summary["status"] == ("suggested" if corrected else "review")
    job = db.get(ImportJob, jid)
    records = [
        (q.title, db.get(Category, q.category_id).name)
        for q in (db.get(Content, ident) for ident in job.result_ids)
    ]
    matched = [name for title, name in records if wrong in title]
    assert matched == (["Rust"] if corrected else [])
    assert len(records) == (3 if corrected else 2)
    if not corrected:
        (draft,) = c.get(f"/api/v2/import/{jid}/review").json()["drafts"]
        assert draft["id"] == candidate and draft["category_id"] == cid
        assert "category_scope" in draft["auto_hold"]["reasons"]
        assert extraction.results[-1]["unresolved_categories"] == [candidate]


def test_faq_taxonomy_reaches_extraction_and_independent_review(admin_client, db, monkeypatch):
    from uuid import uuid4

    from app.models import Category, Content, ImportJob
    from app.ocr_worker import process_job
    from app.v2_models import ImportReview

    install(db)
    profile = admin_client.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    category = db.scalar(select(Category).where(Category.name == "Python"))
    if category is None:
        category = Category(name="Python")
        db.add(category)
        db.commit()
    text = (
        "# pytest-django FAQ\n\n"
        "## How do I permit database access?\n\n"
        "Apply the pytest-django django_db mark.\n\n"
        "## How does Python look up an attribute?\n\n"
        "An attribute lookup follows Python's descriptor rules."
    )
    response = admin_client.post(
        "/api/v3/imports",
        params=dict(
            batch=str(uuid4()), model="local-api2", profile=profile, parallel=True,
            reviewer="local-api2", reviewer_profile=profile,
        ),
        files={"file": ("testing.md", text.encode(), "text/markdown")},
    )
    assert response.is_success, response.text
    jid = response.json()["id"]
    process_job(jid)
    seen = set()

    def respond(_, prompt, unit, **kw):
        assert "faq_taxonomy" in {part["group"] for part in prompt["parts"]}
        if "candidates" not in unit:
            seen.add("extract")
            topic, = unit["document_classification_context"]
            assert topic[1] == "# pytest-django FAQ"
            return {
                "questions": [
                    dict(question=bid, category_id=category.id, certainty="high", rationale="Python environment")
                    for bid in unit["source_question_ids"]
                ],
            }, {}
        seen.add("review")
        verdicts = []
        for row in unit["candidates"]:
            topic, = row["document_classification_context"]
            assert topic[1] == "# pytest-django FAQ"
            assert topic[0] not in row["stem"] + row["answer"]
            dependency = any(
                "django_db mark" in raw for bid, raw in row["blocks"] if bid in row["answer"]
            )
            verdicts.append(dict(
                id=row["id"],
                decision="review" if dependency else "accept",
                reason="pytest-django dependency" if dependency else "Python descriptors",
            ))
        return {"verdicts": verdicts}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    for _ in range(4):
        if not ai.run_next():
            break
    db.expire_all()
    assert seen == {"extract", "review"}
    (stored,) = db.get(ImportJob, jid).result_ids
    assert db.get(Content, stored).title == "How does Python look up an attribute?"
    review = db.get(ImportReview, jid)
    (held,) = review.drafts
    assert held["title"] == "How do I permit database access?"
    assert "audit_review" in held["auto_hold"]["reasons"]


@pytest.mark.parametrize("owner_assigned", [False, True])
@pytest.mark.parametrize("audited", [False, True])
def test_authored_groups_deliver_and_keep_previous_results_during_recovery(
    admin_client, db, monkeypatch, owner_assigned, audited
):
    from datetime import timedelta
    from uuid import uuid4

    from app.ai_models import AIJob
    from app.answer_models import AnswerEntry, AnswerRevision
    from app.models import Content, ImportJob
    from app.ocr_worker import process_job
    from app.v2_models import ImportReceipt, QuestionDocumentSource

    install(db)
    c = admin_client
    profile = c.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    names = [
        "Why is the page table sparse?",
        "Explain tuple immutability?",
        "What happens when the deadline expires?",
        "What happens when the deadline expires?",
    ]
    code = "```python\nif ok:\n    return value\n```"
    text = "\n---\n".join(
        f"###### {i}. {name}\n\n<details><summary><b>答案</b></summary>\n<p>\n"
        + "\n".join(["Explanation " * 250, "", code, "</p>", "</details>", ""])
        for i, name in enumerate(names, 1)
    )
    response = c.post(
        "/api/v3/imports",
        params=dict(
            batch=str(uuid4()),
            model="local-api2",
            profile=profile,
            parallel=True,
            **({"reviewer": "local-api2", "reviewer_profile": profile} if audited else {}),
        ),
        files={"file": ("authored.md", text.encode(), "text/markdown")},
    )
    assert response.is_success, response.text
    jid = response.json()["id"]
    process_job(jid)
    parent = db.scalar(select(AIJob).where(AIJob.kind == "extract"))
    first, good, *_ = parent.payload["children"]
    assert len(parent.units) == len(names) and parent.payload["publish_by_part"]
    reviewer = db.get(AIJob, parent.payload["audit_job"]) if audited else None
    if reviewer:
        assert reviewer.payload["source_stream"] and reviewer.units == []
    calls = []
    audits = []
    stages = []

    def respond(_, prompt, unit, **kw):
        if unit.get("classification_retry"):
            calls.append("categories")
            (candidate,) = unit["candidates"]
            assert {bid for bid, _ in candidate["blocks"]} == set(candidate["stem"] + candidate["answer"])
            return dict(
                corrections=[
                    dict(
                        id=candidate["id"],
                        category_id=None,
                        new_category="Systems",
                        certainty="high",
                        rationale="Source practice",
                    )
                ]
            ), {}
        if "candidates" in unit:
            (candidate,) = unit["candidates"]
            audits.append(candidate["id"])
            stages.append("review")
            assert candidate["category"] == "Systems" and candidate["authored_pair"]
            assert prompt["audit_protocol"] == 2
            verdict = dict(id=candidate["id"], decision="accept", reason="complete")
            if "Unrelated term" in candidate["tags"]:
                verdict["omit_tags"] = ["Unrelated term"]
            return {"verdicts": [verdict]}, {}
        index = unit["chunk_id"]
        stages.append("extract")
        if index == 1 and index not in calls:
            calls.append(index)
            raise ai.ai_provider.ProviderError("http_502")
        calls.append(index)
        metadata = dict(new_category="Systems", certainty="high", rationale="Source practice")
        if index == 1:
            metadata = dict(new_category="", certainty="review", rationale="")
        if index == 2:
            metadata["tags"] = ["Working set", "Unrelated term"]
        return dict(questions=[dict(question=bid, **metadata) for bid in unit["source_question_ids"]]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    for _ in names[:2]:
        assert ai.run_next()
    if reviewer:
        db.refresh(reviewer)
        first_review = db.get(AIJob, reviewer.payload["children"][0])
        first_review.updated_at += timedelta(seconds=40)
        db.commit()
        for _ in names[1:]:
            assert ai.run_next()
    for _ in names[2:]:
        assert ai.run_next()
    assert not ai.run_next() and calls == [1, 2, 3, 4]
    db.expire_all()
    fail = db.get(AIJob, first)
    assert fail.status == "interrupted" and fail.error_code == "result_unknown"
    assert parent.payload["joining"] and parent.payload["published_parts"][0] == good
    detail = c.get(f"/api/import/{jid}").json()
    assert detail["extraction"]["parallel_delivered"] == 3
    assert detail["extraction"]["parallel_blocked"] == 1
    if reviewer:
        other_heads = [u["source_answer_frames"][0]["stem"][0] for u in parent.units[1:]]
        assert audits == other_heads
        assert stages[:3] == ["extract", "extract", "review"]
        assert reviewer.status == "queued"
        assert detail["extraction"]["audit_progress"]["parallel_delivered"] == 3
        assert detail["extraction"]["audit_progress"]["done"] == 3
        from app.import_audit import apply

        with pytest.raises(ValueError, match="invalid_audit_tags"):
            apply(
                db,
                db.get(AIJob, reviewer.payload["children"][0]),
                0,
                {"verdicts": [dict(id=other_heads[0], decision="accept", reason="x", omit_tags=["unknown"])]},
            )
    (saved,) = detail["result_ids"]
    assert db.get(Content, saved).title == f"###### 2. {names[1]}"
    assert db.get(Content, saved).tags == (["Working set"] if audited else ["Working set", "Unrelated term"])
    review_url = f"/api/v2/import/{jid}/review"
    review = c.get(review_url).json()
    assert detail["extraction"]["review_revision"] == review["version"]
    assert len(review["drafts"]) == 2
    assert all("same_batch_similar" in d["auto_hold"]["reasons"] for d in review["drafts"])
    assert c.patch(
        f"/api/content/{saved}",
        json={"title": "My manually edited title", "version": db.get(Content, saved).version},
    ).is_success
    frame = parent.units[0]["source_answer_frames"][0]
    if owner_assigned:
        assert c.patch(
            review_url,
            json=dict(
                expected_draft_revision=review["version"],
                drafts=[
                    dict(
                        id=frame["stem"][0],
                        title="My handwritten draft",
                        question_block_ids=frame["stem"],
                        answer_block_ids=frame["answer"],
                        answer="My Markdown",
                        tags=["mine"],
                    )
                ],
            ),
        ).is_success
        if reviewer:
            assert c.post(f"/api/ai/jobs/{reviewer.id}/pause").is_success
    assert c.post(
        f"/api/v3/ai/jobs/{first}/resend",
        json=dict(attempt=fail.attempt, confirm_possible_charge=True),
    ).is_success
    assert ai.run_next()
    if not owner_assigned:
        assert ai.run_next()
        if reviewer:
            assert ai.run_next()
    elif reviewer:
        assert c.post(f"/api/ai/jobs/{reviewer.id}/resume").is_success
    assert not ai.run_next() and calls == [1, 2, 3, 4, 1] + ([] if owner_assigned else ["categories"])
    db.expire_all()
    assert parent.status == "completed"
    if reviewer:
        assert reviewer.status == "completed" and not reviewer.payload["joining"]
        assert audits == other_heads + ([] if owner_assigned else [frame["stem"][0]])
        assert [u["candidates"][0]["id"] for u in reviewer.units] == (
            other_heads if owner_assigned else [frame["stem"][0], *other_heads]
        )
    if owner_assigned:
        assert parent.payload["held_parts"] == [first] and first not in parent.payload["published_parts"]
    else:
        assert parent.payload["published_parts"][-1] == first
    assert [r["child"] for r in parent.runs if "child" in r] == [
        first,
        *parent.payload["children"],
    ]
    assert db.get(Content, saved).title == "My manually edited title"
    ids = db.get(ImportJob, jid).result_ids
    if owner_assigned:
        assert ids == [saved]
        (manual,) = c.get(review_url).json()["drafts"]
        assert (manual["title"], manual["answer"]) == ("My handwritten draft", "My Markdown")
    else:
        recovered, original = ids
        assert original == saved and db.get(Content, recovered).title == f"###### 1. {names[0]}"
        source = db.scalar(
            select(QuestionDocumentSource).where(QuestionDocumentSource.question_id == recovered)
        )
        assert source.question_block_ids == frame["stem"] and source.answer_block_ids == frame["answer"]
        body = db.scalar(
            select(AnswerRevision.body_md)
            .join(AnswerEntry, AnswerRevision.answer_entry_id == AnswerEntry.id)
            .where(AnswerEntry.question_id == recovered, AnswerEntry.answer_type == "source")
        )
        assert code in body
    assert len(db.scalars(select(ImportReceipt).where(ImportReceipt.import_id == jid)).all()) == len(ids)


def test_linked_answer_key_disables_fanout():
    from app.parallel_import import ranges

    units = [dict(primary_block_ids=[k], blocks=[[k, v]]) for k, v in [("a", "1. First?"), ("b", "2. Next?")]]
    ir = dict(blocks=[dict(id=k, raw_text=v, kind="paragraph") for u in units for k, v in u["blocks"]])
    assert len(ranges(units, ir)) == 2
    ir["blocks"].append(dict(id="c", raw_text="统一答案", kind="heading"))
    assert len(ranges(units, ir)) == 1


def test_linked_answer_key_keeps_the_unresolved_middle_together():
    from app.parallel_import import ranges

    units = [
        dict(primary_block_ids=[str(i)], blocks=[[str(i), line]],
             source_answer_frames=[{}] if i in (0, 2, 4) else [])
        for i, line in enumerate(["First", "1. Which key?", "Middle", "Answer key", "Last"])
    ]
    ir = dict(blocks=[dict(id=k, raw_text=v, kind="paragraph") for u in units for k, v in u["blocks"]])
    assert ranges(units, ir) == [units[:1], units[1:4], units[4:]]
    assert ranges(units, {**ir, "footnotes": [{"reference": "4"}]}) == [units]


@pytest.mark.parametrize("owner_claims_tail", [False, True])
def test_mixed_pdf_preserves_partial_delivery_and_linked_recovery(admin_client, db, monkeypatch, owner_claims_tail):
    from io import BytesIO
    from uuid import uuid4

    from reportlab.pdfgen.canvas import Canvas

    from app.ai_models import AIJob
    from app.models import Content, ImportJob
    from app.ocr_worker import process_job
    from app.v2_models import QuestionDocumentSource

    file = BytesIO()
    doc = Canvas(file, pagesize=(800, 980), invariant=True)
    for i, text in enumerate((
        "Problem 1. Memory and ordering (2 parts)",
        "Indicate whether each statement is true or false.",
        "(a) T F A stable sort preserves the order of equal keys.",
        "Solution: True. Equal entries retain their previous order.",
        "(b) T F Breadth first search always uses depth first recursion.",
        "Solution: False. It explores layers using a queue.",
    )):
        doc.drawString(35, 930 - i * 25, text)
    doc.showPage()
    for page in range(4):
        if page == 0:
            doc.drawString(35, 940, "Problem 2. Explain the limits of the previous question.")
        for i in range(32):
            doc.drawString(
                35, 910 - i * 24,
                f"Note {page * 32 + i}. The exact sequence of accesses depends on how the pending entries were arranged.",
            )
        doc.showPage()
    doc.save()

    install(db)
    c = admin_client
    model = "local-api2"
    profile = c.get("/api/ai/config").json()["active_profiles"][model]
    upload = c.post(
        "/api/v3/imports", params=dict(batch=str(uuid4()), model=model, profile=profile,
                                       reviewer=model, reviewer_profile=profile, parallel=True),
        files={"file": ("mixed-questions.pdf", file.getvalue(), "application/pdf")},
    )
    upload.raise_for_status()
    jid = upload.json()["id"]
    process_job(jid)
    parent = db.scalar(select(AIJob).where(AIJob.kind == "extract"))
    early_id, tail_id = parent.payload["children"]
    early, tail = db.get(AIJob, early_id), db.get(AIJob, tail_id)
    assert parent.payload["publish_by_part"] and len(early.units) == 1
    initial, interrupted, *later = [u["chunk_id"] for u in tail.units]
    head = tail.units[0]["primary_block_ids"][0]
    calls, reviewed = [], []

    def respond(_, prompt, unit, **kw):
        if "candidates" in unit:
            reviewed.extend(r["id"] for r in unit["candidates"])
            return dict(verdicts=[
                dict(id=r["id"], decision="accept", reason="Correct source and category") for r in unit["candidates"]
            ]), {}
        index = unit["chunk_id"]
        calls.append(index)
        if index == interrupted and calls.count(index) == 1:
            raise ai.ai_provider.ProviderError("http_502")
        category = dict(new_category="Algorithms", rationale="Algorithms and data structures", certainty="high")
        if unit.get("boundary_contract") == "authored_answers_v1":
            return dict(questions=[dict(question=h, **category) for h in unit["source_question_ids"]]), {}
        ids = unit["primary_block_ids"]
        if index == initial:
            assert unit["previous_open_question"] is None and ids[0] == head
            ids = ids[1:]
        else:
            assert unit["previous_open_question"]["id"] == head
        return dict(questions=[dict(question=head, answers=[dict(start=ids[0], end=ids[-1])], **category)]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    while ai.run_next():
        pass
    db.expire_all()
    assert tail.status == "interrupted" and tail.error_code == "result_unknown" and len(tail.results) == 1
    assert parent.payload["published_parts"] == [early_id]
    prior = c.get(f"/api/import/{jid}").json()["result_ids"]
    assert len(prior) == len(reviewed) == 2 and head not in reviewed
    review_url = f"/api/v2/import/{jid}/review"
    review = c.get(review_url).json()
    taken = tail.units[1]["primary_block_ids"][0]
    assert head in review["unassigned"] and taken in review["unassigned"]
    if owner_claims_tail:
        manual = dict(id=taken, title="Owner's tail draft", question_block_ids=[taken],
                      answer_block_ids=[], answer="", category_id=None, tags=[])
        c.patch(review_url, json=dict(expected_draft_revision=review["version"], drafts=[manual])).raise_for_status()
    c.post(f"/api/v3/ai/jobs/{tail_id}/resend", json=dict(
        attempt=tail.attempt, confirm_possible_charge=True,
    )).raise_for_status()
    while ai.run_next():
        pass
    db.expire_all()
    assert calls == [early.units[0]["chunk_id"], initial, interrupted, interrupted, *later]
    assert parent.status == "completed" and tail.status == "completed"
    assert parent.payload["published_parts"] == ([early_id] if owner_claims_tail else [early_id, tail_id])
    stored = db.get(ImportJob, jid).result_ids
    assert stored[:2] == prior and all(db.get(Content, i).visibility == "private" for i in stored)
    review = c.get(review_url).json()
    if owner_claims_tail:
        assert parent.payload["held_parts"] == [tail_id]
        assert stored == prior and head not in reviewed and head in review["unassigned"]
        assert [d["title"] for d in review["drafts"]] == [manual["title"]]
        events = c.get(f"/api/v3/imports/{jid}/events").json()["items"]
        assert any(e["action"] == "parts.held" and e["details"]["units"] == len(tail.units) for e in events)
    else:
        assert len(stored) == 3 and head in reviewed and not review["unassigned"]
        source = db.scalar(select(QuestionDocumentSource).where(QuestionDocumentSource.question_id == stored[-1]))
        assert source.question_block_ids == [head]
        assert source.answer_block_ids == [bid for u in tail.units for bid in u["primary_block_ids"] if bid != head]


def test_numbered_code_line_is_not_a_split_boundary():
    from app.parallel_import import smaller_unit

    lines = [
        ["a", "1. What does this code print?"],
        ["b", "Here is the input:\n~~~text"],
        ["c", "2. Is this literal part of the program?"],
        ["d", "~~~"],
    ]
    ir = dict(blocks=[dict(id=k, raw_text=v, kind="paragraph", chapter_path=[]) for k, v in lines])
    unit = dict(
        blocks=lines, primary_block_ids=[k for k, _ in lines], boundary_contract="starts_v1", context=[]
    )
    assert smaller_unit(unit, ir) is None


@pytest.mark.parametrize("followup", [False, True])
def test_replay_includes_dependent_answer_and_preserves_existing_review(admin_client, db, monkeypatch, followup):
    from app.ocr_worker import process_job
    from app.v2_models import ImportReview

    install(db)
    conf = ai_config.current(db)
    conf.roles["review"] = "local-api"
    ai_config.put_private(db, "ai_registry", conf.model_dump())
    db.commit()
    c = admin_client
    lines = [
        "1. What is paging?",
        "A" * 4290,
        "B" * 160,
        "2. How does context switching differ between a thread and a process?",
        "C" * 4090,
        "3. Why do thread pools reduce memory and scheduler overhead?",
        "Workers are reused.",
    ]
    upload = c.post("/api/import", files={"file": ("linked.md", "\n".join(lines), "text/markdown")})
    upload.raise_for_status()
    jid = upload.json()["id"]
    process_job(jid)
    review_url = f"/api/v2/import/{jid}/review"
    launch = c.post(f"/api/v2/import/{jid}/analyze", json={})
    launch.raise_for_status()
    job = db.get(ai.AIJob, launch.json()["job_id"])
    assert len(job.units) == 3
    sent = []
    audits = []

    def respond(profile, prompt, u, **kwargs):
        if "candidates" in u:
            assert profile["provider"]["id"] == "local-api"
            assert prompt["audit_protocol"] == 2
            allowed = {
                b for chunk in job.units[:2]
                for b in chunk["primary_block_ids"] + chunk["context_block_ids"]
            }
            for item in u["candidates"]:
                assert {b for b, _ in item["blocks"]} <= allowed
            audits.extend(x["id"] for x in u["candidates"])
            return dict(verdicts=[dict(id=ident, decision="accept", reason="Source checked") for ident in audits]), {}
        ids = u["primary_block_ids"]
        sent.append(ids)
        if len(ids) == 3:
            previous = u["previous_open_question"]["id"]
            questions = [
                dict(question=previous, answers=[dict(start=ids[0], end=ids[0])]),
                dict(question=ids[1], answers=[dict(start=ids[2], end=ids[2])]),
            ]
        else:
            questions = [dict(question=ids[0], answers=[dict(start=ids[1], end=ids[1])])]
        return {"questions": questions}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    assert all(ai.run_next() for _ in range(3)) and not ai.run_next()
    original = c.get(review_url).json()
    assert len(original["drafts"]) == 3 and original["drafts"][0]["answer"] == "\n".join(lines[1:3])
    start = f"/api/v3/imports/{jid}/units/{job.id}"
    first = c.get(start + "/0").json()["replay"]
    second = c.get(start + "/1").json()["replay"]
    third = c.get(start + "/2").json()["replay"]
    assert {(s["first"], s["last"], s["blocks"], s["drafts"]) for s in (first, second, third)} == {
        (0, 1, 5, 2),
        (2, 2, 2, 1),
    }
    assert second["separate"]
    approval = second["followup"] if followup else second
    body = {"expected": approval["expected"], "followup": followup}
    if followup:
        conf.models[0].model_id = "new reviewer"
        ai_config.put_private(db, "ai_registry", conf.model_dump())
        db.commit()
        assert c.post(start + "/1/replay", json=body).status_code == 409
        conf.models[0].model_id = "sample"
        ai_config.put_private(db, "ai_registry", conf.model_dump())
        db.commit()
    replay = c.post(start + "/1/replay", json=body)
    replay.raise_for_status()
    copy = replay.json()["import_id"]
    assert copy != jid
    assert c.post(start + "/1/replay", json=body).json() == replay.json()
    assert all(ai.run_next() for _ in range(3 if followup else 2)) and not ai.run_next()
    db.expire_all()
    assert sent[3:] == sent[:2]
    copied = db.get(ImportReview, copy)
    assert [(r["title"], r["answer"]) for r in copied.drafts] == [
        (r["title"], r["answer"]) for r in original["drafts"][:2]
    ]
    assert audits == ([r["id"] for r in copied.drafts] if followup else [])
    if followup:
        assert all(r["audit"]["decision"] == "accept" for r in copied.drafts)
        assert c.get(f"/api/import/{copy}").json()["result_ids"] == []
    assert c.get(review_url).json() == original


def test_model_change_requires_current_destination_consent(admin_client, db):
    install(db)
    j = queue(db)

    def change(name):
        config = ai_config.current(db)
        config.models[-1].model_id = name
        ai_config.put_private(db, "ai_registry", config.model_dump())
        db.commit()

    change("replacement")
    assert not ai.run_next()
    path = f"/api/v3/ai/jobs/{j.id}"

    def preview():
        return admin_client.get(path + "/destination").json()

    stale = preview()
    assert "replacement" in stale["new"]
    change("different")
    assert admin_client.post(path + "/reauthorize", json={"expected": stale["expected"]}).status_code == 409
    assert admin_client.post(path + "/reauthorize", json={"expected": preview()["expected"]}).is_success
    db.refresh(j)
    assert j.status == "queued" and j.model_snapshot["model_id"] == "different"


def test_legacy_sent_without_dispatch_requires_confirmation(db):
    install(db)
    j = queue(db)
    j.status = "running"
    j.runs = [{"status": "sent"}]
    db.commit()
    ai.recover_expired(db, startup=True)
    assert j.error_code == "result_unknown"


def test_restore_cannot_silently_resend_queued_work(db):
    from app.ai_models import AIJob
    from app.backup import BACKUP_DIR, create_backup, restore_backup

    install(db)
    jid = queue(db).id
    db.close()
    archive = BACKUP_DIR / create_backup()["filename"]
    restore_backup(archive.read_bytes(), restart_workers=False)
    with SessionLocal() as restored:
        j = restored.get(AIJob, jid)
        assert (j.status, j.error_code) == ("interrupted", "result_unknown")
        assert not ai.run_next()


def test_format_limit_does_not_block_other_stages(admin_client, db):
    install(db)
    assert admin_client.put(url, json=dict(expected_revision=0, limit=4, format_limit=1)).is_success
    j = queue(db)
    j.kind = "format"
    p = j.model_snapshot["provider"]
    cap = scheduling.Capacity(db)
    scheduling.reserve(db, p, cap.view(p, "format"), j.id, 1)
    db.flush()
    cap = scheduling.Capacity(db)
    assert cap.view(p, "format")["reason"] == "此阶段已达上限"
    assert not cap.view(p, "extract")["reason"]


def test_corrupted_saved_response_never_applies_or_resends(db, monkeypatch):
    install(db)
    j = queue(db)
    calls = []

    def generate(*a, **kw):
        calls.append(1)
        return {"body_md": "original"}, {"tokens": 2}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    with monkeypatch.context() as m:
        m.setattr(ai, "apply_saved", lambda _: None)
        assert ai.run_next()
    with SessionLocal.begin() as other:
        other.scalar(select(Dispatch)).response = {"body_md": "changed"}
        ai.recover_expired(other, startup=True)
    assert ai.run_next() and not ai.run_next()
    db.refresh(j)
    assert calls == [1] and j.error_code == "checkpoint_mismatch" and not j.results


@pytest.mark.parametrize("point", ["before_stage", "before_rename", "before_sql", "after_sql", "after_apply"])
def test_process_loss_never_implicitly_resends(db, monkeypatch, tmp_path, point):
    import os
    import subprocess
    import sys
    from pathlib import Path

    from app import response_checkpoint as checkpoint

    install(db)
    j = queue(db)
    jid = j.id
    db.close()
    spool = tmp_path / "private"
    monkeypatch.setattr(checkpoint, "ROOT", spool)
    code = """
import os,sys
from pathlib import Path
from app.main import app
from app import ai,response_checkpoint as checkpoint
checkpoint.ROOT=Path(sys.argv[1])
ai.ai_provider.generate=lambda *a,**kw:({"body_md":"durable"}, {"tokens":5})
crash=lambda *a,**kw:os._exit(73)
if sys.argv[2]=="before_stage":
    checkpoint.stage=crash
elif sys.argv[2]=="before_rename":
    checkpoint.os.replace=crash
elif sys.argv[2]=="before_sql":
    checkpoint.save=crash
elif sys.argv[2]=="after_sql":
    ai.apply_saved=crash
else:
    apply=ai.apply_saved
    ai.apply_saved=lambda d:(apply(d),crash())
ai.run_next()
"""
    child = subprocess.run(
        [sys.executable, "-c", code, str(spool), point],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        timeout=60,
    )
    assert child.returncode == 73
    if point == "before_stage":
        ai.recover_worker()
        ai.recover_worker()
        assert not ai.run_next()
        lost = db.get(ai.AIJob, jid)
        assert (lost.status, lost.error_code) == ("interrupted", "result_unknown")
        assert len(lost.runs) == 1 and not lost.results
        return
    (receipt,) = spool.glob("*.tmp" if point == "before_rename" else "*.json")
    if os.name == "posix":
        assert receipt.stat().st_mode & 0o077 == 0
    ai.recover_worker()
    ai.recover_worker()
    assert not receipt.exists()

    def forbidden(*args, **kwargs):
        raise AssertionError("response must be consumed locally")

    monkeypatch.setattr(ai.ai_provider, "generate", forbidden)
    assert ai.run_next() == (point != "after_apply")
    assert not ai.run_next()
    restored = db.get(ai.AIJob, jid)
    assert restored.status == "completed" and restored.results == [{"body_md": "durable"}]
    assert len(restored.runs) == 1 and restored.runs[0]["tokens"] == 5


def test_invalid_receipt_is_quarantined(tmp_path, monkeypatch):
    from app import response_checkpoint as checkpoint

    monkeypatch.setattr(checkpoint, "ROOT", tmp_path)
    path = checkpoint.stage(1, "abc", {"body_md": "source"}, {})
    path.write_bytes(path.read_bytes().replace(b"source", b"forged"))
    checkpoint.recover(startup=True)
    assert path.with_suffix(".invalid").exists() and not path.exists()


def test_cancel_fences_even_individually_paused_request(admin_client, db, monkeypatch):
    from uuid import uuid4

    from app.ocr_worker import process_job

    install(db)
    c = admin_client
    base = "/api/v3/imports"
    batch = str(uuid4())
    params = dict(
        batch=batch,
        model="local-api2",
        profile=c.get("/api/ai/config").json()["active_profiles"]["local-api2"],
    )
    jid = c.post(base, params=params, files={"file": ("cancel.md", b"Why pause?", "text/markdown")}).json()[
        "id"
    ]
    process_job(jid)
    job = c.get(f"{base}/{jid}/stages").json()["jobs"][0]["id"]

    def act(action):
        key = "batch:" + batch
        pre = c.get(base + "/control/preview", params={"key": key}).json()
        c.post(
            base + "/control",
            json=dict(
                key=key,
                action=action,
                expected_revision=pre["revision"],
                preview_hash=pre["preview_hash"],
                idempotency_key=str(uuid4()),
            ),
        ).raise_for_status()

    def late(*a, **kw):
        c.post(f"/api/ai/jobs/{job}/pause").raise_for_status()
        act("cancel")
        assert not c.get(base + "/batches/" + batch).json()["active"]
        assert c.post(base + "/batches/" + batch + "/withdraw?preview=true").is_success
        act("resume_safe")
        return {"questions": []}, {"tokens": 1}

    monkeypatch.setattr(ai.ai_provider, "generate", late)
    assert ai.run_next() and not ai.run_next()
    db.expire_all()
    j = db.get(ai.AIJob, job)
    assert j.error_code == "result_unknown" and not j.results
    assert db.scalar(select(Dispatch)).state == "unknown"


def test_raise_one_to_eight_then_drain_to_three_and_reuse_one_category(admin_client, db, monkeypatch):
    from uuid import uuid4

    from app.models import Category, Content, Tag
    from app.ocr_worker import process_job

    c = admin_client
    install(db)
    from app.common import taxonomy_key

    for category in db.scalars(select(Category)):
        if taxonomy_key(category.name) == "c++":
            db.delete(category)
    db.commit()
    profile = c.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    names = [
        "智能指针",
        "虚函数表",
        "移动构造",
        "模板推导",
        "内存对齐",
        "右值引用",
        "析构顺序",
        "命名空间",
        "重载解析",
    ]
    for name in names:
        jid = c.post(
            "/api/v3/imports",
            params=dict(batch=str(uuid4()), model="local-api2", profile=profile),
            files={"file": (name + ".md", ("解释" + name + "？").encode(), "text/markdown")},
        ).json()["id"]
        process_job(jid)
    reached = threading.Condition()
    release = threading.Event()
    calls = []

    def respond(profile, prompt, unit, **kwargs):
        with reached:
            calls.append(unit["blocks"][0][1])
            alias = ["CPP", "cpp", "C++"][len(calls) % 3]
            reached.notify_all()
        assert release.wait(30)
        return {
            "questions": [
                dict(
                    question=unit["primary_block_ids"][0],
                    new_category=alias,
                    tags=["语言机制"],
                    certainty="high",
                    rationale="C++",
                )
            ]
        }, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)

    def limit(n, revision):
        response = c.put(url, json=dict(limit=n, expected_revision=revision))
        response.raise_for_status()
        return response.json()

    limit(1, 0)
    with ThreadPoolExecutor(8) as pool:
        jobs = [pool.submit(ai.run_next)]
        try:
            with reached:
                assert reached.wait_for(lambda: len(calls) == 1, 10)
            assert not ai.run_next()
            assert limit(8, 1)["inflight"] == 1
            jobs.extend(pool.submit(ai.run_next) for _ in range(7))
            with reached:
                assert reached.wait_for(lambda: len(calls) == 8, 15)
            assert limit(3, 2)["inflight"] == 8
            assert not ai.run_next()
        finally:
            release.set()
        assert all(f.result() for f in jobs)
    assert ai.run_next() and not ai.run_next()
    db.expire_all()
    ids = list(db.scalars(select(Content.category_id).where(Content.kind == "question")))
    assert len(ids) == 9 and len(set(ids)) == 1
    assert db.get(Category, ids[0]).name == "C++"
    assert len(list(db.scalars(select(Tag).where(Tag.name == "语言机制")))) == 1


def test_shared_provider_group_and_minute_quota(admin_client, db):
    install(db)
    for endpoint in [url, url.replace("api2", "api")]:
        admin_client.put(
            endpoint, json=dict(expected_revision=0, limit=4, group="account", group_limit=1, rpm=1)
        ).raise_for_status()
    cap = scheduling.Capacity(db)
    p = cap.providers["local-api2"]
    other = cap.providers["local-api"]
    d = scheduling.reserve(db, p, cap.view(p))
    assert scheduling.Capacity(db).view(other)["reason"] == "共享额度组已满"
    d.state = "applied"
    db.flush()
    cap = scheduling.Capacity(db)
    assert not cap.view(other)["reason"]
    assert cap.view(p)["reason"] == "等待下一分钟的请求额度"


def test_crop_permission_bound_to_batch_and_provider(admin_client, db):
    from uuid import uuid4

    install(db)
    c = admin_client
    profiles = c.get("/api/ai/config").json()["active_profiles"]
    base = "/api/v3/imports"
    auth = dict(model="local-api2", profile=profiles["local-api2"], format_ai=True, table_model="local-api")
    manifest = dict(
        batch=str(uuid4()), files=[dict(name="sample.pdf", size=12, sha256="0" * 64)], automatic=auth
    )

    def post():
        return c.post(base + "/batches", json=manifest)

    assert post().status_code == 422
    auth["table_profile"] = profiles["local-api2"]
    assert post().status_code == 409
    auth["table_profile"] = profiles["local-api"]
    auth["format_ai"] = False
    assert post().status_code == 422
    auth["format_ai"] = True
    assert post().json()[0]["table_model"] == "local-api"
    assert c.get(base + "/uploads").json()[0]["table_model"] == "local-api"
    auth.pop("table_model")
    auth.pop("table_profile")
    assert post().status_code == 409


@pytest.mark.parametrize(("spool_full", "cancel"), [(False, False), (True, False), (True, True)])
def test_sqlite_full_pauses_admission_and_keeps_returned_response(
    admin_client, db, tmp_path, monkeypatch, spool_full, cancel
):
    import errno

    from sqlalchemy import event

    from app import response_checkpoint, storage_retry
    from app.db import engine

    install(db)
    j = queue(db)
    other = queue(db, "local-api")
    db.close()
    with engine.connect() as conn:
        conn.exec_driver_sql("VACUUM")
    monkeypatch.setattr(storage_retry, "READY", tmp_path / storage_retry.READY.name)
    monkeypatch.setattr(storage_retry, "BLOCKED", tmp_path / storage_retry.BLOCKED.name)
    storage_retry.ready()
    monkeypatch.setattr(response_checkpoint, "ROOT", tmp_path / "receipts")
    if spool_full:

        def no_space(*args):
            raise OSError(errno.ENOSPC, "full")

        monkeypatch.setattr(response_checkpoint, "stage", no_space)
    calls = []
    full = False
    waits = []

    def cap_pages(conn, *args):
        count = conn.execute("PRAGMA page_count").fetchone()[0]
        conn.execute(f"PRAGMA max_page_count={count if full else 1073741823}")

    def generate(*args, **kwargs):
        nonlocal full
        calls.append(1)
        full = True
        return {"body_md": "x" * 90000}, {"tokens": 5}

    def restore_space(delay):
        nonlocal full
        waits.append(delay)
        assert waits == [2]
        assert storage_retry.BLOCKED.exists()
        runtime = admin_client.get("/api/v3/ai/runtime").json()
        assert all(p["effective"] == 0 and "存储" in p["reason"] for p in runtime["providers"])
        assert not ai.run_next()
        assert bool(list(response_checkpoint.ROOT.glob("*.json"))) != spool_full
        full = False
        if cancel:
            import os
            import subprocess
            import sys
            from pathlib import Path

            # The web process does not share the worker's in-memory pause counter.
            subprocess.run(
                [sys.executable, "-c", "from app.storage_retry import blocked; assert blocked()"],
                cwd=Path(__file__).resolve().parents[1],
                env={**os.environ, "WORKSPACE_DATA_DIR": str(tmp_path)},
                check=True,
                timeout=30,
            )
            admin_client.post(f"/api/ai/jobs/{j.id}/cancel").raise_for_status()

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    monkeypatch.setattr(storage_retry, "sleep", restore_space)
    event.listen(engine, "checkout", cap_pages)
    try:
        assert ai.run_next()
    finally:
        event.remove(engine, "checkout", cap_pages)
        engine.dispose()
    assert calls == [1] and waits == [2] and not storage_retry.blocked()
    assert db.get(ai.AIJob, other.id).status == "queued"
    restored = db.get(ai.AIJob, j.id)
    if cancel:
        assert restored.status == "cancelled" and not restored.results
        assert db.scalar(select(Dispatch)).state == "discarded"
    else:
        assert restored.status == "completed" and len(restored.results[0]["body_md"]) == 90000
    assert len(restored.runs) == 1 and not list(response_checkpoint.ROOT.glob("*.json"))


@pytest.mark.parametrize(
    ("error_code", "expected_status", "expected_error", "expected_dispatch"),
    [
        ("rate_limited", "queued", "rate_limited", "failed"),
        ("timeout", "interrupted", "result_unknown", "unknown"),
    ],
)
def test_worker_persists_provider_failure_after_sqlite_read_only(
    admin_client, db, monkeypatch, tmp_path, error_code, expected_status, expected_error, expected_dispatch
):
    import sqlite3

    from sqlalchemy import event

    from app import storage_retry
    from app.db import engine

    install(db)
    job = queue(db)
    other = queue(db, "local-api")
    monkeypatch.setattr(storage_retry, "READY", tmp_path / "ready")
    monkeypatch.setattr(storage_retry, "BLOCKED", tmp_path / "blocked")
    storage_retry.ready()
    calls, waits, storage_errors = [], [], []
    read_only = False

    def restrict(conn, *args):
        conn.execute(f"PRAGMA query_only={'ON' if read_only else 'OFF'}")

    def observe(ctx):
        storage_errors.append(ctx.original_exception.sqlite_errorcode)

    def fail(*args, **kwargs):
        nonlocal read_only
        calls.append(1)
        read_only = True
        raise ai.ai_provider.ProviderError(error_code, 35)

    def restore(delay):
        nonlocal read_only
        waits.append(delay)
        assert storage_retry.blocked() and storage_retry.BLOCKED.exists()
        assert not ai.run_next()
        read_only = False

    monkeypatch.setattr(ai.ai_provider, "generate", fail)
    monkeypatch.setattr(storage_retry, "sleep", restore)
    event.listen(engine, "checkout", restrict)
    event.listen(engine, "handle_error", observe)
    try:
        assert ai.run_next()
    finally:
        event.remove(engine, "checkout", restrict)
        event.remove(engine, "handle_error", observe)
        engine.dispose()
    assert waits == [2] and storage_errors == [sqlite3.SQLITE_READONLY]
    assert calls == [1] and not storage_retry.blocked()
    db.expire_all()
    assert (job.status, job.error_code, job.attempt) == (expected_status, expected_error, 1)
    assert (job.runs[0]["error_code"], len(job.runs)) == (error_code, 1)
    assert other.status == "queued"
    dispatch = db.scalar(select(Dispatch).where(Dispatch.job_id == job.id))
    assert dispatch.state == expected_dispatch
    if error_code == "rate_limited":
        assert dispatch.retry_at and db.get(scheduling.ProviderSchedule, "local-api2").cooldown_until
    else:
        path = f"/api/v3/ai/jobs/{job.id}/resend"
        unauthorized = {"attempt": job.attempt, "confirm_possible_charge": False}
        assert admin_client.post(path, json=unauthorized).status_code == 409


def test_partial_temp_is_quarantined(tmp_path, monkeypatch):
    from app import response_checkpoint as checkpoint

    monkeypatch.setattr(checkpoint, "ROOT", tmp_path)
    (tmp_path / "partial.tmp").write_bytes(b'{"body":')
    checkpoint.recover(startup=True)
    assert (tmp_path / "partial.invalid").exists()


def test_storage_full_while_applying_replays_only_local_transaction(db, monkeypatch, tmp_path):
    from app import ai_business, storage_retry

    install(db)
    job = queue(db)
    calls = []
    applies = []
    waits = []
    original = ai_business.apply_unit
    monkeypatch.setattr(storage_retry, "READY", tmp_path / "ready")
    monkeypatch.setattr(storage_retry, "BLOCKED", tmp_path / "blocked")
    storage_retry.ready()

    def generate(*args, **kwargs):
        calls.append(1)
        return {"body_md": "retained"}, {"tokens": 3}

    def apply(session, *args):
        applies.append(1)
        conn = session.connection()
        if len(applies) == 1:
            count = conn.exec_driver_sql("PRAGMA page_count").scalar_one()
            conn.exec_driver_sql(f"PRAGMA max_page_count={count}")
            # Exercise SQLite rolling back the outer transaction and its savepoint.
            conn.exec_driver_sql("UPDATE ai_jobs SET error_code=hex(zeroblob(2000000))")
        conn.exec_driver_sql("PRAGMA max_page_count=1073741823")
        return original(session, *args)

    def wait(delay):
        assert storage_retry.blocked() and not waits
        waits.append(delay)

    monkeypatch.setattr(storage_retry, "sleep", wait)
    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    monkeypatch.setattr(ai_business, "apply_unit", apply)
    try:
        assert ai.run_next()
    finally:
        from app.db import engine

        engine.dispose()
    db.refresh(job)
    assert job.status == "completed" and job.results == [{"body_md": "retained"}]
    assert calls == [1] and applies == [1, 1] and waits == [2]


def test_simultaneous_storage_waiters_release_only_after_last_save(tmp_path, monkeypatch):
    import errno

    from app import storage_retry

    monkeypatch.setattr(storage_retry, "READY", tmp_path / "ready")
    monkeypatch.setattr(storage_retry, "BLOCKED", tmp_path / "blocked")
    storage_retry.ready()
    attempts = [0, 0]

    def write(i):
        attempts[i] += 1
        if attempts[i] == 1:
            raise OSError(errno.ENOSPC, "full")
        assert storage_retry.blocked()

    def wait(delay):
        assert delay == 2
        if not attempts[1]:
            storage_retry.retry(write, 1)
            assert storage_retry.BLOCKED.exists()

    monkeypatch.setattr(storage_retry, "sleep", wait)
    storage_retry.retry(write, 0)
    assert attempts == [2, 2] and not storage_retry.blocked()
