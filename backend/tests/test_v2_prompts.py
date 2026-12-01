from test_v2_provider import install

from app import ai, ai_provider
from app.db import SessionLocal


def test_publish_rollback_and_comparison(admin_client, monkeypatch):
    c = admin_client
    with SessionLocal() as db:
        install(db)
    group = "review_and_reflection"
    path = "/api/ai/prompts/" + group
    first = c.get(path).json()["active_id"]
    second = c.post(path, json={"system_prompt": "new prompt", "examples": [{"one": "two"}]}).json()["id"]
    assert second != first and c.get(path).json()["active_id"] == first
    assert c.post(path + f"/publish/{second}").is_success
    with SessionLocal() as db:
        j = ai.enqueue(db, kind="probe", role="text", prompt_group=group, payload={"probe": "text"})
        db.commit()
        job_id = j.id
    assert c.post(path + f"/publish/{first}").is_success
    assert c.get(f"/api/ai/jobs/{job_id}").json()["prompt_snapshot"]["id"] == second
    with SessionLocal() as db:
        j = ai.enqueue(db, kind="probe", role="text", prompt_group=group, payload={"probe": "text"})
        assert j.prompt_version_id == first
        db.rollback()
    c.post(f"/api/ai/jobs/{job_id}/cancel")
    r = c.post(
        "/api/ai/evaluation",
        json={
            "models": ["model-a", "model-b"],
            "versions": [first, second],
            "samples": [
                {"inputs": {"text": "one"}, "expected": {"ok": True}},
                {"inputs": {"text": "two"}, "expected": {"ok": False}},
            ],
        },
    )
    ids = r.json()["job_ids"]
    assert len(ids) == 4
    monkeypatch.setattr(
        ai_provider,
        "generate",
        lambda profile, prompt, unit, **kw: ({"ok": True}, {"tokens": 11, "latency_ms": 3}),
    )
    while ai.run_next():
        pass
    for id in ids:
        data = c.get(f"/api/ai/jobs/{id}").json()
        assert data["status"] == "completed" and data["progress_done"] == 2
        assert [r["passed"] for r in data["runs"]] == [True, False]
        assert data["tokens"] == 22 and data["latency_ms"] == 6
        assert data["runs"][0]["input_hash"] != data["runs"][1]["input_hash"]
