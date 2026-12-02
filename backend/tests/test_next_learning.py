from datetime import UTC, datetime, timedelta

from sqlalchemy import event

from app.analytics import analytics_data
from app.models import Plan, ReviewCard, StudySession, Task


def test_due_matches_queue_and_preserves_history(admin_client, db):
    q = admin_client.post("/api/content", json={"kind": "question", "title": "scope"}).json()["id"]
    assert admin_client.post(f"/api/reviews/{q}", json={"rating": 3}).is_success
    db.get(ReviewCard, q).due = datetime.now(UTC) - timedelta(days=1)
    db.commit()
    assert admin_client.get("/api/reviews").json()["total"] == analytics_data(db)["summary"]["due"] == 1
    assert admin_client.patch(f"/api/content/{q}", json={"status": "archived"}).is_success
    assert admin_client.get("/api/reviews").json()["total"] == analytics_data(db)["summary"]["due"] == 0
    assert analytics_data(db)["summary"]["review_count"] == 1


def test_retry_requires_same_review_payload(admin_client):
    q = admin_client.post("/api/content", json={"kind": "question", "title": "retry"}).json()["id"]
    body = {"rating": 3, "answer": "first", "request_id": "same-click"}
    assert admin_client.post(f"/api/reviews/{q}", json=body).is_success
    assert admin_client.post(f"/api/reviews/{q}", json=body).json()["duplicate"]
    assert admin_client.post(f"/api/reviews/{q}", json={**body, "rating": 1}).status_code == 409


def test_resumed_segment_at_dst_fold(admin_client, db, monkeypatch):
    from app import analytics

    now = datetime(2026, 11, 1, 10, tzinfo=UTC)
    monkeypatch.setattr(analytics, "utcnow", lambda: now)
    assert admin_client.patch("/api/settings", json={"timezone": "America/New_York"}).is_success
    start = now - timedelta(hours=5)
    end = start + timedelta(hours=2)
    for old in (0, 10):
        db.add(
            StudySession(
                started_at=start - timedelta(days=old),
                ended_at=end,
                status="ended",
                elapsed_seconds=7200,
                segments=[{"start": start.isoformat(), "end": end.isoformat(), "seconds": 7200}],
            )
        )
    db.commit()
    data = analytics_data(db, 1)
    assert data["summary"]["today_seconds"] == 14400
    assert data["heatmap"][0]["study_sessions"] == 1


def test_task_page_batches_aggregates_and_filters_dates(admin_client, db):
    plan = Plan(title="calendar")
    db.add(plan)
    db.flush()
    tasks = [Task(title=f"item {i}", plan_id=plan.id, due_date="2026-12-01") for i in range(50)]
    db.add_all([*tasks, Task(title="next month", due_date="2027-01-01")])
    db.flush()
    db.add(StudySession(task_id=tasks[0].id, elapsed_seconds=90, status="ended"))
    db.commit()
    statements = []

    def trace(conn, cursor, statement, *_):
        statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", trace)
    try:
        data = admin_client.get("/api/tasks?start=2026-12-01&end=2026-12-31").json()
    finally:
        event.remove(db.bind, "before_cursor_execute", trace)
    assert data["total"] == 50
    assert data["items"][0]["actual_minutes"] == 1.5
    assert all(t["plan_title"] == "calendar" for t in data["items"])
    assert len([s for s in statements if "sum(" in s.lower()]) == 1
    assert admin_client.get("/api/tasks?start=2026-12-31&end=2026-12-01").status_code == 422


def test_simultaneous_first_ratings_apply_each_intent_once(admin_client, db):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import Content, ReviewLog
    from app.reviews import rate_review
    from app.schemas import ReviewIn

    question = admin_client.post("/api/content", json={"kind": "question", "title": "同一张卡"}).json()
    ident = question["id"]
    original = db.get(Content, ident)
    original_stamp, original_version = original.updated_at, original.version
    start = Barrier(4)

    def submit(key):
        with SessionLocal() as session:
            start.wait(timeout=5)
            return rate_review(ident, ReviewIn(rating=3, answer=key, request_id=key), session)

    with ThreadPoolExecutor(max_workers=4) as pool:
        requests = [pool.submit(submit, key) for key in ("first", "second", "first", "second")]
        result = [request.result(timeout=15) for request in requests]
    assert sum(row["duplicate"] for row in result) == 2
    assert db.get(ReviewCard, ident).review_count == 2
    assert db.scalar(select(func.count()).select_from(ReviewLog).where(ReviewLog.content_id == ident)) == 2
    db.refresh(original)
    assert (original.updated_at, original.version) == (original_stamp, original_version)
