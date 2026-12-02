"""The provider substitute exercises checkpointing and mutation boundaries, not model quality."""

import pytest
from sqlalchemy import select

from app import ai, ai_config, ai_provider
from app.ai_models import AIJob


def test_selection_job_is_scoped_to_version_and_only_returns_suggestions(admin_client, db, monkeypatch):
    c = admin_client
    body = "🍃私有开头\n线程在等待条件时释放锁。\n保密尾部"
    quote = "线程在等待条件时释放锁。"
    note = c.post("/api/content", json={"kind": "note", "title": "选区", "body": body}).json()
    profile = {
        "providers": [
            {
                "id": "test",
                "name": "Fixture",
                "protocol": "openai_responses",
                "base_url": "http://127.0.0.1:9/v1",
                "credential_ref": "none",
            }
        ],
        "models": [{"id": "fixture", "provider_id": "test", "model_id": "test"}],
    }
    ai_config.put_private(db, "ai_registry", profile)
    db.commit()
    path = f"/api/v2/notes/{note['id']}/selection-suggestions"
    data = {
        "version": note["version"],
        "model_id": "fixture",
        "action": "extract",
        "profile_hash": c.get("/api/ai/config").json()["active_profiles"]["fixture"],
        "start": body.index(quote),
        "quote": quote,
    }
    assert c.post(path, json={**data, "profile_hash": "0" * 64}).status_code == 409
    assert c.post(path, json={**data, "start": 0}).status_code == 409
    assert c.post(path, json={**data, "version": 82}).status_code == 409
    assert c.post(path, json=data).status_code == 201

    def generate(_profile, _prompt, unit, **_options):
        assert unit["selection"] == quote
        assert "私有开头" not in str(unit) and "保密尾部" not in str(unit)
        return {"body_md": "- 测试替身的建议"}, {"tokens": 19, "latency_ms": 2}

    monkeypatch.setattr(ai_provider, "generate", generate)
    assert ai.run_next()
    result = c.get(path).json()["items"][0]
    assert result["status"] == "completed" and result["body_md"] == "- 测试替身的建议"
    assert c.get(f"/api/content/{note['id']}").json()["body"] == body
    assert db.scalar(select(AIJob)).max_calls == 2
    c.post("/api/auth/logout")
    assert c.get(path).status_code == 401
    assert c.post(path, json=data).status_code == 401


@pytest.mark.parametrize(
    "solutions,expected",
    [
        (
            [{"title": "解法", "code": "ok", "private_notes": "私有"}, "legacy"],
            [{"title": "解法", "code": "ok"}],
        ),
        ("legacy", []),
    ],
)
def test_public_algorithm_projects_only_solution_fields(admin_client, solutions, expected):
    c = admin_client
    item = c.post(
        "/api/content",
        json={
            "kind": "algorithm",
            "title": "题目",
            "visibility": "public",
            "status": "published",
            "extra": {"solutions": solutions},
        },
    ).json()
    assert c.get(f"/api/public/content/{item['id']}").status_code == 404
    assert c.patch("/api/settings", json={"modules": {"algorithms": True}}).is_success
    result = c.get(f"/api/public/content/{item['id']}")
    assert result.is_success, result.text
    assert result.json()["extra"]["solutions"] == expected
    assert c.get(f"/api/content/{item['id']}").json()["extra"]["solutions"] == solutions


def test_old_restore_tab_leaves_new_edit_intact(admin_client):
    c = admin_client
    item = c.post("/api/content", json={"kind": "note", "title": "初版", "body": "A"}).json()
    path = f"/api/content/{item['id']}"
    c.patch(path, json={"body": "B"})
    rev = c.get(path + "/revisions").json()["items"][0]["id"]
    version = c.get(path).json()["version"]
    c.patch(path, json={"body": "C"})
    assert c.post(f"{path}/restore/{rev}?expected_version={version}").status_code == 409
    assert c.get(path).json()["body"] == "C"
