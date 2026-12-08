import pytest
from fastapi.testclient import TestClient

from app.ocr_worker import process_job


def upload(c, name, body):
    r = c.post("/api/files", files={"file": (name, body, "text/plain")})
    assert r.status_code == 201, r.text
    return r.json()


def create(c, **fields):
    r = c.post("/api/content", json={"kind": "note", "title": "Release note", **fields})
    assert r.status_code == 201, r.text
    return r.json()


def test_import_update_requires_private_target(admin_client, db):
    from app.content import index_content
    from app.models import Content

    c = admin_client
    original = create(c, body="Reviewed text")
    # Persisted legacy public notes remain readable. New note publication now
    # creates an independent article, so seed the historical state explicitly.
    legacy = db.get(Content, original["id"])
    legacy.visibility, legacy.status = "public", "published"
    index_content(db, legacy)
    db.commit()
    visitor = TestClient(c.app)
    url = f"/api/public/content/{original['id']}"
    assert visitor.get(url).json()["body"] == "Reviewed text"
    j = c.post(
        "/api/import", files={"file": ("private.txt", b"1. Release note\nPrivate draft", "text/plain")}
    ).json()["id"]
    process_job(j)
    base = f"/api/import/{j}"
    draft = c.post(base + "/split", json={"mode": "numbered"}).json()["drafts"][0]
    draft.update(kind="note", action="update", duplicate_id=original["id"])
    assert c.patch(base + "/drafts", json={"drafts": [draft]}).is_success
    assert c.post(base + "/confirm", json={}).status_code == 409
    assert visitor.get(url).json()["body"] == "Reviewed text"
    assert c.get(base).json()["status"] == "ready"
    draft["action"] = "new"
    assert c.patch(base + "/drafts", json={"drafts": [draft]}).is_success
    new = c.post(base + "/confirm", json={"skip_duplicates": False}).json()["result_ids"][0]
    assert new != original["id"]
    assert visitor.get(f"/api/public/content/{new}").status_code == 404


def test_settings_files_and_history_excluded_from_orphans(admin_client):
    c = admin_client
    a = upload(c, "settings.txt", b"settings file")
    assert c.patch("/api/settings", json={"avatar": a["url"]}).is_success

    def orphans():
        return {x["id"] for x in c.get("/api/files?orphaned=true").json()["items"]}

    assert a["id"] not in orphans()
    assert c.get("/api/files/" + str(a["id"])).json()["profile_fields"] == ["avatar"]
    assert c.delete(f"/api/files/{a['id']}?confirm=true").status_code == 409
    assert c.post("/api/files/batch-delete", json={"ids": [a["id"]]}).status_code == 409
    c.patch("/api/settings", json={"avatar": ""})
    assert a["id"] in orphans()
    content = create(c, body=f"[old]({a['url']})")
    rev = c.get(f"/api/content/{content['id']}/revisions").json()["items"][0]["id"]
    assert c.patch(f"/api/content/{content['id']}", json={"body": "new"}).is_success
    assert a["id"] not in orphans()
    assert c.delete(f"/api/files/{a['id']}?confirm=true").status_code == 409
    assert c.post(f"/api/content/{content['id']}/restore/{rev}").json()["body"] == content["body"]


def test_reference_public_order_and_private_fields(admin_client):
    c = admin_client
    f = upload(c, "approved.txt", b"approved")
    visitor = TestClient(c.app)
    assert c.patch(f"/api/files/{f['id']}", json={"is_public": True}).is_success
    q = create(c, kind="article", visibility="public", status="published", personal_notes=f["url"])
    assert visitor.get(f["url"]).status_code == 404
    assert c.patch(f"/api/content/{q['id']}", json={"body": f"[reference]({f['url']})"}).is_success
    assert visitor.get(f["url"]).status_code == 200
    c.patch(f"/api/content/{q['id']}", json={"body": "link removed"})
    assert visitor.get(f["url"]).status_code == 404


def test_restore_revision_after_category_merge(admin_client):
    c = admin_client
    a, b = [c.post("/api/categories", json={"name": n}).json()["id"] for n in ("Old", "New")]
    note = create(c, category_id=a, body="original Markdown")
    path = f"/api/content/{note['id']}"
    rev = c.get(path + "/revisions").json()["items"][0]["id"]
    assert c.post(f"/api/categories/{a}/merge", json={"target_id": b}).is_success
    c.patch(path, json={"body": "later"})
    r = c.post(path + f"/restore/{rev}")
    assert r.status_code == 200, r.text
    assert r.json()["body"] == "original Markdown" and r.json()["category_id"] == b
    assert r.json()["restore_warnings"]
    assert c.get(path + "/revisions").json()["items"][-1]["snapshot"]["category_id"] == a


def test_ocr_retried_attempt_rejects_old_progress_failure_and_final(admin_client):
    from app.ocr_worker import _checkpoint, claim_next

    c = admin_client
    j = c.post("/api/import", files={"file": ("attempt.txt", b"new result", "text/plain")}).json()["id"]
    _, first = claim_next(j)
    path = f"/api/import/{j}"
    assert c.post(path + "/cancel").is_success
    assert c.post(path + "/retry", json={}).is_success
    assert not _checkpoint(j, [{"number": 1, "text": "old"}], 99, attempt=first)
    _, second = claim_next(j)
    assert second > first
    assert not _checkpoint(j, [{"number": 1, "text": "old"}], 100, done=True, attempt=first)
    process_job(j, first)
    assert c.get(path).json()["status"] == "processing"
    process_job(j, second)
    state = c.get(path).json()
    assert state["status"] == "ready" and state["raw_text"] == "new result"


def test_old_ai_response_cannot_rewrite_next_attempt(admin_client, db, monkeypatch):
    from app import ai, ai_config, ai_provider
    from app.db import SessionLocal

    ai_config.put_private(
        db,
        "ai_registry",
        {
            "providers": [
                {
                    "id": "a",
                    "name": "local",
                    "protocol": "openai_responses",
                    "base_url": "http://localhost:1",
                    "credential_ref": "none",
                }
            ],
            "models": [{"id": "text", "provider_id": "a", "model_id": "fixture"}],
            "roles": {"text": "text"},
        },
    )
    j = ai.enqueue(db, kind="probe", role="text", prompt_group="document_analysis", payload={"probe": "text"})
    db.commit()
    calls = []

    def generate(*args, **kw):
        calls.append(1)
        if len(calls) == 1:
            with SessionLocal() as other:
                ai.control(j.id, "pause", other)
                ai.control(j.id, "resume", other)
            # A normal pause/resume drains in-flight work. Force a lost lease to exercise fencing.
            assert not ai.run_next()
            with SessionLocal() as other:
                stale = other.get(ai.AIJob, j.id)
                stale.status = "running"
                ai.recover_expired(other, startup=True)
                other.commit()
                ai.control(j.id, "resume", other)
            assert ai.run_next()
            raise ai_provider.ProviderError("timeout")
        return {"run": "second"}, {"tokens": 2}

    monkeypatch.setattr(ai_provider, "generate", generate)
    assert ai.run_next()
    db.refresh(j)
    assert j.status == "completed" and j.results == [{"run": "second"}]
    assert [r["status"] for r in j.runs] == ["sent", "validated"]
    assert [r["attempt"] for r in j.runs] == [1, 3]


def test_streams_and_reads_drain_only_for_workspace_restore():
    import asyncio

    from app.maintenance import RequestBarrier

    async def exercise():
        gate = RequestBarrier()
        shared = asyncio.Event()
        finish = asyncio.Event()
        restore_entered = asyncio.Event()
        result = []

        async def slow():
            async with gate.request(write=True):
                shared.set()
                await finish.wait()

        async def restore():
            async with gate.request(write=True):
                async with gate.drain_readers():
                    restore_entered.set()
                    result.append("restore")

        async def reader():
            async with gate.request(write=False):
                result.append("reader")

        task = asyncio.create_task(slow())
        await shared.wait()
        await asyncio.wait_for(reader(), 1)
        assert result == ["reader"]
        stream_open = asyncio.Event()
        stream_done = asyncio.Event()

        async def stream():
            async with gate.request(write=False):
                stream_open.set()
                await stream_done.wait()

        stream_task = asyncio.create_task(stream())
        await stream_open.wait()
        maintenance = asyncio.create_task(restore())
        finish.set()
        await task
        await asyncio.sleep(0)
        delayed = asyncio.create_task(reader())
        await asyncio.sleep(0)
        assert not restore_entered.is_set() and not delayed.done()
        stream_done.set()
        await asyncio.gather(stream_task, maintenance, delayed)
        assert result == ["reader", "restore", "reader"]

    asyncio.run(exercise())


@pytest.mark.parametrize("revision", ["0002_answers", "0003_ai", "0004_projects", "0018_upload"])
def test_v2_backup_migrates_using_its_original_schema(tmp_path, revision):
    import hashlib
    import io
    import json
    import sqlite3
    import subprocess
    import sys
    import zipfile
    from contextlib import closing

    from app.backup import SCHEMA_VERSION, migrate_copy, restore_backup, validate_backup
    from app.config import DB_PATH
    from app.db import SessionLocal
    from app.models import SiteSetting

    original = tmp_path / "workspace.sqlite3"
    migrate_copy(original, revision)
    with closing(sqlite3.connect(original)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    raw = original.read_bytes()
    manifest = {
        "format": "folio-workspace",
        "version": 2,
        "schema_version": revision,
        "files": [{"path": "database.sqlite3", "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("database.sqlite3", raw)
        z.writestr("manifest.json", json.dumps(manifest))
    assert validate_backup(buf.getvalue())["schema_version"] == revision
    assert restore_backup(buf.getvalue(), restart_workers=False)["ok"]
    with closing(sqlite3.connect(DB_PATH)) as con:
        assert con.execute("select version_num from alembic_version").fetchone() == (SCHEMA_VERSION,)
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []

    # Like a restarted worker, the child opens the database under its live filename.
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sqlite3, sys\n"
            "with sqlite3.connect(sys.argv[1]) as db:\n"
            "    db.execute('INSERT INTO site_settings(key, value) VALUES (?, ?)', ('worker_checkpoint', 'true'))\n",
            str(DB_PATH),
        ],
        check=True,
    )
    with SessionLocal() as session:
        setting = session.get(SiteSetting, "worker_checkpoint")
        assert setting is not None and setting.value is True


def test_historical_question_links_do_not_point_at_recycled_content(admin_client):
    c = admin_client
    note = create(c, kind="interview", title="Practice interview")
    q = c.post(f"/api/interviews/{note['id']}/convert-question", json={"title": "Linked question"}).json()
    qid = q.get("id") or q.get("question_id")
    url = f"/api/content/{qid}"
    assert c.delete(url).is_success
    assert c.get(url).json()["deleted_at"]
    assert c.post(url + "/restore-trash").json()["deleted_at"] is None
    assert c.delete(url).is_success and c.delete(url + "/purge?confirm=true").is_success
    new = create(c, title="Unrelated")
    assert new["id"] > qid and c.get(url).status_code == 404
    assert qid in c.get(f"/api/content/{note['id']}").json()["extra"]["related_question_ids"]


def test_missing_legacy_attachment_can_restore_text_without_rebinding_a_reused_id(admin_client, db):
    from app.models import ContentRevision

    c = admin_client
    q = create(c)
    file = upload(c, "later.txt", b"unrelated later file")
    # A historical source with no verified attachment association, as for an old missing file.
    rev = ContentRevision(
        content_id=q["id"],
        snapshot={
            "title": "Saved before",
            "body": f"[old]({file['url']})",
            "attachment_ids": [file["id"]],
            "category_id": None,
            "visibility": "public",
            "status": "published",
        },
        reason="old fixture",
    )
    db.add(rev)
    db.commit()
    r = c.post(f"/api/content/{q['id']}/restore/{rev.id}")
    assert r.is_success, r.text
    assert r.json()["visibility"] == "private" and r.json()["attachment_ids"] == []
    assert r.json()["body"] == f"[old](#missing-attachment-{file['id']})"
    assert rev.snapshot["body"] == f"[old]({file['url']})"
    assert len(r.json()["restore_warnings"]) == 2


def test_migrated_public_files_require_new_consent_for_future_uses(admin_client, db):
    from app.models import Attachment

    c = admin_client
    a = upload(c, "old.txt", b"existing legacy grant")
    db.get(Attachment, a["id"]).is_public = True
    db.commit()
    create(c, kind="article", body=a["url"], visibility="public", status="published")
    anon = TestClient(c.app)
    assert anon.get(a["url"]).status_code == 404
    assert c.patch(f"/api/files/{a['id']}", json={"is_public": True}).json()["public_reusable"]
    assert anon.get(a["url"]).is_success
