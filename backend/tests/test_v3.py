from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app import ingestion
from app.document_ir import read_ir
from app.models import Category, Content, ImportJob
from app.ocr_worker import process_job
from app.v2_models import ImportReview


def test_classification_retry_includes_only_complete_source_ranges_without_a_prior():
    from app.document_ir import build_ir
    from app.import_audit import retry_categories

    source = "### What is a queue?\nFIFO.\n### How is it stored?\nIn memory.\nOn disk."
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=source)], 1)
    first, second, third, fourth, fifth = [b["id"] for b in ir["blocks"]]
    drafts = [
        dict(id=first, question_block_ids=[first], answer_block_ids=[second]),
        dict(id=third, question_block_ids=[third], answer_block_ids=[fourth]),
    ]
    job = SimpleNamespace(max_calls=0, units=[dict(categories=[])], payload={})
    assert retry_categories(job, SimpleNamespace(drafts=drafts, version=3), ir)
    unit = job.units[-1]
    assert [(d["id"], d["prior"]) for d in unit["candidates"]] == [(first, "")]
    assert unit["candidates"][0]["answer"] == [second]
    assert fifth not in {bid for bid, _ in unit["candidates"][0]["blocks"]}


def test_private(client):
    assert client.get("/api/v3/overview").status_code == 401


def test_overview_and_answers(admin_client):
    c = admin_client

    def create(kind):
        r = c.post("/api/content", json={"kind": kind, "title": kind})
        assert r.is_success, r.text
        return r.json()["id"]

    q = create("question")
    create("note")
    p1, p2 = create("project"), create("project")
    overview = c.get("/api/v3/overview").json()
    assert overview["notes"] == overview["questions"] == overview["days"][overview["today"]]["notes"] == 1
    path = f"/api/v3/answers/{q}"
    a = c.post(
        path, json=dict(kind="project", project_ids=[p1, p2], label="example", body_md="first")
    ).json()["id"]
    c.post(path, json=dict(kind="personal", label="own", body_md="second")).raise_for_status()
    library = f"/api/answers/{q}"
    for score, expected in [(6, 422), (5, 200)]:
        assert (
            c.patch(f"{library}/entries/{a}", json=dict(expected_revision=1, stars=score)).status_code
            == expected
        )
    entry = c.get(library).json()["entries"][0]
    assert entry["stars"] == 5 and entry["project_ids"] == [p1, p2]
    assert (
        c.patch(f"{library}/entries/{a}", json=dict(expected_revision=1, visibility="public")).status_code
        == 422
    )


def test_auto_import_atomic_and_uncertain(admin_client, db):
    jid = admin_client.post(
        "/api/import",
        files={
            "file": (
                "questions.md",
                b"Explain smart pointers?\nWhat is RAII?\nUncertain question?",
                "text/markdown",
            )
        },
    ).json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    job = SimpleNamespace(
        id=15,
        prompt_snapshot={},
        payload=dict(
            import_id=jid,
            document_version=ir["document_version"],
            expected_revision=0,
            request={"automatic": True},
        ),
        units=ingestion.chunk_units(ir, [], "standard"),
    )
    result = {
        "questions": [
            dict(
                question=b["id"],
                certainty="review" if i == 2 else "high",
                rationale="C++ ownership",
                new_category="cpp" if i == 0 else "C++",
                tags=["RAII"],
            )
            for i, b in enumerate(ir["blocks"])
        ]
    }
    ingestion.finish_extraction(db, job, [result])
    assert len(db.get(ImportReview, jid).drafts) == 1
    assert len(db.get(ImportJob, jid).result_ids) == 2
    cats = list(db.scalars(select(Category).where(Category.name.in_(["C++", "C++ 开发"]))))
    assert len(cats) == 1
    assert all(c.visibility == "private" and c.category_id == cats[0].id for c in db.scalars(select(Content)))
    db.rollback()
    assert not db.scalar(select(Content))
    ingestion.finish_extraction(db, job, [result])
    db.commit()
    assert len(db.get(ImportJob, jid).result_ids) == 2


def test_auto_import_holds_broader_similar_question_without_merging(admin_client, db):
    old_title = "Redis 缓存穿透有哪些解决方法？"
    new_title = "如何应对 Redis 的缓存穿透？"
    original = admin_client.post("/api/content", json={
        "kind": "question", "title": old_title, "answer": "保留原来的答案。"
    }).json()
    jid = admin_client.post("/api/import", files={
        "file": ("questions.md", (new_title + "\nWhat is a Rust borrow?").encode(), "text/markdown")
    }).json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    job = SimpleNamespace(
        id=15, prompt_snapshot={},
        payload=dict(import_id=jid, document_version=ir["document_version"], expected_revision=0,
                     request={"automatic": True}),
        units=ingestion.chunk_units(ir, [], "standard"),
    )
    result = {"questions": [
        dict(question=block["id"], certainty="high", rationale="Source question", new_category=category, tags=[])
        for block, category in zip(ir["blocks"], ["Redis", "Rust"], strict=True)
    ]}
    ingestion.finish_extraction(db, job, [result])
    db.commit()
    detail = admin_client.get(f"/api/import/{jid}").json()
    assert len(detail["result_ids"]) == 1
    assert admin_client.get(f"/api/content/{detail['result_ids'][0]}").json()["title"] == "What is a Rust borrow?"
    review = admin_client.get(f"/api/v2/import/{jid}/review").json()
    held, = review["drafts"]
    assert held["title"] == new_title and held["duplicate_id"] is None
    assert "duplicate_candidate" in held["auto_hold"]["reasons"]
    assert held["similar_questions"] == [{"id": original["id"], "title": old_title}]
    response = admin_client.post(f"/api/import/{jid}/confirm", json={
        "idempotency_key": "create-distinct-after-review", "expected_draft_revision": review["version"],
        "items": [{"draft_id": held["id"], "action": "create_question", "expected_duplicate_id": None}],
    })
    assert response.is_success, response.text
    created, = response.json()["created_question_ids"]
    assert created != original["id"]
    assert admin_client.get(f"/api/content/{original['id']}").json()["answer"] == "保留原来的答案。"


@pytest.mark.parametrize("titles,expected_saved", [
    (("### Why does Go not have variant types? {#variant_types}",
      "### Why does Go not have covariant result types? {#covariant_types}"), 2),
    (("### What is a Go interface? {#first}", "### What is a Go interface? {#second}"), 0),
    (("### Explain x == 0? {#equal}", "### Explain x != 0? {#not-equal}"), 0),
    (("### 下面的代码输出什么？ {#question-019-a}", "### 下列代码输出什么？ {#question-019-b}"), 0),
])
def test_same_file_comparison_ignores_heading_anchors_but_preserves_duplicate_review(
    admin_client, db, titles, expected_saved,
):
    response = admin_client.post("/api/import", files={
        "file": ("headings.md", ("\n".join(titles) + "\n").encode(), "text/markdown")
    })
    response.raise_for_status()
    jid = response.json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    job = SimpleNamespace(
        id=15, prompt_snapshot={},
        payload=dict(import_id=jid, document_version=ir["document_version"], expected_revision=0,
                     request={"automatic": True}),
        units=ingestion.chunk_units(ir, [], "standard"),
    )
    result = {"questions": [
        dict(question=block["id"], certainty="high", rationale="Question source", new_category="Go", tags=[])
        for block in ir["blocks"]
    ]}
    ingestion.finish_extraction(db, job, [result])
    db.commit()
    saved = admin_client.get(f"/api/import/{jid}").json()["result_ids"]
    review = admin_client.get(f"/api/v2/import/{jid}/review").json()
    assert len(saved) == expected_saved
    if expected_saved:
        assert [admin_client.get(f"/api/content/{ident}").json()["title"] for ident in saved] == list(titles)
        assert not review["drafts"]
    else:
        assert len(review["drafts"]) == 2
        assert all("same_batch_similar" in d["auto_hold"]["reasons"] for d in review["drafts"])


def test_notebooks(admin_client):
    c = admin_client
    base = "/api/v3/notebooks"
    a = c.post(base + "/folders", json={"name": "A"}).json()["id"]
    b = c.post(base + "/folders", json={"name": "B", "parent_id": a}).json()["id"]
    assert c.put(f"{base}/folders/{a}", json={"name": "A", "parent_id": b}).status_code == 409
    n = c.post(base + "/notes", json={"name": "test", "parent_id": b}).json()["id"]
    assert c.get(base).json()["notes"][0]["folder_id"] == b
    c.put(f"{base}/notes/{n}", json={"parent_id": a}).raise_for_status()
    assert c.get(base).json()["notes"][0]["folder_id"] == a


def test_research_archived(admin_client):
    assert admin_client.post("/api/research", json={}).status_code == 410
    assert admin_client.get("/api/research").status_code == 200


def test_preset_quota_and_snapshot(admin_client):
    c = admin_client
    cat = c.post("/api/categories", json={"name": "Rust"}).json()["id"]
    q = c.post("/api/content", json={"kind": "question", "title": "Ownership", "category_id": cat}).json()
    options = {"category_ids": [cat], "quotas": {str(cat): 2}, "clock": "single", "seconds": 30}
    c.post("/api/v3/practice/presets", json={"name": "daily", "options": options}).raise_for_status()
    assert c.get("/api/v3/practice/presets").json()[0]["options"]["quotas"] == options["quotas"]
    assert c.post("/api/practice", json=options).status_code == 409
    assert c.post("/api/practice", json={**options, "accept_shortfall": True}).json()["question_ids"] == [
        q["id"]
    ]
    n = c.post(
        "/api/content",
        json={"kind": "note", "title": "private", "body": "selected", "personal_notes": "secret"},
    ).json()
    path = f"/api/v3/notebooks/notes/{n['id']}/article"
    assert c.post(path, json={"version": n["version"] + 1}).status_code == 409
    article = c.post(path, json={"version": n["version"]}).json()["id"]
    copy = c.get(f"/api/content/{article}").json()
    assert copy["visibility"] == "private" and copy["body"] == "selected" and not copy["personal_notes"]
    assert c.get(f"/api/public/content/{article}").status_code == 404


def test_archive_roundtrip_and_traversal(admin_client):
    import io
    import zipfile

    c = admin_client
    base = "/api/v3/notebooks"

    def send(raw):
        return c.post(base + "/archive", files={"file": ("notes.zip", raw, "application/zip")})

    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("a/b/n.md", "**example**")
    assert send(raw.getvalue()).json()["count"] == 1
    assert send(c.get(base + "/archive").content).json()["count"] == 1
    with zipfile.ZipFile(raw, "a") as z:
        z.writestr("../bad.md", "no")
    assert send(raw.getvalue()).status_code == 422
    assert len(c.get(base).json()["notes"]) == 2


def test_archive_index_filters_private_articles(admin_client):
    c = admin_client
    for visibility in ("private", "public"):
        c.post(
            "/api/content",
            json=dict(
                kind="article", title=visibility, status="published", visibility=visibility, tags=[visibility]
            ),
        ).raise_for_status()
    rows = c.get("/api/public/articles/index").json()
    assert [r["title"] for r in rows] == ["public"]
    assert set(rows[0]) == {"id", "title", "tags", "category", "created_at"}


@pytest.mark.parametrize("audit,repair", [(False, False), (True, False), (False, True)])
def test_authorized_upload_and_withdraw(admin_client, db, monkeypatch, audit, repair):
    from uuid import uuid4

    from app import ai, ai_config
    from app.ai_models import AIJob
    from app.models import PersonalState

    registry = {
        "providers": [
            dict(
                id="local",
                name="test",
                protocol="openai_responses",
                base_url="http://localhost:9901",
                credential_ref="none",
            )
        ],
        "models": [dict(id="test", provider_id="local", model_id="test")],
        "roles": {"text": "test"},
    }
    ai_config.put_private(db, "ai_registry", registry)
    db.commit()
    c = admin_client
    params = dict(
        batch=str(uuid4()), model="test", profile=c.get("/api/ai/config").json()["active_profiles"]["test"]
    )
    if audit:
        params.update(reviewer="test", reviewer_profile=params["profile"])
    category = c.post("/api/categories", json={"name": "系统语言", "aliases": ["Rust"]}).json()
    assert category["aliases"] == ["Rust"]
    assert c.post("/api/categories", json={"name": "ＲＵＳＴ"}).status_code == 409
    assert c.post("/api/categories", json={"name": "另一个分类", "aliases": ["rust"]}).status_code == 409
    files = {"file": ("test.md", b"Explain ownership\nDefine lifetimes", "text/markdown")}
    assert c.post("/api/v3/imports", params={**params, "profile": "0" * 64}, files=files).status_code == 409
    jid = c.post("/api/v3/imports", params=params, files=files).json()["id"]
    process_job(jid)
    job = db.scalar(select(AIJob))
    assert job and job.status == "queued"
    assert ["Rust", category["id"]] in job.units[0]["category_aliases"]
    assert job.token_budget == job.max_calls == 0
    if repair:
        # Simulate a legacy upload that stopped before sending. Resume must keep its checkpoints.
        job.token_budget = 1
        job.max_calls = 1
        db.commit()
        assert ai.run_next()
        db.refresh(job)
        assert job.status == "budget_exceeded" and not job.runs
        c.post(f"/api/ai/jobs/{job.id}/resume_import").raise_for_status()
        db.refresh(job)
        assert job.token_budget == job.max_calls == 0

    def generate(*args, **kwargs):
        if args[2].get("classification_retry"):
            return {
                "corrections": [
                    dict(
                        id=c["id"],
                        category_id=None,
                        new_category="Rust",
                        rationale="ownership",
                        certainty="high",
                    )
                    for c in args[2]["candidates"]
                ]
            }, {"tokens": 6}
        return {
            "questions": [
                dict(
                    question=b,
                    certainty="review" if repair else "high",
                    rationale="Rust",
                    new_category="Rust",
                )
                for b in job.units[0]["primary_block_ids"]
            ]
        }, {"tokens": 5}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    assert ai.run_next()
    db.expire_all()
    if repair:
        assert job.status == "queued" and job.progress_total == 2
        job.runs = [{**job.runs[0], "tokens": 30_000_000}]
        db.commit()
        assert ai.run_next()
        db.expire_all()
    assert job.status == "completed"
    if audit:
        assert not db.get(ImportJob, jid).result_ids
        reviewer = db.get(AIJob, job.payload["audit_job"])
        assert reviewer.token_budget == reviewer.max_calls == 0
        candidates = reviewer.units[0]["candidates"]
        monkeypatch.setattr(
            ai.ai_provider,
            "generate",
            lambda *a, **kw: (
                {
                    "verdicts": [
                        dict(id=r["id"], decision="review" if i else "accept", reason="check")
                        for i, r in enumerate(candidates)
                    ]
                },
                {"tokens": 6},
            ),
        )
        assert ai.run_next()
        db.expire_all()
        assert len(db.get(ImportJob, jid).result_ids) == 1
        assert db.get(ImportReview, jid).drafts[0]["audit"]["decision"] == "review"
        return
    ids = db.get(ImportJob, jid).result_ids
    assert len(ids) == 2
    assert all(db.get(Content, i).category_id == category["id"] for i in ids)
    db.get(PersonalState, ids[0]).favorite = True
    db.commit()
    path = f"/api/v3/imports/{jid}/withdraw"
    preview = c.post(path + "?preview=true").json()
    assert (preview["removed"], preview["protected"]) == (1, 1)
    assert c.post(path + "?expected=stale").status_code == 409
    db.expire_all()
    assert not db.get(Content, ids[1]).deleted_at
    assert c.post(path + "?expected=" + preview["expected"]).json() == dict(
        removed=ids[1:], protected=ids[:1]
    )
    assert c.post(path).json()["removed"] == []
    db.expire_all()
    assert db.get(Content, ids[1]).deleted_at


def test_folder_trash_restores_only_its_own_docs(admin_client):
    c = admin_client
    root = "/api/v3/notebooks"
    folder = c.post(root + "/folders", json={"name": "资料"}).json()["id"]
    ids = [c.post(root + "/notes", json={"name": n, "parent_id": folder}).json()["id"] for n in ("A", "B")]
    c.delete(f"/api/content/{ids[1]}").raise_for_status()
    url = f"{root}/folders/{folder}"
    assert c.post(url + "/trash").json()["notes"] == 1
    assert not c.get(root).json()["notes"]
    assert c.post(f"/api/content/{ids[0]}/restore-trash").status_code == 409
    c.post(url + "/restore").raise_for_status()
    assert [n["id"] for n in c.get(root).json()["notes"]] == ids[:1]


def test_republish_requires_current_both_versions(admin_client):
    c = admin_client
    n = c.post("/api/content", json={"kind": "note", "title": "Note", "body": "original"}).json()
    path = f"/api/v3/notebooks/notes/{n['id']}/article"
    article = c.post(path, json={"version": n["version"]}).json()["id"]
    c.patch(
        f"/api/content/{article}", json={"visibility": "public", "status": "published"}
    ).raise_for_status()
    n = c.patch(f"/api/content/{n['id']}", json={"body": "changed"}).json()
    assert c.get(f"/api/public/content/{article}").json()["body"] == "original"
    data = dict(version=n["version"], article_version=c.get(path).json()["version"])
    assert c.post(path, json=data).status_code == 409
    c.post(path, json={**data, "replace_published": True}).raise_for_status()
    assert c.get(f"/api/public/content/{article}").json()["body"] == "changed"
    assert c.post(path, json={**data, "replace_published": True}).status_code == 409


def test_stale_practice_cannot_overwrite_or_rate(admin_client):
    c = admin_client
    q = c.post("/api/content", json={"kind": "question", "title": "Q"}).json()["id"]
    sid = c.post("/api/practice", json={"question_ids": [q]}).json()["id"]
    path = f"/api/practice/{sid}/answer"
    c.post(path, json=dict(content_id=q, expected_answer="", answer="first device")).raise_for_status()
    assert (
        c.post(
            path, json=dict(content_id=q, expected_answer="", answer="second device", rating=4)
        ).status_code
        == 409
    )
    answer = c.get(f"/api/practice/{sid}").json()["answers"][0]
    assert answer["answer"] == "first device" and answer["rating"] is None


def test_practice_time_checkpoint_preserves_answers_and_never_rates(admin_client):
    c = admin_client
    first = c.post("/api/content", json={"kind": "question", "title": "Time one"}).json()["id"]
    second = c.post("/api/content", json={"kind": "question", "title": "Time two"}).json()["id"]
    sid = c.post("/api/practice", json={"question_ids": [first, second], "order": "sequential"}).json()["id"]
    time_path = f"/api/v3/practice/{sid}/time"
    answer_path = f"/api/practice/{sid}/answer"
    assert c.post(time_path, json={"content_id": first, "duration_seconds": 11}).json()["duration_seconds"] == 11
    assert c.get("/api/content", params={"question_state": "unpracticed"}).json()["total"] == 2
    c.post(answer_path, json={"content_id": first, "expected_answer": "", "answer": "我的草稿"}).raise_for_status()
    assert c.post(time_path, json={"content_id": first, "duration_seconds": 25}).json()["duration_seconds"] == 25
    assert c.post(time_path, json={"content_id": first, "duration_seconds": 8}).json()["duration_seconds"] == 25
    saved = c.get(f"/api/practice/{sid}").json()["answers"][0]
    assert (saved["answer"], saved["rating"], saved["duration_seconds"]) == ("我的草稿", None, 25)
    assert c.post(time_path, json={"content_id": second, "duration_seconds": 30}).status_code == 409
    assert c.post(time_path, json={"content_id": first, "duration_seconds": 28801}).status_code == 422
    c.patch(f"/api/practice/{sid}", json={"status": "paused"}).raise_for_status()
    assert c.post(time_path, json={"content_id": first, "duration_seconds": 40}).status_code == 409
    c.patch(f"/api/practice/{sid}", json={"status": "active"}).raise_for_status()
    c.post(answer_path, json={"content_id": first, "answer": "我的草稿", "rating": 2}).raise_for_status()
    assert c.post(time_path, json={"content_id": first, "duration_seconds": 40}).status_code == 409
    data = c.get(f"/api/practice/{sid}").json()
    assert data["answers"][0]["duration_seconds"] == 25
    assert data["answers"][0]["rating"] == 2


def test_lease_fences_delayed_result(db, admin_client):
    from datetime import timedelta

    from app import ai, ai_config
    from app.models import utcnow

    ai_config.put_private(
        db,
        "ai_registry",
        dict(
            providers=[
                dict(
                    id="p",
                    name="test",
                    protocol="openai_responses",
                    base_url="http://localhost:1234",
                    credential_ref="none",
                )
            ],
            models=[dict(id="m", provider_id="p", model_id="model")],
            roles={"text": "m"},
        ),
    )
    job = ai.enqueue(
        db,
        kind="extract",
        role="text",
        prompt_group="qa_extraction",
        payload={},
        units=[{"question": "test"}],
    )
    job.status = "running"
    job.attempt = 1
    job.updated_at = utcnow() - timedelta(minutes=5)
    db.commit()
    ai.recover_expired(db)
    db.refresh(job)
    assert (job.status, job.attempt, job.error_code) == ("interrupted", 2, "lease_expired")


def test_review_filters_and_day(admin_client):
    c = admin_client
    q = c.post("/api/content", json={"kind": "question", "title": "Q"}).json()["id"]
    c.post("/api/content", json={"kind": "algorithm", "title": "unrelated"}).raise_for_status()
    assert c.get("/api/content?question_state=missing").json()["total"] == 1
    c.post(
        f"/api/v3/answers/{q}", json=dict(kind="source", label="source", body_md="reference")
    ).raise_for_status()
    assert c.get("/api/content?question_state=missing").json()["total"] == 0
    assert c.get("/api/content?question_state=unpracticed").json()["total"] == 1
    c.post(f"/api/reviews/{q}", json={"rating": 3, "request_id": "v3-day"}).raise_for_status()
    assert c.get("/api/content?question_state=unpracticed").json()["total"] == 0
    day = c.get("/api/v3/overview").json()["today"]
    assert c.get("/api/v3/activity", params={"day": day}).json()["reviews"] == [
        dict(id=q, title="Q", rating=3)
    ]


def test_two_files_finish_together_and_reuse_cpp(admin_client, db):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.db import SessionLocal

    # Exercise creation, not reuse of the default C++ alias covered above.
    db.scalar(select(Category).where(Category.name == "C++ 开发")).name = "系统开发"
    db.commit()
    pending = []
    for title, label in [("Explain shared ownership", "CPP"), ("How does RAII work?", "C++")]:
        jid = admin_client.post(
            "/api/import", files={"file": (label + ".md", title.encode(), "text/markdown")}
        ).json()["id"]
        process_job(jid)
        ir = read_ir(db, jid)
        job = SimpleNamespace(
            id=jid,
            prompt_snapshot={},
            units=ingestion.chunk_units(ir, [], "standard"),
            payload=dict(
                import_id=jid,
                document_version=ir["document_version"],
                expected_revision=0,
                request={"automatic": True},
            ),
        )
        pending.append(
            (
                job,
                dict(
                    questions=[
                        dict(
                            question=ir["blocks"][0]["id"],
                            certainty="high",
                            rationale="language semantics",
                            new_category=label,
                            tags=["RAII"],
                        )
                    ]
                ),
            )
        )
    ready = Barrier(2)

    def finish(pair):
        job, result = pair
        with SessionLocal.begin() as session:
            ready.wait(timeout=5)
            ingestion.finish_extraction(session, job, [result])

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(finish, pending))
    ids = list(db.scalars(select(Category.id).where(Category.name == "C++")))
    assert len(ids) == 1
    assert list(db.scalars(select(Content.category_id))) == ids * 2


def test_category_repair_uses_author_headings_without_crossing_languages_or_chapters():
    from app.auto_import import category_context, category_scope, title_language
    from app.document_ir import build_ir
    from app.import_audit import retry_categories
    from app.question_extraction import chunk_units

    source = (
        "## Types\n"
        "### Is Go an object-oriented language? {#language}\nGo uses interfaces.\n"
        "### How are methods dispatched?\nInterfaces perform dispatch.\n"
        "### How do I copy a list?\nIn Python, use list.copy().\n"
        "### Does Go allow operator overloading?\nGo explicitly omits it.\n"
        "## Types\n### What is a callable?\nIt can be called."
    )

    def context_for(text):
        ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=text)], 1)
        units = chunk_units(ir, [[1, "Python"]], "standard")
        return ir, units, category_context(units, {b["id"]: b for b in ir["blocks"]})

    ir, units, context = context_for(source)
    blocks = ir["blocks"]
    headings = [i for i, b in enumerate(blocks) if b["id"] in units[0]["source_question_ids"]]
    drafts = [
        dict(id=blocks[i]["id"], title=blocks[i]["raw_text"], category_id=1, rationale="Initial classification",
             certainty="high", answer=blocks[i + 1]["raw_text"], question_block_ids=[blocks[i]["id"]],
             answer_block_ids=[blocks[i + 1]["id"]])
        for i in headings
    ]
    assert [category_scope(d, {1: "Python"}, context) for d in drafts] == ["Go", "Go", "", "Go", ""]
    job = SimpleNamespace(max_calls=0, units=units, payload={})
    assert retry_categories(job, SimpleNamespace(drafts=drafts, version=1), ir)
    first, unnamed, last = job.units[-1]["candidates"]
    assert not first.get("nearby_questions") and not last.get("nearby_questions")
    assert [bid for bid, _ in unnamed["blocks"]] == unnamed["stem"] + unnamed["answer"]
    assert [bid for bid, _ in unnamed["nearby_questions"]] == [first["id"], last["id"]]
    _, _, mixed = context_for(source.replace("How do I copy a list?", "Does Python support list slicing?"))
    assert not mixed
    assert not title_language("Is Go an ancient board game?")
    assert not title_language("Can go types work in this search?")
    assert not title_language("Does Rust interoperate with Python modules?")


def test_category_review_reads_the_author_chapter_across_extraction_units():
    from app.auto_import import category_context, category_scope
    from app.document_ir import build_ir

    text = (
        "# The Rust Project\n### What is the project goal?\nA safe systems language.\n"
        "# Performance\n### How fast is Rust?\nUse benchmarks.\n"
        "### Why is there no integrated benchmarking?\nIt's only available on nightly.\n"
        "### Why are Rust's HashMaps slow?\nCollisions have a cost.\n"
        "### Does Rust have a runtime?\nSome library components act as a runtime.\n"
        "# Performance\n### Why is latency variable?\nScheduling varies.\n"
    )
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=text)], 1)
    blocks = {b["id"]: b for b in ir["blocks"]}
    ordered = list(blocks)
    units = [
        dict(primary_block_ids=ordered[first:last], source_question_ids=[
            bid for bid in ordered[first:last] if blocks[bid]["raw_text"].startswith("### ")
        ])
        for first, last in ((0, 4), (4, 6), (6, 10), (10, len(blocks)))
    ]
    context = category_context(units, blocks)
    categories = {1: "Python", 2: "Computer Science", 3: "Django"}
    draft = dict(id=ordered[1], title=blocks[ordered[1]]["raw_text"], category_id=1, answer="A systems language.")
    assert context[draft["id"]] == ("Rust", [[ordered[0], "The Rust Project"]])
    assert category_scope(draft, categories, context) == "Rust"
    assert category_scope({**draft, "answer": "This actually concerns Python."}, categories, context) == ""
    assert category_scope({**draft, "category_id": 3}, categories, context) == ""
    assert category_scope(dict(id=ordered[6], title=blocks[ordered[6]]["raw_text"], category_id=2), categories, context) == "Rust"
    assert category_scope(dict(title="Why are Rust's HashMaps slow?", category_id=2), categories) == "Rust"
    assert category_scope(dict(title="Does Rust have a runtime?", category_id=2), categories) == "Rust"
    assert ordered[-2] not in context
    assert ordered[1] not in category_context(units[1:], blocks)
    partial = [{**u, "primary_block_ids": [bid for bid in u["primary_block_ids"] if bid != ordered[-3]]} for u in units]
    assert ordered[-2] not in category_context(partial, blocks)
