"""API time instants survive SQLite reloads and browser-local timezone differences."""

import io
from datetime import UTC, datetime, timedelta

from PIL import Image
from sqlalchemy import text


def utc_value(value):
    assert isinstance(value, str) and value.endswith(("Z", "+00:00")), value
    parsed = datetime.fromisoformat(value)
    assert parsed.utcoffset() == timedelta(0)
    return parsed


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_sqlite_reload_exports_explicit_utc_across_modules(admin_client, db):
    question = ok(
        admin_client.post("/api/content", json={"kind": "question", "title": "时区回归题"}), 201
    )
    article = ok(
        admin_client.post(
            "/api/content",
            json={"kind": "article", "title": "公开时间", "visibility": "public", "status": "published"},
        ),
        201,
    )
    image = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(image, format="PNG")
    job = ok(
        admin_client.post("/api/import", files={"file": ("timezone.png", image.getvalue(), "image/png")}),
    )
    # Existing databases store UTC text without an offset. Reproduce the exact
    # import-list defect using a legacy row, then read it through a new request.
    db.execute(
        text("UPDATE import_jobs SET created_at = :value WHERE id = :id"),
        {"value": "2026-11-28 14:10:17.768506", "id": job["id"]},
    )
    db.commit()
    reloaded_job = ok(admin_client.get(f"/api/import/{job['id']}"))
    assert utc_value(reloaded_job["created_at"]) == datetime(2026, 11, 28, 14, 10, 17, 768506, UTC)
    utc_value(ok(admin_client.get("/api/import"))["items"][0]["created_at"])
    utc_value(reloaded_job["updated_at"])

    for path in [f"/api/content/{question['id']}", f"/api/public/content/{article['id']}"]:
        content = ok(admin_client.get(path))
        utc_value(content["created_at"])
        utc_value(content["updated_at"])
    revision = ok(admin_client.get(f"/api/content/{question['id']}/revisions"))["items"][0]
    utc_value(revision["created_at"])

    ok(admin_client.post(f"/api/reviews/{question['id']}", json={"rating": 3}))
    history = ok(admin_client.get(f"/api/reviews/{question['id']}/history"))["items"][0]
    utc_value(history["created_at"])
    utc_value(history["due_after"])
    utc_value(ok(admin_client.get(f"/api/content/{question['id']}"))["review_due"])

    task = ok(
        admin_client.post(
            "/api/tasks", json={"title": "日期不应被转换", "due_date": "2026-03-08", "status": "done"}
        ),
        201,
    )
    task = ok(admin_client.get(f"/api/tasks/{task['id']}"))
    assert task["due_date"] == "2026-03-08"
    for key in ["created_at", "updated_at", "completed_at"]:
        utc_value(task[key])
    session = ok(admin_client.post("/api/study/start", json={"title": "UTC 计时"}), 201)
    ok(admin_client.post(f"/api/study/{session['id']}/stop"))
    study = ok(admin_client.get("/api/study"))["items"][0]
    utc_value(study["started_at"])
    utc_value(study["ended_at"])


def test_non_utc_inputs_preserve_instant_after_database_roundtrip(admin_client, db):
    question = ok(
        admin_client.post("/api/content", json={"kind": "question", "title": "显式偏移量"}), 201
    )
    due_input = "2026-05-03T10:45:00+08:00"
    expected_due = datetime(2026, 5, 3, 2, 45, tzinfo=UTC)
    updated = ok(admin_client.patch(f"/api/reviews/{question['id']}", json={"due": due_input}))
    assert utc_value(updated["review_due"]) == expected_due
    reloaded = ok(admin_client.get(f"/api/content/{question['id']}"))
    assert utc_value(reloaded["review_due"]) == expected_due
    persisted_due = db.execute(
        text("SELECT due FROM review_cards WHERE content_id = :id"), {"id": question["id"]}
    ).scalar_one()
    assert datetime.fromisoformat(persisted_due).replace(tzinfo=UTC) == expected_due

    study = ok(admin_client.post("/api/study/start", json={"title": "跨日修正"}), 201)
    ok(admin_client.post(f"/api/study/{study['id']}/stop"))
    expected_start = datetime(2026, 1, 3, 3, 15, tzinfo=UTC)
    corrected = ok(
        admin_client.patch(
            f"/api/study/{study['id']}",
            json={"started_at": "2026-01-02T22:15:00-05:00", "elapsed_seconds": 75},
        )
    )
    ok(admin_client.patch("/api/settings", json={"timezone": "America/Los_Angeles"}))
    reloaded = ok(admin_client.get("/api/study"))["items"][0]
    for record in [corrected, reloaded]:
        assert utc_value(record["started_at"]) == expected_start
        assert utc_value(record["ended_at"]) == expected_start + timedelta(seconds=75)
        assert utc_value(record["segments"][0]["start"]) == expected_start
        assert record["elapsed_seconds"] == 75
