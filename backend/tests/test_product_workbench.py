import pytest
from sqlalchemy import func, select

from app import ai, ai_config, ai_provider
from app.ai_models import AIJob
from app.interview import verify
from app.models import Attachment, ImportJob, PracticeAnswer, ReviewLog


def test_continuations_only_return_private_actionable_rows(admin_client, db):
    c = admin_client
    path = "/api/analytics/workbench"
    assert c.get(path).json() == {"review_import": None, "recent_note": None, "recent_research": None}
    note = c.post("/api/content", json={"kind": "note", "title": "活跃笔记", "body": "私人全文"}).json()
    c.post("/api/content", json={"kind": "note", "title": "封存", "status": "archived"})
    for i, status in enumerate(("ready", "imported")):
        attachment = Attachment(
            name=f"fixture-{i}.pdf", storage_key=str(i), size=1, sha256=str(i), mime_type="application/pdf"
        )
        db.add(attachment)
        db.flush()
        db.add(ImportJob(attachment_id=attachment.id, status=status))
    db.commit()
    data = c.get(path).json()
    assert data["review_import"]["title"] == "fixture-0.pdf"
    assert data["recent_note"] == {"id": note["id"], "title": "活跃笔记"}
    c.post("/api/auth/logout")
    assert c.get(path).status_code == 401


def test_interview_followup_is_scoped_repeatable_and_does_not_rate(admin_client, db, monkeypatch):
    c = admin_client
    q = c.post(
        "/api/content", json={"kind": "question", "title": "如何等待条件？", "personal_notes": "私有笔记"}
    ).json()
    session = c.post("/api/practice", json={"mode": "selftest", "question_ids": [q["id"]]}).json()
    path = f"/api/practice/{session['id']}/interview/{q['id']}"
    assert c.get(path).json() == {"target": None, "job": None}
    ai_config.put_private(
        db,
        "ai_registry",
        {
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
            "roles": {"review": "fixture"},
        },
    )
    db.commit()
    approval = c.get(path).json()["target"]["approval"]
    body = {"answer": "循环检查条件", "version": q["version"], "approval": approval}
    assert c.post(path, json={**body, "approval": "0" * 64}).status_code == 409
    assert c.post(path, json={**body, "answer": "  "}).status_code == 422
    first = c.post(path, json=body)
    assert first.status_code == 200, first.text
    assert c.post(path, json=body).json()["id"] == first.json()["id"]

    def generate(profile, prompt, unit, **kwargs):
        assert unit["answer"] == body["answer"] and "私有笔记" not in str(unit)
        return {"quote": "检查条件", "question": "唤醒后为什么还要再次检查条件？"}, {
            "tokens": 10,
            "latency_ms": 3,
        }

    monkeypatch.setattr(ai_provider, "generate", generate)
    assert ai.run_next()
    result = c.get(path).json()["job"]
    assert result["status"] == "completed" and result["result"]["quote"] == "检查条件"
    assert db.scalar(select(func.count()).select_from(AIJob)) == 1
    assert db.scalar(select(func.count()).select_from(ReviewLog)) == 0
    assert db.scalar(select(func.count()).select_from(PracticeAnswer)) == 0
    with pytest.raises(ValueError):
        verify({"answer": body["answer"]}, {"quote": "无原文", "question": "为什么？"})
    c.post("/api/auth/logout")
    assert c.get(path).status_code == 401


def test_research_from_difficult_review_uses_only_selected_self_assessment(admin_client,monkeypatch):
    monkeypatch.setenv("MARGIN_LEGACY_RESEARCH","1")
    from uuid import uuid4

    c = admin_client
    q = c.post("/api/content", json={"kind": "question", "title": "需要再练的题目"}).json()
    path = f"/api/reviews/{q['id']}"
    rated = {"answer": "绝不默认发送我的回答", "rating": 2, "duration_seconds": 12}
    assert c.post(path, json={**rated, "request_id": str(uuid4())}).is_success
    (item,) = c.get("/api/analytics").json()["focus_questions"]
    assert (item["id"], item["rating"], item["difficult_count"]) == (q["id"], 2, 1)
    plan = {
        "request_key": str(uuid4()),
        "review_log_id": item["log_id"],
        "question": "如何复习？",
        "plan": ["找到复习证据"],
    }
    first = c.post("/api/research", json=plan).json()
    assert c.post("/api/research", json=plan).json()["id"] == first["id"]
    run = c.get(f"/api/research/{first['id']}").json()
    (source,) = run["sources"]
    assert run["job"] is None and source["kind"] == "review"
    assert "回答困难" in source["body"] and rated["answer"] not in source["body"]
    assert c.post(path, json={**rated, "rating": 4, "request_id": str(uuid4())}).is_success
    assert c.get("/api/analytics").json()["focus_questions"] == []


def test_upgrade_snapshot_includes_wal_and_original_revision(tmp_path):
    import sqlite3
    from contextlib import closing

    from app.backup import snapshot_before_upgrade

    original = tmp_path / "db.sqlite3"
    with closing(sqlite3.connect(original)) as writer:
        writer.execute("pragma journal_mode=wal")
        writer.execute("create table alembic_version (version_num text)")
        writer.execute("insert into alembic_version values ('previous')")
        writer.execute("create table notes (body text)")
        writer.execute("insert into notes values ('committed in WAL')")
        writer.commit()
        assert snapshot_before_upgrade(original, tmp_path, "previous") is None
        saved = snapshot_before_upgrade(original, tmp_path, "next")
        assert saved and saved.stat().st_mode & 0o077 == 0
        writer.execute("update alembic_version set version_num='next'")
        writer.commit()
    with closing(sqlite3.connect(saved)) as restored:
        assert restored.execute("select version_num from alembic_version").fetchone() == ("previous",)
        assert restored.execute("select body from notes").fetchone() == ("committed in WAL",)


def test_cross_midnight_allocation_preserves_fractional_start_seconds(db):
    from datetime import UTC, date, datetime, timedelta
    from zoneinfo import ZoneInfo

    from app.analytics import study_days
    from app.models import StudySession

    start = datetime(2026, 8, 1, 23, 59, 59, 500000, tzinfo=UTC)
    end = start + timedelta(seconds=10)
    db.add(
        StudySession(
            started_at=start,
            ended_at=end,
            status="completed",
            elapsed_seconds=10,
            segments=[{"start": start.isoformat(), "end": end.isoformat(), "seconds": 10}],
        )
    )
    db.flush()
    days, _ = study_days(db, date(2026, 8, 1), date(2026, 8, 2), ZoneInfo("UTC"), end)
    assert sum(d["seconds"] for d in days.values()) == 10
    last, _ = study_days(db, date(2026, 8, 2), date(2026, 8, 2), ZoneInfo("UTC"), end)
    assert last["2026-08-02"]["seconds"] == days["2026-08-02"]["seconds"]
