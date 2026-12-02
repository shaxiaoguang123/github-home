from app.content import create_content
from app.research_sources import PASSAGE_LIMIT, checksum, content_text, local_search
from app.schemas import ContentIn


def create(client, title, **fields):
    response = client.post("/api/content", json={"kind": "note", "title": title, **fields})
    assert response.is_success, response.text
    return response.json()


def test_manual_references_follow_rename_trash_restore_and_private_access(admin_client):
    client = admin_client
    a, b = (create(client, title) for title in ("来源记录", "引用对象"))
    source, target = a["id"], b["id"]
    links = f"/api/research/links/{source}"
    edge = f"{links}/{target}"
    token = client.headers.pop("X-CSRF-Token")
    assert client.put(edge).status_code == 403
    client.headers["X-CSRF-Token"] = token
    assert client.put(f"{links}/{source}").status_code == 422
    outgoing = client.put(edge).json()
    assert len(outgoing) == 1
    assert outgoing == client.put(edge).json()
    assert outgoing[0]["bound_version"] == b["version"]
    assert not outgoing[0]["changed"]
    assert client.patch(f"/api/content/{target}", json={"title": "改名的引用对象"}).is_success
    item = client.get(links).json()[0]
    assert item["title"] == "改名的引用对象" and item["changed"]
    backlink = client.get(f"/api/research/links/{target}").json()[0]
    assert backlink["direction"] == "in" and backlink["id"] == source and backlink["changed"]
    assert client.delete(f"/api/content/{target}").is_success
    assert client.get(links).json()[0]["deleted"]
    assert client.get(f"/api/research/links/{target}").status_code == 404
    assert client.put(edge).status_code == 404
    assert client.post(f"/api/content/{target}/restore-trash").is_success
    assert not client.get(links).json()[0]["deleted"]
    assert client.delete(f"/api/content/{source}").is_success
    assert client.delete(edge).status_code == 404
    assert client.post(f"/api/content/{source}/restore-trash").is_success
    assert client.get(links).json()[0]["id"] == target
    assert client.delete(edge).json() == []
    assert client.get(f"/api/research/links/{target}").json() == []
    assert client.get("/api/public/search", params={"q": "改名的引用对象"}).json()["items"] == []
    client.cookies.clear()
    for method, path in [
        ("get", links),
        ("get", "/api/research/library?q=引用"),
        ("put", edge),
        ("delete", edge),
    ]:
        assert getattr(client, method)(path).status_code == 401


def test_ranked_passage_finds_late_evidence_and_excludes_deleted_or_archived(admin_client, db, monkeypatch):
    def external_request(*args, **kwargs):
        raise AssertionError("local research invoked an external provider")

    monkeypatch.setattr("app.research_sources.fetch", external_request)
    for i in range(30):
        create_content(db, ContentIn(kind="note", title=f"电表校验 {i}", body="统一登记，见登记说明。"))
    long_body = ("一般说明及例行检查。\n" * 850) + "零序偏差来自两路信号的相位差。"
    target = create_content(db, ContentIn(kind="note", title="电表校验与零序偏差", body=long_body))
    db.commit()
    rows = local_search(db, "电表校验 零序偏差")
    assert rows[0]["content_id"] == target.id
    row = next(r for r in local_search(db, "两路信号") if r["content_id"] == target.id)
    assert row["offset"] > PASSAGE_LIMIT
    assert "两路信号" in row["text"]
    assert content_text(target)[row["offset"] : row["offset"] + PASSAGE_LIMIT] == row["text"]
    assert checksum(row["text"]) == row["digest"]
    assert admin_client.get("/api/search", params={"q": "电表校验 零序偏差"}).json()["items"] == []
    assert admin_client.patch(f"/api/content/{target.id}", json={"status": "archived"}).is_success
    db.expire_all()
    assert not local_search(db, "两路信号")
    assert admin_client.patch(f"/api/content/{target.id}", json={"status": "draft"}).is_success
    assert admin_client.delete(f"/api/content/{target.id}").is_success
    db.expire_all()
    assert not local_search(db, "两路信号")
    assert admin_client.post(f"/api/content/{target.id}/restore-trash").is_success
    db.expire_all()
    assert local_search(db, "两路信号")[0]["content_id"] == target.id


def test_research_only_returns_current_approved_answer_passages(admin_client):
    c = admin_client
    question = create(c, "接线步骤", kind="question")
    base = f"/api/answers/{question['id']}"
    old = c.post(base + "/personal", json={"body_md": "电气校正 QuartzAnchor"}).json()
    entry = base + f"/entries/{old['answer_entry_id']}"

    def search(query):
        return c.get("/api/research/library", params={"q": query}).json()["items"]

    assert search("QuartzAnchor")[0]["kind"] == "answer"
    assert c.post(
        entry + "/revisions", json={"expected_revision": 1, "body_md": "电气校正 HallMarker"}
    ).is_success
    assert search("QuartzAnchor") == []
    assert search("HallMarker")[0]["version_label"] == "2"
    assert c.patch(entry, json={"expected_revision": 2, "status": "draft"}).is_success
    assert search("HallMarker") == []


def test_short_query_finds_exact_title_after_many_older_candidates(db):
    for i in range(90):
        create_content(db, ContentIn(kind="note", title=f"OS 工程记录 {i}", body="OS 兼容记录。"))
    exact = create_content(db, ContentIn(kind="note", title="OS", body="目录与课程资料。"))
    db.commit()
    assert local_search(db, "os")[0]["content_id"] == exact.id
    assert local_search(db, '"') == []


def test_two_simultaneous_puts_keep_one_edge(admin_client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy import event

    from app.db import SessionLocal
    from app.research import link
    from app.research_models import ContentReference

    source, target = (create(admin_client, title)["id"] for title in ("排程来源", "排程目标"))
    both_ready = Barrier(2)

    def write():
        with SessionLocal() as db:

            @event.listens_for(db, "before_flush")
            def flush_together(session, *_):
                if any(isinstance(item, ContentReference) for item in session.new):
                    both_ready.wait(timeout=5)

            return link(source, target, db)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(write) for _ in range(2)]
        first, second = (request.result(timeout=10) for request in requests)
    assert first == second
    assert len(first) == 1 and first[0]["id"] == target
