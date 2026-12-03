import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.ai_models import AIJob, PromptVersion
from app.answer_models import AnswerEntry, AnswerRevision, QuestionReflection
from app.answers import save_answer
from app.models import ReviewCard


def create(client, kind="question", **fields):
    r = client.post("/api/content", json={"kind": kind, "title": "original fixture", **fields})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_independent_versions_and_fsrs(admin_client, db):
    c = admin_client
    q = create(c, answer="legacy", oral_answer="oral")
    pid = create(c, "project")
    base = f"/api/answers/{q}"
    library = c.get(base).json()
    assert library["entries"][0]["origin_kind"] == "legacy_editor"
    e = library["entries"][0]
    r = c.patch(f"/api/content/{q}", json={"answer": "replacement"})
    assert r.status_code == 200, r.text
    assert c.get(base + f"/entries/{e['id']}/history").json()[0]["body_md"] == "replacement"
    c.patch(base + f"/entries/{e['id']}", json={"expected_revision": 2, "locked": True})
    assert c.patch(f"/api/content/{q}", json={"answer": "will roll back"}).status_code == 409
    assert c.get(f"/api/content/{q}").json()["answer"] == "replacement"

    c.post(f"/api/reviews/{q}/rate", json={"rating": 3, "answer": "learning record"})
    before = db.get(ReviewCard, q)
    snapshot = before.card.copy() if before else None
    personal = c.post(base + "/personal", json={"body_md": "my response"}).json()
    one = save_answer(
        db,
        q,
        "source",
        "source one",
        origin_kind="document",
        source_fingerprint="fixture",
        provenance={"block_ids": ["b001"]},
        created_by="import",
    )
    assert save_answer(db, q, "source", "source one", source_fingerprint="fixture").id == one.id
    ai = save_answer(db, q, "ai", "AI draft", created_by="ai", ai_run_id="1")
    save_answer(
        db,
        q,
        "ai",
        "regenerated",
        entry_id=ai.answer_entry_id,
        expected_revision=1,
        created_by="ai",
        ai_run_id="2",
    )
    project = save_answer(db, q, "project", "project draft", project_id=pid, created_by="ai", ai_run_id="3")
    with pytest.raises(HTTPException):
        save_answer(
            db,
            q,
            "personal",
            "overwritten",
            entry_id=personal["answer_entry_id"],
            expected_revision=1,
            created_by="ai",
            ai_run_id="4",
        )
    db.commit()
    assert db.get(AnswerEntry, project.answer_entry_id).status == "draft"
    assert db.get(AnswerRevision, personal["id"]).body_md == "my response"
    base_e = base + f"/entries/{personal['answer_entry_id']}"
    assert (
        c.post(base_e + "/revisions", json={"expected_revision": 1, "body_md": "edited"}).status_code == 200
    )
    assert c.post(base_e + "/revisions", json={"expected_revision": 1, "body_md": "stale"}).status_code == 409
    assert (
        c.post(base_e + "/restore", json={"expected_revision": 2, "revision_id": personal["id"]}).json()[
            "revision_number"
        ]
        == 3
    )
    assert len(c.get(base_e + "/history").json()) == 3
    assert "edited" in c.get(base + "/export?answer_type=personal&format=markdown").text
    assert (db.get(ReviewCard, q).card if before else None) == snapshot


def test_public_selection_and_search_do_not_disclose_private_text(admin_client, db):
    c = admin_client
    q = create(c, answer="legacyview", visibility="public", status="published")
    c.patch("/api/settings", json={"modules": {"questions": True}})
    base = f"/api/answers/{q}"
    personal = c.post(base + "/personal", json={"body_md": "privatequartz 私题 only"}).json()
    entry = base + f"/entries/{personal['answer_entry_id']}"
    c.patch(entry, json={"preferred": True, "expected_revision": 1})
    c.post(base + "/reflections", json={"body_md": "unlistedreflection"})
    assert c.get(f"/api/public/content/{q}").json()["answer"] == "legacyview"
    for term in ("privatequartz", "私题", "unlistedreflection"):
        assert c.get("/api/public/search", params={"q": term}).json()["total"] == 0
        assert any(x["id"] == q for x in c.get("/api/search", params={"q": term}).json()["items"])
    assert c.patch(entry, json={"visibility": "public", "expected_revision": 1}).status_code == 200
    assert c.get(f"/api/public/content/{q}").json()["answer"] == "privatequartz 私题 only"
    assert c.get("/api/public/search", params={"q": "legacyview"}).json()["total"] == 0
    c.post(entry + "/revisions", json={"body_md": "new private revision", "expected_revision": 1})
    assert c.get(f"/api/public/content/{q}").json()["answer"] == ""
    assert "new private revision" not in c.get("/api/public/search", params={"q": "original"}).text
    assert c.get(base + "/export?format=json").json()["reflections"][0]["body_md"] == "unlistedreflection"


def test_reflection_suggestion_acceptance_is_a_user_revision(admin_client, db):
    c = admin_client
    q = create(c)
    base = f"/api/answers/{q}"
    personal = c.post(base + "/personal", json={"body_md": "before"}).json()
    rid = c.post(
        base + "/reflections", json={"body_md": "clarify", "referenced_answer_revision_id": personal["id"]}
    ).json()["id"]
    p = PromptVersion(group_name="review_and_reflection", version=1, system_prompt="fixture")
    db.add(p)
    db.flush()
    job = AIJob(
        kind="personal_suggestion",
        role="review",
        status="completed",
        prompt_version_id=p.id,
        prompt_snapshot={},
        model_snapshot={},
        units=[{}],
        progress_done=1,
        progress_total=1,
        max_calls=1,
        token_budget=100,
        payload={
            "question_id": q,
            "entry_id": personal["answer_entry_id"],
            "expected_revision": 1,
            "reflection_ids": [rid],
        },
        results=[{"body_md": "suggested response"}],
    )
    db.add(job)
    db.commit()
    pending = base + "/suggestions"
    other = create(c)
    assert c.get(f"/api/answers/{other}/suggestions").json()["item"] is None
    assert c.post(f"/api/answers/{other}/suggestions/{job.id}/accept").status_code == 404
    assert c.post(f"/api/answers/{other}/suggestions/{job.id}/reject").status_code == 404
    second = AIJob(
        kind=job.kind,
        role=job.role,
        status="completed",
        prompt_version_id=job.prompt_version_id,
        prompt_snapshot={},
        model_snapshot={},
        payload=job.payload,
        units=[{}],
        results=[{"body_md": "another suggestion"}],
        progress_done=1,
        progress_total=1,
        max_calls=1,
        token_budget=100,
    )
    db.add(second)
    db.commit()
    current = c.get(pending).json()
    assert current["has_more"] and current["item"]["id"] == second.id
    assert c.get(pending, params={"offset": 1}).json()["item"]["body_md"] == "suggested response"
    assert c.post(f"{pending}/{second.id}/reject").is_success
    assert c.post(f"{pending}/{second.id}/accept").status_code == 409
    assert c.get(pending).json()["item"]["id"] == job.id
    route = base + f"/suggestions/{job.id}/accept"
    result = c.post(route)
    assert result.status_code == 200, result.text
    assert result.json()["created_by"] == "user"
    assert result.json() == c.post(route).json()
    assert c.post(f"{pending}/{job.id}/reject").status_code == 409
    assert c.get(pending).json() == {"item": None, "has_more": False}
    assert db.get(QuestionReflection, rid).incorporated_into_revision_id == result.json()["id"]
    assert db.scalar(select(AnswerRevision.body_md).where(AnswerRevision.id == personal["id"])) == "before"


@pytest.mark.parametrize("suffix", ["", "/entries/1/history", "/reflections", "/suggestions", "/export"])
def test_library_is_private(client, suffix):
    assert client.get("/api/answers/1" + suffix).status_code == 401
