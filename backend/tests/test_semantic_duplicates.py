import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_intake import install_model

from app import ai, import_audit, ingestion, semantic_duplicates
from app.ai_models import AIJob
from app.db import SessionLocal
from app.models import Content
from app.ocr_worker import process_job


def candidate():
    return dict(
        id="block-1", title="如何应对 Redis 的缓存穿透？", question_block_ids=["block-1"],
        answer_block_ids=[], answer="",
    )


def test_semantic_clearance_requires_all_current_candidates_and_unchanged_evidence(admin_client, db):
    existing = admin_client.post("/api/content", json={
        "kind": "question", "title": "Redis 缓存穿透有哪些解决方法？", "body": "旧题的题干",
        "answer": "绝不发送的答案", "personal_notes": "绝不发送的私人笔记",
    }).json()
    draft = candidate()
    related = semantic_duplicates.snapshot(db, [draft])[draft["id"]]
    assert len(related) == 1 and related[0]["id"] == existing["id"]
    assert set(related[0]) == {"id", "version", "title", "stem", "fingerprint"}
    assert "绝不发送" not in str(related)
    item = {"related_questions": related}
    verdict = {"duplicate_comparisons": [{"question_id": existing["id"], "relation": "different", "reason": "考点不同"}]}
    semantic_duplicates.record(draft, item, verdict)
    marked, = ingestion.mark_duplicates(db, [draft])
    assert semantic_duplicates.distinct(db, marked)
    assert not semantic_duplicates.distinct(db, {**marked, "title": marked["title"] + " 改动"})
    assert not semantic_duplicates.distinct(db, {**marked, "duplicate_id": existing["id"]})
    for relation in ("same", "uncertain"):
        copy = {**draft}
        semantic_duplicates.record(copy, item, {"duplicate_comparisons": [{**verdict["duplicate_comparisons"][0], "relation": relation}]})
        changed, = ingestion.mark_duplicates(db, [copy])
        assert not semantic_duplicates.distinct(db, changed)
    copy = {**draft}
    semantic_duplicates.record(copy, item, {"duplicate_comparisons": []})
    missing, = ingestion.mark_duplicates(db, [copy])
    assert not semantic_duplicates.distinct(db, missing)
    assert admin_client.patch(f"/api/content/{existing['id']}", json={"body": "题干已修改", "version": existing["version"]}).is_success
    db.expire_all()
    changed, = ingestion.mark_duplicates(db, [draft])
    assert not semantic_duplicates.distinct(db, changed)


def test_semantic_snapshot_omits_oversized_and_exact_titles(admin_client, db):
    draft = candidate()
    old = admin_client.post("/api/content", json={
        "kind": "question", "title": "Redis 缓存穿透有哪些解决方法？", "body": "x" * (semantic_duplicates.MAX_STEM + 1)
    }).json()
    assert semantic_duplicates.snapshot(db, [draft]) == {}
    exact = {**draft, "title": old["title"]}
    assert semantic_duplicates.snapshot(db, [exact]) == {}


def test_fourth_similar_question_invalidates_a_prior_three_question_assessment(db):
    draft = {**candidate(), "title": "Explain shared database lock timeout case"}
    questions = [Content(kind="question", title=f"Explain shared database lock timeout case {i}") for i in range(3)]
    db.add_all(questions)
    db.flush()
    related = semantic_duplicates.snapshot(db, [draft])[draft["id"]]
    verdict = {"duplicate_comparisons": [
        {"question_id": row["id"], "relation": "different", "reason": "要求不同"} for row in related
    ]}
    semantic_duplicates.record(draft, {"related_questions": related}, verdict)
    (before,) = ingestion.mark_duplicates(db, [draft])
    assert not before["similar_overflow"] and semantic_duplicates.distinct(db, before)
    db.add(Content(kind="question", title="Explain shared database lock timeout case 99"))
    db.flush()
    (after,) = ingestion.mark_duplicates(db, [draft])
    assert [q["id"] for q in after["similar_questions"]] == [q["id"] for q in related]
    assert after["similar_overflow"] and not semantic_duplicates.distinct(db, after)
    assert semantic_duplicates.snapshot(db, [draft]) == {}


@pytest.mark.parametrize("titles", [
    ("What is a lease in a queue worker?", "What is a lease in a queue worker?"),
    ("Redis 缓存穿透有哪些解决方法？", "如何应对 Redis 的缓存穿透？"),
])
@pytest.mark.parametrize("audited", [False, True])
def test_concurrent_files_with_same_question_do_not_create_duplicates(admin_client, db, monkeypatch, titles, audited):
    c = admin_client
    profile = install_model(c, db)
    response = c.put("/api/v3/ai/providers/p/scheduling", json={"expected_revision": 0, "limit": 2})
    response.raise_for_status()
    ids = []
    for number, title in enumerate(titles, 1):
        raw = f"{title}\n\nA: Lease explanation from document {number}.\n".encode()
        response = c.post(
            "/api/v3/imports", params={
                "batch": str(uuid4()), "model": "m", "profile": profile,
                **({"reviewer": "m", "reviewer_profile": profile, "semantic_duplicates": True} if audited else {}),
            },
            files={"file": (f"queue-{number}.md", raw, "text/markdown")},
        )
        response.raise_for_status()
        ids.append(response.json()["id"])
        process_job(ids[-1])
    extraction = threading.Barrier(2)
    review = threading.Barrier(2)
    calls = []

    def respond(_profile, prompt, unit, **_kwargs):
        if "candidates" in unit:
            assert all(not row.get("related_questions") for row in unit["candidates"])
            review.wait(timeout=10)
            return {"verdicts": [dict(id=row["id"], decision="accept", reason="Source verified")
                                 for row in unit["candidates"]]}, {}
        assert prompt["group"] == "qa_extraction"
        blocks = {text: bid for bid, text in unit["blocks"]}
        question = next(bid for text, bid in blocks.items() if text in titles)
        answer = next(bid for text, bid in blocks.items() if text.startswith("A: Lease explanation"))
        calls.append(question)
        extraction.wait(timeout=10)
        return {"questions": [dict(question=question, answers=[dict(start=answer, end=answer)],
                                   new_category="Concurrency", rationale="Queue lease", certainty="high")]}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: ai.run_next(), range(2)))
        if audited:
            assert all(pool.map(lambda _: ai.run_next(), range(2)))
    assert results == [True, True] and len(calls) == 2
    assert not ai.run_next()
    db.expire_all()
    questions = db.query(Content).filter(Content.kind == "question", Content.title.in_(titles)).all()
    assert len(questions) == 1
    details = [c.get(f"/api/import/{jid}").json() for jid in ids]
    assert sorted(len(row["result_ids"]) for row in details) == [0, 1]
    waiting = [c.get(f"/api/v2/import/{jid}/review").json()["drafts"] for jid in ids]
    (held,) = [row for group in waiting for row in group]
    assert "duplicate_candidate" in held["auto_hold"]["reasons"]
    assert held["duplicate_id"] == questions[0].id or questions[0].id in {
        q["id"] for q in held["similar_questions"]
    }


@pytest.mark.parametrize("ids", [[99], [1, 1]])
def test_semantic_reviewer_cannot_reference_unknown_or_repeated_questions(db, ids):
    job = SimpleNamespace(
        prompt_snapshot={"semantic_duplicates": True},
        units=[{"candidates": [{"id": "q", "related_questions": [{"id": 1}]}]}],
    )
    result = {"verdicts": [{
        "id": "q", "decision": "accept", "reason": "valid source",
        "duplicate_comparisons": [{"question_id": ident, "relation": "different", "reason": "different"}
                                  for ident in ids],
    }]}
    with pytest.raises(ValueError, match="invalid_duplicate_comparison"):
        import_audit.apply(db, job, 0, result)


@pytest.mark.parametrize("relation,parallel", [
    ("different", False), ("same", False), ("uncertain", False), ("missing", False),
    ("changed", False), ("disabled", False), ("checkpoint", False), ("different", True), ("changed", True),
    ("already_four", False), ("added_fourth", False),
])
def test_authorized_semantic_review_preserves_existing_question(admin_client, db, monkeypatch, relation, parallel):
    c = admin_client
    profile = install_model(c, db)
    old = c.post("/api/content", json={
        "kind": "question", "title": "Redis 的缓存穿透是什么？", "body": "旧题题干",
        "answer": "private-answer-secret", "personal_notes": "private-note-secret",
    }).json()
    if relation in ("already_four", "added_fourth"):
        extra = 3 if relation == "already_four" else 2
        db.add_all(Content(kind="question", title=f"Redis 的缓存击穿是什么？示例 {i}") for i in range(extra))
        db.commit()
        (matched,) = ingestion.mark_duplicates(db, [{"title": "Redis 的缓存击穿是什么？"}])
        assert len(matched["similar_questions"]) == 3
        assert matched["similar_overflow"] == (relation == "already_four")
    params = dict(batch=str(uuid4()), model="m", profile=profile, reviewer="m", reviewer_profile=profile,
                  parallel=parallel)
    if relation != "disabled":
        params["semantic_duplicates"] = True
    text = "\n---\n".join(
        f"###### {i}. {title}\n\n<details><summary><b>答案</b></summary>\n<p>\n"
        f"{answer * (600 if parallel else 1)}\n</p>\n</details>\n"
        for i, (title, answer) in enumerate([
            ("Redis 的缓存击穿是什么？", "使用布隆过滤器。"),
            ("Rust 的所有权是什么？", "所有权决定释放时机。"),
        ], 1)
    )
    response = c.post(
        "/api/v3/imports", params=params,
        files={"file": ("questions.md", text.encode(), "text/markdown")},
    )
    response.raise_for_status()
    jid = response.json()["id"]
    process_job(jid)
    reviewed = []

    def respond(_profile, _prompt, unit, **_kwargs):
        if "candidates" not in unit:
            return {"questions": [dict(question=bid, new_category="Redis", rationale="Redis", certainty="high")
                                  for bid in unit["source_question_ids"]]}, {}
        verdicts = []
        for row in unit["candidates"]:
            related = row.get("related_questions", [])
            reviewed.extend(related)
            assert "private-answer-secret" not in str(unit) and "private-note-secret" not in str(unit)
            comparison = [] if relation in ("missing", "disabled", "already_four") else [dict(
                question_id=item["id"],
                relation="different" if relation in ("changed", "checkpoint", "added_fourth") else relation,
                reason="题目约束不同",
            ) for item in related]
            verdicts.append(dict(id=row["id"], decision="accept", reason="题目和答案完整",
                                 **({"duplicate_comparisons": comparison} if relation != "disabled" else {})))
        if relation == "changed" and any(row.get("related_questions") for row in unit["candidates"]):
            with SessionLocal.begin() as session:
                existing = session.get(Content, old["id"])
                existing.body = "处理期间用户修改"
                existing.version += 1
        if relation == "added_fourth" and any(row.get("related_questions") for row in unit["candidates"]):
            assert len(reviewed) == 3
            with SessionLocal.begin() as session:
                session.add(Content(kind="question", title="Redis 的缓存击穿是什么？示例 99"))
        return {"verdicts": verdicts}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    if relation == "checkpoint":
        assert ai.run_next()
        with monkeypatch.context() as interrupted:
            interrupted.setattr(ai, "apply_saved", lambda _: None)
            assert ai.run_next()
        with SessionLocal.begin() as recovery:
            ai.recover_expired(recovery, startup=True)
    while ai.run_next():
        pass
    detail = c.get(f"/api/import/{jid}").json()
    review = c.get(f"/api/v2/import/{jid}/review").json()
    db.expire_all()
    jobs = [(j.kind, j.status, j.error_code) for j in db.query(AIJob).all()]
    if parallel:
        assert any(kind == "extract_part" for kind, _, _ in jobs), jobs
    assert review["drafts"] or detail["result_ids"], (jobs, detail, review)
    saved = [c.get(f"/api/content/{ident}").json()["title"] for ident in detail["result_ids"]]
    assert any("Redis 的缓存击穿" in title for title in saved) == (relation in ("different", "checkpoint"))
    if relation not in ("different", "checkpoint"):
        draft = next(row for row in review["drafts"] if "Redis 的缓存击穿" in row["title"])
        assert "duplicate_candidate" in draft["auto_hold"]["reasons"]
    assert bool(reviewed) == (relation not in ("disabled", "already_four"))
    if relation in ("already_four", "added_fourth"):
        assert draft["similar_overflow"] and len(draft["similar_questions"]) == 3
    if relation == "checkpoint":
        assert len(reviewed) == 1
    current = c.get(f"/api/content/{old['id']}").json()
    assert current["answer"] == "private-answer-secret" and current["personal_notes"] == "private-note-secret"
