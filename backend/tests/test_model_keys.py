"""Host-local model credentials, using real HTTP, private files, SQLite and the maintenance CLI."""

import hashlib
import json
import logging
import os
import secrets
import stat
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import ai_config, ai_keys
from app.config import BACKUP_DIR, DATA_DIR, ROOT
from app.main import app


def direct(secret, url="https://models.example.invalid/v1"):
    return {
        "provider": {
            "id": "provider-one",
            "name": "Demo",
            "protocol": "openai_responses",
            "base_url": url,
            "credential_ref": "direct",
        },
        "api_key": secret,
        "model": {"id": "model-one", "provider_id": "provider-one", "model_id": "example"},
    }


def test_direct_catalog_never_saves_key_or_echoes_provider_error(admin_client, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    directory = tmp_path / "vault"
    monkeypatch.setattr(ai_keys, "KEY_DIR", directory)
    secret = secrets.token_urlsafe(32)

    class Catalog(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            assert self.headers["Authorization"] == "Bearer " + secret
            self.server.paths.append(self.path)
            status = self.server.status
            data = {"data": [{"id": "example"}, {"id": secret}]} if status == 200 else {"error": secret}
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Catalog)
    server.status, server.paths = 200, []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = direct(secret, f"http://127.0.0.1:{server.server_port}/v1")
        request.pop("model")
        path = "/api/ai/config/discover"
        ok = admin_client.post(path, json=request)
        assert ok.is_success and ok.json() == {"models": ["example"]}
        assert ok.headers["Cache-Control"] == "no-store"
        server.status = 401
        error = admin_client.post(path, json=request)
        assert error.status_code == 502 and secret not in error.text and secret not in caplog.text
        invalid = admin_client.post(path, json={**request, "api_key": secret + "\n"})
        assert invalid.status_code == 422 and secret not in invalid.text
        assert invalid.headers["Cache-Control"] == "no-store"
        blocked = admin_client.post(path, json=request, headers={"Origin": "https://other.invalid"})
        assert blocked.status_code == 403 and blocked.headers["Cache-Control"] == "no-store"
        misfiled = admin_client.post(
            path,
            json={
                **request,
                "provider": {**request["provider"], "base_url": "https://example.invalid/" + secret},
            },
        )
        assert misfiled.status_code == 422 and secret not in misfiled.text
        assert server.paths == ["/v1/models"] * 2
        assert not directory.exists()
        assert admin_client.get("/api/ai/config/export").json()["providers"] == []
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_saved_key_is_bound_retry_safe_and_rotation_is_compare_and_swap(admin_client, monkeypatch, tmp_path):
    monkeypatch.setattr(ai_keys, "KEY_DIR", tmp_path / "vault")
    secret = secrets.token_urlsafe(32)
    request = direct(secret)
    path = "/api/ai/config/models"
    rotate = "/api/ai/config/providers/provider-one/key"
    save = admin_client.post(path, json=request)
    assert save.is_success and secret not in save.text and save.headers["Cache-Control"] == "no-store"
    [old] = save.json()["providers"]
    first_file = ai_keys.KEY_DIR / old["credential_ref"][4:]
    assert stat.S_IMODE(ai_keys.KEY_DIR.stat().st_mode) == 0o700
    assert stat.S_IMODE(first_file.stat().st_mode) == 0o600
    assert ai_config.credentials(old) == (secret, {})
    retry = admin_client.post(path, json=request)
    assert retry.json() == save.json() and list(ai_keys.KEY_DIR.iterdir()) == [first_file]
    assert admin_client.post(path, json={**request, "api_key": secrets.token_urlsafe(32)}).status_code == 409
    for changed in [{"id": "other"}, {"base_url": old["base_url"] + "/other"}, {"protocol": "gemini"}]:
        with pytest.raises(ValueError):
            ai_config.credentials({**old, **changed})
        imported = {"providers": [{**old, **changed}]}
        response = admin_client.post(
            "/api/ai/config/preview", json={"text": json.dumps(imported), "conflict": "update"}
        )
        assert response.status_code == 422
    fresh = secrets.token_urlsafe(32)
    payload = {"expected_ref": old["credential_ref"], "api_key": fresh}
    assert (
        admin_client.put(rotate, json={**payload, "base_url": "https://invalid.example"}).status_code == 422
    )
    assert admin_client.put(rotate, json=payload, headers={"X-CSRF-Token": ""}).status_code == 403
    updated = admin_client.put(rotate, json=payload)
    assert updated.is_success and updated.headers["Cache-Control"] == "no-store"
    assert fresh not in updated.text and secret not in updated.text
    [current] = updated.json()["providers"]
    assert current["credential_ref"] != old["credential_ref"] and ai_config.credentials(current) == (
        fresh,
        {},
    )
    assert admin_client.put(rotate, json=payload).status_code == 409
    assert admin_client.post("/api/ai/config/discover", json={"provider": old}).status_code == 409
    assert ai_config.credentials(old) == (secret, {})  # Pinned historical jobs keep their own credential.
    # A missing host key after restoring elsewhere can be replaced without adding a second model.
    (ai_keys.KEY_DIR / current["credential_ref"][4:]).unlink()
    assert admin_client.get("/api/ai/config").json()["configured"][old["id"]] is False
    restored = admin_client.put(rotate, json={**payload, "expected_ref": current["credential_ref"]})
    assert restored.json()["configured"][old["id"]] and len(restored.json()["models"]) == 1


def test_save_failure_keeps_previous_key_and_cleans_staged_file(admin_client, monkeypatch, tmp_path):
    monkeypatch.setattr(ai_keys, "KEY_DIR", tmp_path / "vault")
    created = admin_client.post("/api/ai/config/models", json=direct(secrets.token_urlsafe(32)))
    [provider] = created.json()["providers"]
    files = list(ai_keys.KEY_DIR.iterdir())

    def fail(*args):
        raise OSError("simulated storage failure")

    monkeypatch.setattr(ai_config, "put_private", fail)
    failed = admin_client.put(
        "/api/ai/config/providers/provider-one/key",
        json={"expected_ref": provider["credential_ref"], "api_key": secrets.token_urlsafe(32)},
    )
    assert failed.status_code == 503 and list(ai_keys.KEY_DIR.iterdir()) == files
    assert admin_client.get("/api/ai/config").json()["providers"] == [provider]
    files[0].chmod(0o644)
    assert not ai_config.configured(provider)
    files[0].chmod(0o600)
    ai_keys.KEY_DIR.chmod(0o755)
    assert not ai_config.configured(provider)


def test_backup_restore_cli_excludes_keys_and_worker_resolves_same_host(tmp_path):
    secret = secrets.token_urlsafe(32)
    request = direct(secret)
    with TestClient(app) as client:
        setup = client.post(
            "/api/auth/setup", json={"username": "owner", "password": secrets.token_urlsafe(32)}
        )
        assert setup.is_success
        client.headers["X-CSRF-Token"] = setup.json()["csrf_token"]
        save = client.post("/api/ai/config/models", json=request)
        assert save.is_success and save.json()["configured"]["provider-one"]
        assert secret not in client.get("/api/ai/config/export").text
        assert client.post("/api/ai/probe", json={"models": ["model-one"], "tests": ["text"]}).is_success
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend")}

    def run(module_args, env, stdin=None):
        return subprocess.run(
            [sys.executable, *module_args],
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout

    archive = BACKUP_DIR / json.loads(run(["-m", "app.cli", "backup"], env))["filename"]
    with zipfile.ZipFile(archive) as contents:
        assert all(
            ".model-keys" not in name and secret.encode() not in contents.read(name)
            for name in contents.namelist()
        )
        assert b"key:" in contents.read("database.sqlite3")
    check_worker = (
        "import hashlib; from app.ai_config import credentials, configured; "
        "from app.ai_models import AIJob; from app.db import SessionLocal; "
        "db = SessionLocal(); p = db.query(AIJob).one().model_snapshot['provider']; "
        "print(hashlib.sha256(credentials(p)[0].encode()).hexdigest() if configured(p) else 'missing')"
    )
    for location in (DATA_DIR, tmp_path / "different-host"):
        target = {
            **env,
            "WORKSPACE_DATA_DIR": str(location),
            "DATABASE_URL": f"sqlite:///{location}/workspace.sqlite3",
        }
        output = run(["-m", "app.cli", "restore", "--file", str(archive)], target, "RESTORE\n")
        assert '"ok": true' in output and secret not in output
        expected = hashlib.sha256(secret.encode()).hexdigest() if location == DATA_DIR else "missing"
        assert run(["-c", check_worker], target).strip() == expected
