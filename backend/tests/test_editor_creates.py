from uuid import uuid4

from sqlalchemy import func, select

from app.models import Content, ContentRevision, LearningEvent


def test_create_receipt_replays_first_write_and_refuses_a_changed_draft(admin_client, db):
    headers = {"X-Margin-Draft-Id": str(uuid4())}
    payload = {"kind": "note", "title": "Example", "body": "First commit"}
    r = admin_client.post("/api/content", json=payload, headers=headers)
    assert r.status_code == 201
    cid = r.json()["id"]
    assert admin_client.post("/api/content", json=payload, headers=headers).json()["id"] == cid
    conflict = admin_client.post(
        "/api/content", json={**payload, "body": "different intent"}, headers=headers
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["content_id"] == cid
    assert db.scalar(select(func.count()).select_from(Content)) == 1
    assert db.scalar(select(func.count()).select_from(ContentRevision)) == 1
    assert db.scalar(select(func.count()).select_from(LearningEvent)) == 1
    assert admin_client.patch(
        f"/api/content/{cid}", json={"version": r.json()["version"], "body": "external update"}
    ).is_success
    assert admin_client.post("/api/content", json=payload, headers=headers).status_code == 409
    assert admin_client.get(f"/api/content/{cid}").json()["body"] == "external update"


def test_tab_recovery_scope_is_bound_to_the_authenticated_session(admin_client):
    first = admin_client.get("/api/auth/me").json()
    assert len(first["draft_scope"]) == 32
    assert first["draft_scope"] != first["csrf_token"]
    assert admin_client.get("/api/auth/me").json()["draft_scope"] == first["draft_scope"]
    assert admin_client.post("/api/auth/logout").is_success
    assert admin_client.get("/api/auth/me").status_code == 401
