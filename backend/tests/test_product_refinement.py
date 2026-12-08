"""Product refinement regressions against real SQLite and permission boundaries."""

import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event, select

from app.content import index_content
from app.db import engine
from app.models import Attachment, Content, PersonalState, SiteSetting


def create(client, **fields):
    response = client.post("/api/content", json={"kind": "question", "title": "Refinement sample", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def image_file(client, color):
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), color=color).save(buffer, "PNG")
    response = client.post("/api/files", files={"file": (f"{color}.png", buffer.getvalue(), "image/png")})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("query", ["线程池", "线程", "池", "thread", "RAII", "C++", "unique_ptr", "版本答案"])
def test_trash_search_and_restore_use_persisted_fields(admin_client, query):
    client = admin_client
    item = create(client, title="线程池 thread RAII C++", body="unique_ptr", answer="版本答案")
    path = f"/api/content/{item['id']}"
    assert client.get("/api/content", params={"q": query}).json()["total"] == 1
    assert client.delete(path).is_success
    assert client.get("/api/content", params={"q": query}).json()["total"] == 0
    for collection in ("/api/content", "/api/questions"):
        response = client.get(collection, params={"q": query, "deleted": True})
        assert response.is_success, response.text
        assert [x["id"] for x in response.json()["items"]] == [item["id"]]
    assert client.post(path + "/restore-trash").is_success
    assert client.get("/api/content", params={"q": query}).json()["total"] == 1
    assert client.get("/api/content", params={"q": query, "deleted": True}).json()["total"] == 0


def test_settings_reject_invalid_members_before_persisting(admin_client):
    client = admin_client
    before = client.get("/api/settings").json()
    for key in ("home_modules", "nav_order", "dashboard_modules"):
        for member in ({}, [], None, 7, "unknown-module"):
            response = client.patch("/api/settings", json={key: [member]})
            assert response.status_code == 422, (key, member, response.text)
            assert client.get("/api/settings").json() == before
    assert client.patch("/api/settings", json={"skills": [{}]}).status_code == 422
    assert client.patch("/api/settings", json={"modules": {"articles": "yes"}}).status_code == 422
    assert client.patch("/api/settings", json={"home_modules": None}).status_code == 422
    assert client.patch("/api/settings", json={"home_modules": ["intro", "projects", "articles"]}).is_success
    assert TestClient(client.app).get("/api/public/settings").json()["home_modules"] == [
        "intro",
        "projects",
        "articles",
    ]


def test_historical_malformed_settings_project_safely_without_rewriting(admin_client, db):
    saved = db.get(SiteSetting, "site")
    saved.value = {
        **saved.value,
        "home_modules": [{}, "intro", None],
        "nav_order": [[], "home"],
        "modules": {"questions": {}, "articles": False},
    }
    db.commit()
    old = dict(saved.value)
    response = TestClient(admin_client.app).get("/api/public/settings")
    assert response.is_success, response.text
    assert response.json()["home_modules"] == ["intro"]
    assert response.json()["nav_order"] == ["home"]
    assert response.json()["modules"]["questions"] is False
    db.expire_all()
    assert db.get(SiteSetting, "site").value == old


def test_batch_invalid_input_and_late_domain_rejection_are_atomic(admin_client):
    client = admin_client
    first = create(client)
    second = create(client, kind="interview", title="面试回顾")
    for changes in (
        {"status": "bad"},
        {"visibility": "world"},
        {"category_id": "not-id"},
        {"tags": None},
        {"pinned": "yes"},
        {"title": "unsupported"},
    ):
        response = client.post(
            "/api/content/batch",
            json={"ids": [first["id"], second["id"]], "action": "update", "changes": changes},
        )
        assert response.status_code == 422, response.text
    # First item can be public, the second must remain a private interview. A
    # rejection after processing the first must still roll the entire batch back.
    response = client.post(
        "/api/content/batch",
        json={"ids": [first["id"], second["id"]], "action": "update", "changes": {"visibility": "public"}},
    )
    assert response.status_code == 422
    for item in (first, second):
        current = client.get(f"/api/content/{item['id']}").json()
        assert current["visibility"] == "private" and current["version"] == item["version"]
    assert client.post(
        "/api/content/batch",
        json={
            "ids": [first["id"], second["id"]],
            "action": "update",
            "changes": {"tags": ["复习"], "category_id": None},
        },
    ).is_success


def test_conversion_blank_title_is_422_and_does_not_create_or_link(admin_client):
    client = admin_client
    interview = create(client, kind="interview")
    for title in ("", "   ", "\n\t"):
        response = client.post(f"/api/interviews/{interview['id']}/convert-question", json={"title": title})
        assert response.status_code == 422, response.text
        assert client.get("/api/content?kind=question").json()["total"] == 0
        assert client.get(f"/api/content/{interview['id']}").json()["extra"] == {}
    response = client.post(
        f"/api/interviews/{interview['id']}/convert-question", json={"title": "  线程池如何停止？  "}
    )
    assert response.status_code == 201
    assert response.json()["title"] == "线程池如何停止？"
    assert (
        response.json()["id"]
        in client.get(f"/api/content/{interview['id']}").json()["extra"]["related_question_ids"]
    )


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("republish", [False, True])
def test_restore_requires_explicit_republication(admin_client, batch, republish):
    client = admin_client
    article = create(client, kind="article", visibility="public", status="published")
    public_path = f"/api/public/content/{article['id']}"
    visitor = TestClient(client.app)
    assert visitor.get(public_path).is_success
    assert client.delete(f"/api/content/{article['id']}").is_success
    assert visitor.get(public_path).status_code == 404
    path = "/api/content/batch" if batch else f"/api/content/{article['id']}/restore-trash"
    data = (
        {"ids": [article["id"]], "action": "restore", "republish": republish}
        if batch
        else {"republish": republish}
    )
    assert client.post(path, json=data).is_success
    current = client.get(f"/api/content/{article['id']}").json()
    assert (current["visibility"], current["status"]) == (
        ("public", "published") if republish else ("private", "draft")
    )
    assert visitor.get(public_path).status_code == (200 if republish else 404)


def test_restore_cannot_publish_a_private_item(admin_client):
    client = admin_client
    note = create(client, kind="note")
    client.delete(f"/api/content/{note['id']}")
    assert (
        client.post(f"/api/content/{note['id']}/restore-trash", json={"republish": True}).status_code == 422
    )
    assert client.get(f"/api/content/{note['id']}").json()["deleted_at"] is not None


def test_legacy_note_urls_remain_and_new_note_publication_uses_snapshot(admin_client, db):
    client = admin_client
    assert client.post("/api/notes", json={"title": "new", "visibility": "public"}).status_code == 422
    note = create(client, kind="note", body="Original private source")
    assert client.patch(f"/api/content/{note['id']}", json={"visibility": "public"}).status_code == 422
    # This row simulates a persisted pre-refinement public note, not a new API publication.
    legacy = db.get(Content, note["id"])
    legacy.visibility, legacy.status = "public", "published"
    index_content(db, legacy)
    db.commit()
    visitor = TestClient(client.app)
    path = f"/api/content/{note['id']}"
    current = client.get(path).json()
    assert current["legacy_public_note"] is True
    assert client.patch(path, json={"body": "Legacy edited", "version": current["version"]}).is_success
    assert visitor.get(f"/api/public/content/{note['id']}").json()["body"] == "Legacy edited"
    current = client.get(path).json()
    article_id = client.post(
        f"/api/v3/notebooks/notes/{note['id']}/article", json={"version": current["version"]}
    ).json()["id"]
    client.patch(path, json={"body": "Private next draft", "visibility": "private"})
    assert client.get(f"/api/content/{article_id}").json()["body"] == "Legacy edited"
    assert client.get(f"/api/content/{article_id}").json()["visibility"] == "private"


def test_publication_dependencies_authorize_only_selected_public_references(admin_client, db):
    client = admin_client
    body, cover, private = [image_file(client, color) for color in ("red", "blue", "green")]
    project = create(
        client,
        kind="project",
        body=f"![公开插图]({body['url']})",
        personal_notes=private["url"],
        extra={"cover": cover["url"]},
    )
    path = f"/api/content/{project['id']}"
    check = client.get(path + "/publication-check").json()
    assert {x["id"] for x in check["attachments"]} == {body["id"], cover["id"]}
    assert check["published"] is False and len(check["blockers"]) == 2
    assert (
        client.post(
            path + "/publication-files",
            json={"attachment_ids": [body["id"]], "version": project["version"] + 1},
        ).status_code
        == 409
    )
    assert (
        client.post(
            path + "/publication-files",
            json={"attachment_ids": [body["id"], private["id"]], "version": project["version"]},
        ).status_code
        == 422
    )
    db.expire_all()
    assert db.get(Attachment, body["id"]).is_public is False
    response = client.post(
        path + "/publication-files", json={"attachment_ids": [body["id"]], "version": project["version"]}
    )
    assert response.is_success, response.text
    assert len(response.json()["blockers"]) == 1
    visitor = TestClient(client.app)
    assert visitor.get(body["url"]).status_code == 404
    assert client.patch(path, json={"visibility": "public", "status": "published"}).is_success
    assert visitor.get(body["url"]).status_code == 200
    assert visitor.get(cover["url"]).status_code == 404
    assert visitor.get(private["url"]).status_code == 404
    # This grant applies to this content; removing the reference and referencing
    # the same bytes elsewhere must not silently authorize the new content.
    another = create(client, kind="article", body=body["url"], visibility="public", status="published")
    client.patch(path, json={"body": "Removed picture"})
    assert visitor.get(body["url"]).status_code == 404
    assert (
        client.get(f"/api/content/{another['id']}/publication-check").json()["attachments"][0]["is_public"]
        is False
    )


def test_publication_cannot_batch_authorize_original_import_file(admin_client, db):
    client = admin_client
    normal = image_file(client, "yellow")
    imported = client.post(
        "/api/import", files={"file": ("source.txt", b"Private original interview", "text/plain")}
    ).json()
    source_id = imported["attachment_id"]
    project = create(
        client, kind="project", body=f"![photo]({normal['url']})\n[原件](/api/files/{source_id}/download)"
    )
    path = f"/api/content/{project['id']}"
    check = client.get(path + "/publication-check").json()
    source = next(x for x in check["attachments"] if x["id"] == source_id)
    assert source["is_import_source"] and not source["can_publish"]
    response = client.post(
        path + "/publication-files",
        json={"attachment_ids": [normal["id"], source_id], "version": project["version"]},
    )
    assert response.status_code == 422
    db.expire_all()
    assert db.get(Attachment, normal["id"]).is_public is False
    assert db.get(Attachment, source_id).is_public is False


def test_publication_api_authentication_and_csrf(admin_client):
    client = admin_client
    article = create(client, kind="article")
    path = f"/api/content/{article['id']}"
    anon = TestClient(client.app)
    assert anon.get(path + "/publication-check").status_code == 401
    assert (
        anon.post(path + "/publication-files", json={"attachment_ids": [1], "version": 1}).status_code == 401
    )
    assert (
        client.post(
            path + "/publication-files",
            headers={"X-CSRF-Token": ""},
            json={"attachment_ids": [1], "version": 1},
        ).status_code
        == 403
    )


def test_image_picker_filters_before_counting_and_pagination(admin_client):
    client = admin_client
    images = [image_file(client, color) for color in ("purple", "orange")]
    for i in range(3):
        assert (
            client.post(
                "/api/files", files={"file": (f"newer-{i}.txt", f"Document {i}".encode(), "text/plain")}
            ).status_code
            == 201
        )
    first = client.get("/api/files", params={"kind": "image", "page_size": 1}).json()
    second = client.get("/api/files", params={"kind": "image", "page_size": 1, "page": 2}).json()
    assert first["total"] == second["total"] == 2
    assert {first["items"][0]["id"], second["items"][0]["id"]} == {image["id"] for image in images}
    assert client.get("/api/files?kind=image&q=purple").json()["total"] == 1
    assert client.get("/api/files?kind=unsafe").status_code == 422


@pytest.mark.parametrize("count", [30, 200])
def test_list_queries_are_bounded_and_summary_omits_editor_fields(admin_client, db, count):
    category = admin_client.get("/api/categories").json()["items"][0]["id"]
    rows = [
        Content(
            kind="question",
            title=f"Synthetic {i:03}",
            body="b" * 400,
            answer="a" * 840,
            personal_notes="private source",
            category_id=category,
        )
        for i in range(205)
    ]
    db.add_all(rows)
    db.flush()
    db.add_all(PersonalState(content_id=row.id, favorite=True) for row in rows)
    db.commit()
    statements = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = admin_client.get("/api/questions", params={"page_size": count, "view": "summary"})
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.is_success, response.text
    assert len(statements) <= 8, statements
    assert len(response.json()["items"]) == count
    item = response.json()["items"][0]
    assert item["is_summary"] and item["favorite"]
    assert len(item["body"]) <= 320
    assert "answer" not in item and "personal_notes" not in item
    full = admin_client.get(f"/api/content/{item['id']}").json()
    assert full["answer"] == "a" * 840 and full["personal_notes"] == "private source"
    assert len(response.content) < count * 1500
    assert db.scalar(select(Content.id).where(Content.id == item["id"])) == item["id"]


def test_invalid_png_checksum_returns_422_without_persisting(admin_client):
    # Regression from a genuine browser upload: Pillow raises SyntaxError for
    # an IDAT CRC mismatch, rather than the OSError used for most corrupt files.
    raw = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jL1sAAAAASUVORK5CYII="
    )
    from app.config import UPLOAD_DIR

    files_before = set(UPLOAD_DIR.iterdir())
    count_before = admin_client.get("/api/files").json()["total"]
    response = admin_client.post("/api/files", files={"file": ("broken-crc.png", raw, "image/png")})
    assert response.status_code == 422, response.text
    assert "图片无法读取" in response.json()["detail"]
    assert admin_client.get("/api/files").json()["total"] == count_before
    assert set(UPLOAD_DIR.iterdir()) == files_before
