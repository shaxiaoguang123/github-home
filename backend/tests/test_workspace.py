"""Meaningful integration checks against real transactions, files and FSRS."""

import io
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from app.backup import SCHEMA_VERSION
from app.config import BACKUP_DIR, ROOT, UPLOAD_DIR
from app.db import SessionLocal, engine
from app.models import (
    AdminUser,
    Attachment,
    AuthSession,
    Content,
    ReviewLog,
    StudySession,
)


def create(client, kind="question", title="C++ 内存管理", **kwargs):
    response = client.post("/api/content", json={"kind": kind, "title": title, **kwargs})
    assert response.status_code == 201, response.text
    return response.json()


def test_setup_login_refresh_logout_and_revocation(client, db):
    assert client.get("/api/auth/status").json() == {"initialized": False, "authenticated": False}
    assert client.get("/api/content").status_code == 401
    password = "Only-test-" + secrets.token_urlsafe(20)
    response = client.post("/api/auth/setup", json={"username": "owner", "password": password})
    assert response.status_code == 201
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=lax" in response.headers["set-cookie"].lower()
    token = response.json()["csrf_token"]
    client.headers["X-CSRF-Token"] = token
    old_cookie = client.cookies.get("folio_session")
    assert client.get("/api/auth/me").json()["username"] == "owner"
    assert client.post("/api/auth/setup", json={"username": "new", "password": password}).status_code == 409
    user = db.get(AdminUser, 1)
    assert password not in user.password_hash and user.password_hash.startswith("$argon2id$")
    assert client.post("/api/auth/logout").status_code == 200
    anonymous = TestClient(client.app)
    anonymous.cookies.set("folio_session", old_cookie)
    assert anonymous.get("/api/content").status_code == 401
    assert client.post("/api/auth/login", json={"username": "owner", "password": "wrong"}).status_code == 401
    login = client.post("/api/auth/login", json={"username": "owner", "password": password})
    assert login.status_code == 200
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    new_password = "Changed-test-" + secrets.token_urlsafe(20)
    response = client.patch(
        "/api/auth/account",
        json={"username": "renamed", "current_password": password, "new_password": new_password},
    )
    assert response.status_code == 200
    assert client.post("/api/auth/login", json={"username": "owner", "password": password}).status_code == 401
    assert (
        client.post("/api/auth/login", json={"username": "renamed", "password": new_password}).status_code
        == 200
    )


def test_csrf_and_origin_protection(admin_client):
    assert (
        admin_client.post(
            "/api/content", headers={"X-CSRF-Token": ""}, json={"kind": "note", "title": "x"}
        ).status_code
        == 403
    )
    assert (
        admin_client.post(
            "/api/content",
            headers={"Origin": "https://attacker.invalid"},
            json={"kind": "note", "title": "x"},
        ).status_code
        == 403
    )
    assert admin_client.get("/api/content").headers["cache-control"] == "no-store"


def test_login_rate_limit_and_expiration(client, admin_client, db):
    admin_client.post("/api/auth/logout")
    for _ in range(10):
        assert (
            client.post("/api/auth/login", json={"username": "owner", "password": "wrong"}).status_code == 401
        )
    assert client.post("/api/auth/login", json={"username": "owner", "password": "wrong"}).status_code == 429


def test_expired_session_denied(admin_client, db):
    session = db.scalar(select(AuthSession))
    session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert admin_client.get("/api/auth/me").status_code == 401


def test_default_categories_include_eight_full_trees(admin_client):
    rows = admin_client.get("/api/categories").json()["items"]
    roots = [c for c in rows if c["parent_id"] is None]
    assert len(roots) == 8
    assert {c["name"] for c in rows} >= {"RAII", "epoll", "QoS", "MCP", "FreeRTOS", "TLS", "动态规划"}


def test_category_move_cycle_merge_and_delete_protection(admin_client):
    c = admin_client.post("/api/categories", json={"name": "Source"}).json()
    child = admin_client.post("/api/categories", json={"name": "Child", "parent_id": c["id"]}).json()
    target = admin_client.post("/api/categories", json={"name": "Target"}).json()
    q = create(admin_client, category_id=c["id"])
    assert (
        admin_client.patch(f"/api/categories/{c['id']}", json={"parent_id": child["id"]}).status_code == 409
    )
    assert admin_client.delete(f"/api/categories/{c['id']}").status_code == 409
    response = admin_client.post(f"/api/categories/{c['id']}/merge", json={"target_id": target["id"]})
    assert response.status_code == 200, response.text
    assert admin_client.get(f"/api/content/{q['id']}").json()["category_id"] == target["id"]
    assert (
        next(x for x in admin_client.get("/api/categories").json()["items"] if x["id"] == child["id"])[
            "parent_id"
        ]
        == target["id"]
    )


def test_tag_alias_merge_rewrites_search_index(admin_client):
    first = admin_client.post("/api/tags", json={"name": "旧标签"}).json()
    second = admin_client.post("/api/tags", json={"name": "新标签"}).json()
    c = create(admin_client, tags=["旧标签"])
    assert (
        admin_client.post(f"/api/tags/{first['id']}/merge", json={"target_id": second["id"]}).status_code
        == 200
    )
    assert admin_client.get(f"/api/content/{c['id']}").json()["tags"] == ["新标签"]
    assert admin_client.get("/api/search", params={"q": "新标签"}).json()["items"]


def test_markdown_versions_conflicts_exports_trash_restore(admin_client):
    md = "# 标题\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```cpp\nint x = 1;\n```\n\n$$E=mc^2$$\n\n```mermaid\nflowchart TD\n A --> B\n```"
    c = create(admin_client, kind="note", body=md)
    assert admin_client.get(f"/api/content/{c['id']}").json()["body"] == md
    changed = admin_client.patch(
        f"/api/content/{c['id']}", json={"body": "modified", "version": c["version"]}
    )
    assert changed.status_code == 200, changed.text
    assert (
        admin_client.patch(
            f"/api/content/{c['id']}", json={"body": "lost", "version": c["version"]}
        ).status_code
        == 409
    )
    versions = admin_client.get(f"/api/content/{c['id']}/revisions").json()["items"]
    assert len(versions) == 2
    restored = admin_client.post(f"/api/content/{c['id']}/restore/{versions[-1]['id']}")
    assert restored.status_code == 200 and restored.json()["body"] == md
    assert md in admin_client.get(f"/api/content/{c['id']}/export").text
    assert admin_client.delete(f"/api/content/{c['id']}").status_code == 200
    assert admin_client.get("/api/content").json()["total"] == 0
    assert admin_client.get("/api/content", params={"deleted": "true"}).json()["total"] == 1
    assert admin_client.post(f"/api/content/{c['id']}/restore-trash").status_code == 200
    assert admin_client.delete(f"/api/content/{c['id']}/purge", params={"confirm": "true"}).status_code == 409


@pytest.mark.parametrize(
    "keyword", ["内存", "存", "C++", "RAII", "智能指针", "混合中文", "unique_ptr", "关键词标签"]
)
def test_chinese_short_mixed_english_and_special_search(admin_client, keyword):
    c = create(
        admin_client, title="C++ 内存与 RAII", body="混合中文的智能指针 unique_ptr", tags=["关键词标签"]
    )
    result = admin_client.get("/api/search", params={"q": keyword})
    assert result.status_code == 200, result.text
    assert c["id"] in {x["id"] for x in result.json()["items"] if x["kind"] == "question"}
    found = next(x for x in result.json()["items"] if x["kind"] == "question")
    assert found["match_ranges"]


def test_sql_injection_is_literal(admin_client):
    create(admin_client)
    for term in ["' OR 1=1 --", '" OR *', "%; DROP TABLE contents; --"]:
        response = admin_client.get("/api/search", params={"q": term})
        assert response.status_code == 200 and response.json()["items"] == []
    assert admin_client.get("/api/content").json()["total"] == 1


def test_private_fields_and_modules_are_not_exposed(admin_client):
    admin_client.patch("/api/settings", json={"modules": {"questions": True}})
    public = create(
        admin_client,
        title="公开 question",
        body="可公开标准知识",
        personal_notes="PRIVATE_SENTINEL",
        extra={"my_answers": "PRIVATE_SENTINEL"},
        visibility="public",
        status="published",
    )
    private = create(
        admin_client, title="SECRET_PRIVATE", body="SECRET_PRIVATE", visibility="private", status="published"
    )
    admin_client.patch(
        f"/api/content/{public['id']}/personal",
        json={"favorite": True, "mastery": 3, "notes": "SECRET_STATE"},
    )
    visitor = TestClient(admin_client.app)
    result = visitor.get(f"/api/public/content/{public['id']}")
    assert result.status_code == 200
    assert not {"personal_notes", "mastery", "favorite", "private_note", "review_due"} & set(result.json())
    assert "PRIVATE_SENTINEL" not in result.text and "SECRET_STATE" not in result.text
    assert visitor.get(f"/api/public/content/{private['id']}").status_code == 404
    assert visitor.get("/api/public/search", params={"q": "PRIVATE_SENTINEL"}).json()["items"] == []
    assert visitor.get("/api/public/search", params={"q": "SECRET_PRIVATE"}).json()["items"] == []
    assert visitor.get("/api/content").status_code == 401
    admin_client.patch("/api/settings", json={"modules": {"questions": False}})
    assert visitor.get(f"/api/public/content/{public['id']}").status_code == 404
    assert visitor.get("/api/public/search", params={"q": "question"}).json()["items"] == []


def test_batch_update_is_atomic(admin_client):
    first = create(admin_client, title="One")
    second = create(admin_client, title="Two")
    result = admin_client.post(
        "/api/content/batch",
        json={"ids": [first["id"], second["id"]], "action": "update", "changes": {"category_id": 999999}},
    )
    assert result.status_code == 422
    assert admin_client.get(f"/api/content/{first['id']}").json()["category_id"] is None
    assert (
        admin_client.post(
            "/api/content/batch",
            json={
                "ids": [first["id"], second["id"]],
                "action": "update",
                "changes": {"tags": ["batch"], "status": "published"},
            },
        ).status_code
        == 200
    )
    assert all(c["tags"] == ["batch"] for c in admin_client.get("/api/content").json()["items"])


def test_practice_resume_fsrs_feedback_wrongbook_and_idempotency(admin_client, db):
    create(admin_client, title="A")
    create(admin_client, title="B")
    practice = admin_client.post("/api/practice", json={"mode": "random", "limit": 2}).json()
    assert len(practice["question_ids"]) == len(set(practice["question_ids"])) == 2
    selected = admin_client.post(
        "/api/practice", json={"question_ids": [practice["question_ids"][0]], "limit": 20}
    ).json()
    assert selected["question_ids"] == [practice["question_ids"][0]]
    id = practice["id"]
    qid = practice["question_ids"][0]
    assert (
        admin_client.patch(f"/api/practice/{id}", json={"position": 1, "status": "paused"}).status_code == 200
    )
    assert admin_client.get(f"/api/practice/{id}").json()["position"] == 1
    answer = admin_client.post(
        f"/api/practice/{id}/answer",
        json={"content_id": qid, "answer": "我的回答", "rating": 1, "duration_seconds": 30},
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["review"]["wrong"] is True
    due = datetime.fromisoformat(answer.json()["review"]["due"])
    assert due > datetime.now(UTC)
    repeat = admin_client.post(
        f"/api/practice/{id}/answer", json={"content_id": qid, "answer": "我的回答", "rating": 1}
    )
    assert repeat.json()["duplicate"] is True
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ReviewLog)) == 1
    wrong = admin_client.get("/api/content", params={"wrong": "true"}).json()["items"]
    assert qid in {c["id"] for c in wrong}
    reviewed = admin_client.post(f"/api/reviews/{qid}", json={"rating": 4, "request_id": "review-idempotent"})
    assert reviewed.status_code == 200 and reviewed.json()["mastery"] == 3
    again = admin_client.post(f"/api/reviews/{qid}", json={"rating": 4, "request_id": "review-idempotent"})
    assert again.json()["duplicate"] is True
    assert admin_client.get("/api/analytics").json()["summary"]["review_count"] == 2
    assert admin_client.patch(f"/api/reviews/{qid}", json={"reset": True}).status_code == 409
    assert admin_client.patch(f"/api/reviews/{qid}", json={"suspended": True}).status_code == 200
    assert admin_client.get("/api/analytics").json()["summary"]["new_questions"] == 1
    assert any(
        item["id"] == qid and item["review_suspended"]
        for item in admin_client.get("/api/reviews", params={"scope": "all"}).json()["items"]
    )
    assert (
        admin_client.patch(
            f"/api/reviews/{qid}", json={"reset": True, "confirm": True, "suspended": False}
        ).status_code
        == 200
    )


def test_fsrs_retention_parameters_and_history(admin_client):
    c = create(admin_client)
    assert admin_client.patch("/api/settings", json={"review_retention": 0.95}).status_code == 200
    assert admin_client.post(f"/api/reviews/{c['id']}", json={"rating": 3}).status_code == 200
    history = admin_client.get(f"/api/reviews/{c['id']}/history").json()["items"]
    assert history[0]["parameters"]["desired_retention"] == 0.95
    assert len(history[0]["parameters"]["parameters"]) == 21
    assert history[0]["algorithm_log"]["rating"] == 3


def test_plans_task_progress_recurring_tasks_and_cycles(admin_client):
    goal = admin_client.post("/api/plans", json={"title": "Long", "kind": "long"}).json()
    short = admin_client.post(
        "/api/plans", json={"title": "Week", "kind": "short", "parent_id": goal["id"]}
    ).json()
    t = admin_client.post(
        "/api/tasks",
        json={"title": "Task", "plan_id": short["id"], "recurrence": "daily", "due_date": "2026-01-01"},
    ).json()
    assert admin_client.patch(f"/api/plans/{goal['id']}", json={"parent_id": short["id"]}).status_code == 409
    assert admin_client.patch(f"/api/tasks/{t['id']}", json={"parent_id": t["id"]}).status_code == 409
    assert admin_client.patch(f"/api/tasks/{t['id']}", json={"status": "done"}).status_code == 200
    assert admin_client.patch(f"/api/tasks/{t['id']}", json={"status": "done"}).status_code == 200
    tasks = admin_client.get("/api/tasks").json()["items"]
    assert len(tasks) == 2
    assert next(x for x in tasks if x["id"] != t["id"])["due_date"] == "2026-01-02"
    assert admin_client.get(f"/api/plans/{goal['id']}").json()["progress"] == 50
    admin_client.patch(f"/api/tasks/{t['id']}", json={"status": "todo"})
    admin_client.patch(f"/api/tasks/{t['id']}", json={"status": "done"})
    assert admin_client.get("/api/tasks").json()["total"] == 2


def test_timer_pause_resume_refresh_stop_correction_and_midnight(admin_client, db):
    s = admin_client.post("/api/study/start", json={"title": "Focus"}).json()
    id = s["id"]
    assert admin_client.post("/api/study/start", json={}).status_code == 409
    record = db.get(StudySession, id)
    record.last_resumed_at = datetime.now(UTC) - timedelta(seconds=90)
    db.commit()
    paused = admin_client.post(f"/api/study/{id}/pause").json()
    assert 89 <= paused["elapsed_seconds"] <= 93
    assert admin_client.get("/api/study/active").json()["status"] == "paused"
    assert admin_client.post(f"/api/study/{id}/resume").json()["status"] == "running"
    assert admin_client.post(f"/api/study/{id}/stop").json()["status"] == "ended"
    assert admin_client.post(f"/api/study/{id}/stop").status_code == 200
    assert admin_client.get("/api/study/active").json() is None
    # Asia/Shanghai midnight: 15:59:30 UTC to 16:00:30 UTC = 30 seconds each day.
    today = datetime.now(UTC).date()
    start = datetime.combine(today - timedelta(days=2), datetime.min.time(), tzinfo=UTC) + timedelta(
        hours=15, minutes=59, seconds=30
    )
    assert (
        admin_client.patch(
            f"/api/study/{id}",
            json={"started_at": start.isoformat(), "elapsed_seconds": 60, "note": "真实修正"},
        ).status_code
        == 200
    )
    data = admin_client.get("/api/analytics", params={"days": 7}).json()
    nonzero = [d["seconds"] for d in data["heatmap"] if d["seconds"]]
    assert nonzero == [30, 30], nonzero
    assert data["summary"]["total_seconds"] == 60
    assert "真实修正" in admin_client.get("/api/study/export").text


def test_reflection_and_algorithm_multiple_solutions_persist(admin_client):
    body = "# 每日复盘\n今天理解了边界。"
    assert admin_client.put("/api/study/reflections/2026-01-01", json={"body": body}).status_code == 200
    assert admin_client.get("/api/study/reflections").json()["items"][0]["body"] == body
    c = create(
        admin_client,
        kind="algorithm",
        title="Two solutions",
        extra={
            "solutions": [
                {"title": "暴力", "code": "for (...) {}", "time_complexity": "O(n²)"},
                {"title": "哈希", "code": "unordered_map<int,int> m;", "time_complexity": "O(n)"},
            ],
            "insights": "空间换时间",
        },
    )
    assert len(admin_client.get(f"/api/content/{c['id']}").json()["extra"]["solutions"]) == 2


def test_interview_links_and_independent_public_summary(admin_client):
    c = create(
        admin_client,
        kind="interview",
        title="模拟面试记录",
        extra={"company": "PRIVATE_COMPANY", "questions": "RAII", "weaknesses": "并发"},
    )
    assert c["is_published_summary"] is False
    assert (
        admin_client.patch(
            f"/api/content/{c['id']}", json={"visibility": "public", "status": "published"}
        ).status_code
        == 422
    )
    q = admin_client.post(
        f"/api/interviews/{c['id']}/convert-question", json={"title": "RAII question", "answer": "answer"}
    )
    assert q.status_code == 201
    task = admin_client.post(f"/api/interviews/{c['id']}/create-task", json={"title": "复习并发"})
    assert task.status_code == 201
    record = admin_client.get(f"/api/content/{c['id']}").json()
    assert q.json()["id"] in record["extra"]["related_question_ids"]
    assert task.json()["id"] in record["extra"]["related_task_ids"]
    public = admin_client.post(
        f"/api/interviews/{c['id']}/publish-summary", json={"title": "公开复盘", "body": "经整理的经验"}
    )
    assert public.status_code == 201
    assert public.json()["is_published_summary"] is True
    admin_client.patch("/api/settings", json={"modules": {"interviews": True}})
    anonymous = TestClient(admin_client.app)
    published = anonymous.get(f"/api/public/content/{public.json()['id']}")
    assert published.status_code == 200
    assert "PRIVATE_COMPANY" not in published.text
    assert "is_published_summary" not in published.json()
    assert "_published_summary" not in published.text
    assert (
        admin_client.patch(f"/api/content/{c['id']}", json={"is_published_summary": True}).status_code == 422
    )
    assert anonymous.get("/api/public/content", params={"kind": "interview"}).json()["total"] == 1
    admin_client.patch(f"/api/content/{c['id']}", json={"extra": {"_published_summary": True}})
    assert admin_client.patch(f"/api/content/{c['id']}", json={"visibility": "public"}).status_code == 422


def test_files_sniff_duplicate_refs_permissions_and_delete(admin_client):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "green").save(buffer, format="PNG")
    raw = buffer.getvalue()
    uploaded = admin_client.post("/api/files", files={"file": ("image.png", raw, "image/png")})
    assert uploaded.status_code == 201, uploaded.text
    file = uploaded.json()
    assert admin_client.post("/api/files", files={"file": ("copy.png", raw, "image/png")}).json()["duplicate"]
    assert (
        admin_client.post("/api/files", files={"file": ("bad.png", b"not a png", "image/png")}).status_code
        == 422
    )
    assert (
        admin_client.post("/api/files", files={"file": ("bad.svg", b"<svg/>", "image/svg+xml")}).status_code
        == 415
    )
    create(
        admin_client,
        kind="article",
        title="Public image",
        body=f"![image]({file['url']})",
        visibility="public",
        status="published",
    )
    assert admin_client.get(f"/api/files/{file['id']}").json()["references"]
    visitor = TestClient(admin_client.app)
    assert visitor.get(file["url"]).status_code == 404
    admin_client.patch(f"/api/files/{file['id']}", json={"is_public": True})
    assert visitor.get(file["url"]).status_code == 200
    admin_client.patch("/api/settings", json={"modules": {"articles": False}})
    assert visitor.get(file["url"]).status_code == 404
    assert admin_client.delete(f"/api/files/{file['id']}", params={"confirm": "true"}).status_code == 409
    assert admin_client.patch(f"/api/files/{file['id']}", json={"name": "../evil.png"}).status_code == 422


def test_settings_are_persistent_and_validate_safe_values(admin_client):
    response = admin_client.patch(
        "/api/settings",
        json={
            "site_name": "My Margin",
            "theme": "dark",
            "motion": "low",
            "accent_color": "#123456",
            "education": "## 教育经历",
            "modules": {"notes": False},
            "nav_order": ["notes", "articles", "home"],
            "navigation": [
                {"key": "home", "label": "开始", "url": "/", "enabled": True},
                {"key": "docs", "label": "资料", "url": "https://example.com/docs"},
            ],
            "page_titles": {"articles": "思考"},
            "dashboard_sizes": {"heatmap": "wide", "goals": "normal"},
            "dashboard_range": 30,
        },
    )
    assert response.status_code == 200, response.text
    saved = admin_client.get("/api/settings").json()
    assert saved["site_name"] == "My Margin" and saved["motion"] == "low"
    assert saved["dashboard_range"] == 30 and saved["navigation"][0]["label"] == "开始"
    anonymous = TestClient(admin_client.app)
    assert anonymous.get("/api/public/settings").json()["nav_order"] == ["articles", "home"]
    for payload in [
        {"avatar": "javascript:alert(1)"},
        {"accent_color": "red; background:url(x)"},
        {"timezone": "NOPE"},
        {"timezone": "../etc"},
        {"accent_color": 123},
        {"review_retention": 3},
        {"review_daily_limit": True},
        {"dashboard_range": 0},
        {"dashboard_sizes": {"heatmap": "huge"}},
        {"navigation": [{"key": "unsafe", "url": "javascript:alert(1)"}]},
        {"navigation": [{"key": "unsafe", "url": "//example.com"}]},
        {"navigation": [{"key": "unsafe", "url": "/\\example.com"}]},
        {"navigation": [{"key": "unsafe", "url": "http://["}]},
        {"navigation": [{"key": "unsafe", "module": ["articles"]}]},
        {"navigation": [{"key": "same"}, {"key": "same"}]},
    ]:
        assert admin_client.patch("/api/settings", json=payload).status_code == 422


def test_backup_roundtrip_and_session_invalidation(admin_client, db):
    c = create(admin_client, kind="note", title="Snapshot note", body="Persistent snapshot")
    file = admin_client.post(
        "/api/files", files={"file": ("source.txt", b"backup attachment", "text/plain")}
    ).json()
    admin_client.patch(f"/api/content/{c['id']}", json={"attachment_ids": [file["id"]]})
    admin_client.patch("/api/settings", json={"site_name": "Before backup"})
    backup = admin_client.post("/api/backup")
    assert backup.status_code == 201, backup.text
    archive = admin_client.get(backup.json()["url"]).content
    validation = admin_client.post(
        "/api/backup/validate", files={"file": ("backup.zip", archive, "application/zip")}
    )
    assert validation.status_code == 200, validation.text
    admin_client.patch(f"/api/content/{c['id']}", json={"body": "AFTER"})
    db.close()
    result = admin_client.post(
        "/api/backup/restore",
        data={"confirm": "RESTORE"},
        files={"file": ("backup.zip", archive, "application/zip")},
    )
    assert result.status_code == 200, result.text
    assert admin_client.get("/api/content").status_code == 401
    with SessionLocal() as restored:
        assert restored.get(Content, c["id"]).body == "Persistent snapshot"
        a = restored.get(Attachment, file["id"])
        assert (UPLOAD_DIR / a.storage_key).read_bytes() == b"backup attachment"
        assert restored.scalar(select(func.count()).select_from(AuthSession)) == 0
    assert (BACKUP_DIR / result.json()["previous_backup"]).is_file()


def test_backup_rejects_traversal_tamper_and_incompatible_schema(admin_client):
    created = admin_client.post("/api/backup").json()
    raw = admin_client.get(created["url"]).content

    def rewrite(transform):
        source = zipfile.ZipFile(io.BytesIO(raw))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name in source.namelist():
                data = source.read(name)
                name, data = transform(name, data)
                z.writestr(name, data)
        return out.getvalue()

    malicious = rewrite(
        lambda name, data: ("../outside.txt", data) if name == "database.sqlite3" else (name, data)
    )
    bad = admin_client.post("/api/backup/validate", files={"file": ("bad.zip", malicious, "application/zip")})
    assert bad.status_code == 422
    tampered = rewrite(
        lambda name, data: (name, data + b"changed") if name == "database.sqlite3" else (name, data)
    )
    assert (
        admin_client.post(
            "/api/backup/validate", files={"file": ("bad.zip", tampered, "application/zip")}
        ).status_code
        == 422
    )
    assert (
        admin_client.post(
            "/api/backup/restore",
            data={"confirm": "NO"},
            files={"file": ("backup.zip", raw, "application/zip")},
        ).status_code
        == 409
    )


def test_database_migration_from_empty_and_foreign_keys(tmp_path):
    env = {
        **os.environ,
        "WORKSPACE_DATA_DIR": str(tmp_path),
        "DATABASE_URL": f"sqlite:///{tmp_path / 'workspace.sqlite3'}",
    }
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "backend/alembic.ini"), "upgrade", "head"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    conn = sqlite3.connect(tmp_path / "workspace.sqlite3")
    assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == SCHEMA_VERSION
    assert conn.execute("SELECT name FROM sqlite_master WHERE name='content_fts'").fetchone()
    conn.close()
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"


def test_typed_rest_aliases_cannot_cross_content_kind(admin_client):
    for route in ("questions", "notes", "algorithms", "interviews"):
        created = admin_client.post(f"/api/{route}", json={"title": f"{route} item", "body": "content"})
        assert created.status_code == 201, created.text
        item = created.json()
        id = item["id"]
        assert admin_client.get(f"/api/{route}/{id}").status_code == 200
        assert admin_client.patch(f"/api/{route}/{id}", json={"body": "updated"}).status_code == 200
        wrong_route = "notes" if route != "notes" else "questions"
        assert admin_client.get(f"/api/{wrong_route}/{id}").status_code == 404
        assert admin_client.delete(f"/api/{route}/{id}").status_code == 200


def test_chinese_short_tags_aliases_and_private_metadata_search(admin_client):
    c = create(admin_client, title="Unrelated", tags=["内存"], extra={"company": "甲乙科技"})
    for term in ("内", "内存", "甲乙"):
        results = admin_client.get("/api/search", params={"q": term}).json()["items"]
        assert c["id"] in {r["id"] for r in results if r["kind"] == "question"}
    tag = next(t for t in admin_client.get("/api/tags").json()["items"] if t["name"] == "内存")
    assert (
        admin_client.patch(f"/api/tags/{tag['id']}", json={"name": "内存", "aliases": ["memory"]}).status_code
        == 200
    )
    assert c["id"] in {
        r["id"]
        for r in admin_client.get("/api/search", params={"q": "memory"}).json()["items"]
        if r["kind"] == "question"
    }
    assert admin_client.get("/api/content", params={"tag": "内存"}).json()["total"] == 1


def test_inline_attachment_reference_removal_and_explicit_attachment_retention(admin_client):
    first = admin_client.post(
        "/api/files", files={"file": ("inline.txt", b"inline file", "text/plain")}
    ).json()
    second = admin_client.post(
        "/api/files", files={"file": ("explicit.txt", b"explicit file", "text/plain")}
    ).json()
    c = create(admin_client, kind="note", body=f"[file]({first['url']})", attachment_ids=[second["id"]])
    assert admin_client.get(f"/api/files/{first['id']}").json()["references"]
    assert c["attachment_ids"] == [second["id"]]
    assert admin_client.patch(f"/api/content/{c['id']}", json={"body": "link removed"}).status_code == 200
    assert admin_client.get(f"/api/files/{first['id']}").json()["references"] == []
    assert admin_client.get(f"/api/files/{second['id']}").json()["references"]


def test_host_validation_and_body_limits(client):
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
    assert (
        client.post(
            "/api/auth/login",
            content=b"x",
            headers={"Content-Length": str(9 * 1024 * 1024), "Content-Type": "application/json"},
        ).status_code
        == 413
    )
    chunks = (b"x" * 1024 * 1024 for _ in range(9))
    assert (
        client.post(
            "/api/auth/login", content=chunks, headers={"Content-Type": "application/json"}
        ).status_code
        == 413
    )


def test_cli_admin_creation_reset_and_revoked_sessions(client, db, monkeypatch, capsys):
    from app import cli

    password = "CLI-test-" + secrets.token_urlsafe(20)
    monkeypatch.setattr(sys, "argv", ["margin-cli", "create-admin"])
    monkeypatch.setattr("builtins.input", lambda _: "cli-owner")
    monkeypatch.setattr("getpass.getpass", lambda _: password)
    cli.main()
    assert password not in capsys.readouterr().out
    login = client.post("/api/auth/login", json={"username": "cli-owner", "password": password})
    assert login.status_code == 200
    changed = "CLI-changed-" + secrets.token_urlsafe(20)
    monkeypatch.setattr(sys, "argv", ["margin-cli", "reset-password"])
    monkeypatch.setattr("getpass.getpass", lambda _: changed)
    cli.main()
    assert client.get("/api/auth/me").status_code == 401
    assert (
        client.post("/api/auth/login", json={"username": "cli-owner", "password": changed}).status_code == 200
    )
    assert password not in capsys.readouterr().out


def test_plan_links_milestones_privacy_and_retired_practice_questions(admin_client, db):
    q = create(admin_client, title="Private linked question")
    q2 = create(admin_client, title="Remaining question")
    note = create(admin_client, kind="note", title="Private linked note")
    payload = {
        "title": "Goal",
        "visibility": "public",
        "extra": {
            "related_content_ids": [q["id"], note["id"], q["id"]],
            "milestones": [
                {"id": "m1", "title": "Read notes", "completed": True},
                {"id": "m2", "title": "Practice", "completed": False},
            ],
        },
    }
    plan = admin_client.post("/api/plans", json=payload)
    assert plan.status_code == 201, plan.text
    assert plan.json()["progress"] == 50 and plan.json()["milestone_completed"] == 1
    assert plan.json()["extra"]["related_question_ids"] == [q["id"]]
    assert plan.json()["extra"]["related_note_ids"] == [note["id"]]
    assert plan.json()["extra"]["related_content_ids"] == [q["id"], note["id"]]
    bad = {**payload, "extra": {"related_question_ids": [note["id"]]}}
    assert admin_client.post("/api/plans", json=bad).status_code == 422
    assert (
        admin_client.post(
            "/api/plans", json={**payload, "extra": {"related_content_ids": [999999]}}
        ).status_code
        == 422
    )
    assert (
        admin_client.patch(
            f"/api/plans/{plan.json()['id']}", json={"extra": {"related_note_ids": [999999]}}
        ).status_code
        == 422
    )
    admin_client.patch("/api/settings", json={"modules": {"plans": True}})
    visitor = TestClient(admin_client.app)
    public = visitor.get("/api/public/plans").json()["items"][0]
    assert "extra" not in public and "Private linked" not in json.dumps(public)
    practice = admin_client.post(
        "/api/practice", json={"mode": "sequential", "question_ids": [q["id"], q2["id"]]}
    ).json()
    assert (
        admin_client.post(
            f"/api/practice/{practice['id']}/answer", json={"content_id": q["id"], "rating": 3}
        ).status_code
        == 200
    )
    assert admin_client.delete(f"/api/content/{q['id']}").status_code == 200
    active = admin_client.get(f"/api/practice/{practice['id']}").json()
    assert active["question_ids"] == [q2["id"]] and active["position"] == 0
    assert q["id"] in active["filters"]["removed_question_ids"]
    assert admin_client.get(f"/api/plans/{plan.json()['id']}").json()["extra"]["related_question_ids"] == []
    assert admin_client.get(f"/api/plans/{plan.json()['id']}").json()["extra"]["related_content_ids"] == [
        note["id"]
    ]
    assert admin_client.delete(f"/api/content/{q['id']}/purge", params={"confirm": "true"}).status_code == 200
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(ReviewLog)) == 1
    assert db.scalar(select(ReviewLog)).content_id is None


def test_content_mastery_frequency_filters_and_public_sort_privacy(admin_client):
    easy = create(
        admin_client,
        title="New easy",
        difficulty="easy",
        frequency=2,
        visibility="public",
        status="published",
    )
    hard = create(
        admin_client,
        title="Mastered hard",
        difficulty="hard",
        frequency=5,
        visibility="public",
        status="published",
    )
    medium = create(
        admin_client,
        title="Learning medium",
        difficulty="medium",
        frequency=5,
        visibility="public",
        status="published",
    )
    assert admin_client.patch(f"/api/content/{hard['id']}/personal", json={"mastery": 3}).status_code == 200
    assert admin_client.patch(f"/api/content/{medium['id']}/personal", json={"mastery": 1}).status_code == 200
    new = admin_client.get("/api/content", params={"mastery": 0}).json()
    assert [item["id"] for item in new["items"]] == [easy["id"]]
    filtered = admin_client.get("/api/questions", params={"mastery": 3, "frequency": 5}).json()
    assert filtered["total"] == 1 and filtered["items"][0]["id"] == hard["id"]
    for sort in ("difficulty", "mastery"):
        rows = admin_client.get("/api/content", params={"sort": sort}).json()["items"]
        assert [item["id"] for item in rows] == [easy["id"], medium["id"], hard["id"]]
    assert admin_client.get("/api/content?favorite=false").json()["total"] == 3
    assert admin_client.get("/api/content?mastery=4").status_code == 422
    assert admin_client.get("/api/questions?frequency=0").status_code == 422
    admin_client.patch("/api/settings", json={"modules": {"questions": True}})
    visitor = TestClient(admin_client.app)
    public = visitor.get("/api/public/content").json()
    assert visitor.get("/api/public/content?sort=mastery&mastery=3").json() == public
    assert all("mastery" not in item for item in public["items"])
