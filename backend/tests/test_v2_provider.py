"""Only the vendor HTTP boundary is synthetic. Sessions, SQLite and SDKs are real."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi import HTTPException

from app import ai, ai_config, ai_provider
from app.db import SessionLocal


def registry(url):
    providers = [
        {
            "id": "a",
            "name": "service-a",
            "protocol": "openai_responses",
            "base_url": url,
            "credential_ref": "none",
        },
        {"id": "b", "name": "service-b", "protocol": "anthropic", "base_url": url, "credential_ref": "none"},
    ]
    models = [{"id": "model-" + p["id"], "provider_id": p["id"], "model_id": "same-name"} for p in providers]
    return {
        "schema_version": 1,
        "providers": providers,
        "models": models,
        "roles": {"text": "model-a", "review": "model-b"},
    }


def install(db):
    data = registry("http://127.0.0.1:1")
    ai_config.put_private(db, "ai_registry", data)
    db.commit()
    return data


def test_config_preview_confirm_and_conflict(admin_client):
    c = admin_client
    data = registry("http://127.0.0.1:1")
    req = {"source": "json", "text": json.dumps(data)}
    pending = c.post("/api/ai/config/preview", json=req).json()
    assert not c.get("/api/ai/config").json()["providers"]
    assert c.post("/api/ai/config/confirm", json={**req, "preview_hash": "old"}).status_code == 409
    assert c.post("/api/ai/config/confirm", json={**req, "preview_hash": pending["preview_hash"]}).is_success
    assert c.get("/api/ai/config/export").json()["roles"] == data["roles"]
    same = c.post("/api/ai/config/preview", json=req).json()
    assert all(x["action"] == "unchanged" for x in same["changes"]["models"])
    assert c.put("/api/ai/config/roles", json={"roles": {"review": "model-a", "text": "model-b"}}).is_success
    data["providers"][0]["base_url"] = "http://localhost:2"
    update = c.post("/api/ai/config/preview", json={**req, "text": json.dumps(data), "conflict": "update"})
    assert update.json()["changes"]["providers"][0]["action"] == "update"


def test_local_secret_host_binding_and_redaction(tmp_path, monkeypatch, admin_client):
    local = tmp_path / "local.toml"
    local.write_text(
        'model_provider = "sample"\nmodel = "luna-test"\n[model_providers.sample]\nwire_api="responses"\nbase_url="https://example.invalid/v1"\nexperimental_bearer_token="private-fixture-token"\n'
    )
    monkeypatch.setattr(ai_config, "LOCAL_API", local)
    c = admin_client
    r = c.post("/api/ai/config/preview", json={"source": "local"})
    assert r.is_success and "private-fixture-token" not in r.text
    assert r.json()["configured"]["local-api"]
    p = r.json()["config"]["providers"][0]
    with pytest.raises(ValueError):
        ai_config.credentials({**p, "base_url": "https://other.invalid"})
    monkeypatch.setenv("SAMPLE_API_KEY", "private-fixture-token")
    p = {**p, "credential_ref": "env:SAMPLE_API_KEY"}
    with pytest.raises(ValueError):
        ai_config.credentials(p)
    monkeypatch.setenv("SAMPLE_BASE_URL", p["base_url"])
    assert ai_config.credentials(p) == ("private-fixture-token", {})
    p["credential_ref"] = "private-fixture-token"
    r = c.post("/api/ai/config/preview", json={"text": json.dumps({"providers": [p]})})
    assert r.status_code == 422 and "private-fixture-token" not in r.text


def test_yaml_safe_subset(admin_client):
    c = admin_client
    data = """model_list:
- model_name: first
  litellm_params:
    model: openai/example
    api_base: https://example.invalid/v1
    api_key: os.environ/SAMPLE_API_KEY
custom_callback: ignored
"""
    r = c.post("/api/ai/config/preview", json={"source": "yaml", "text": data})
    assert r.is_success and r.json()["ignored_fields"] == ["custom_callback"]
    for bad in [
        data.replace("openai/", "other/"),
        data.replace("os.environ/SAMPLE_API_KEY", "literal-secret"),
        "x: &a []\ny: *a",
        "sample: !!python/name:os.system",
    ]:
        assert c.post("/api/ai/config/preview", json={"source": "yaml", "text": bad}).status_code == 422
    assert c.get("/api/ai/config/export").json()["models"] == []


def test_no_model_budget_pause_cancel_and_interruption(db):
    with pytest.raises(HTTPException):
        ai.enqueue(db, kind="probe", role="text", prompt_group="document_analysis", payload={"probe": "text"})
    install(db)
    j = ai.enqueue(
        db,
        kind="probe",
        role="text",
        prompt_group="document_analysis",
        payload={"probe": "text"},
        token_budget=10,
    )
    db.commit()
    ai.run_next()
    db.refresh(j)
    assert j.status == "budget_exceeded" and j.runs == []
    j = ai.enqueue(db, kind="probe", role="text", prompt_group="document_analysis", payload={"probe": "text"})
    db.commit()
    ai.control(j.id, "pause", db)
    assert not ai.run_next()
    ai.control(j.id, "resume", db)
    ai.control(j.id, "cancel", db)
    assert not ai.run_next()


@pytest.fixture
def service():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.server.seen.append((self.path, "catalog"))
            ids = ("first", "second", "first", "x" * 161)
            if self.path.startswith("/v1beta/"):
                response = {"models": [{"name": "models/" + name} for name in ids]}
            else:
                response = {"object": "list", "data": [{"id": name} for name in ids]}
            if self.server.status != 200:
                response = {"error": {"message": "private-upstream-detail"}}
            body = json.dumps(response).encode()
            self.send_response(self.server.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            raw = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.seen.append((self.path, raw))
            status = self.server.status
            if self.path.endswith("/responses"):
                response = {
                    "id": "r_substitute",
                    "object": "response",
                    "created_at": 1,
                    "status": "completed",
                    "model": "same-name",
                    "output": [
                        {
                            "id": "m",
                            "type": "message",
                            "role": "assistant",
                            "status": "completed",
                            "content": [{"type": "output_text", "text": '{"ok":true}', "annotations": []}],
                        }
                    ],
                    "usage": {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8},
                }
            else:
                response = {
                    "id": "m",
                    "type": "message",
                    "role": "assistant",
                    "model": "same-name",
                    "content": [{"type": "text", "text": '{"ok":true}'}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 5, "output_tokens": 3},
                }
            if status != 200:
                response = {"error": {"message": "private-upstream-detail"}}
            b = json.dumps(response).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen, server.status = [], 200
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize(
    ("protocol", "base_path", "list_path", "prefix"),
    [
        ("openai_responses", "/v1", "/v1/models", ""),
        ("openai_compatible", "/v1", "/v1/models", ""),
        ("anthropic", "", "/v1/models", ""),
        ("gemini", "", "/v1beta/models", "models/"),
    ],
)
def test_discover_lists_unsaved_provider_without_creating_config_or_jobs(
    admin_client, service, monkeypatch, protocol, base_path, list_path, prefix
):
    monkeypatch.setenv("ALL_PROXY", "unsupported-scheme://ignored.invalid")
    provider = registry(f"http://127.0.0.1:{service.server_port}{base_path}")["providers"][0]
    request = {"provider": {**provider, "protocol": protocol}}
    path = "/api/ai/config/discover"
    assert admin_client.post(path, json=request, headers={"X-CSRF-Token": ""}).status_code == 403
    response = admin_client.post(path, json=request)
    assert response.status_code == 200 and response.json() == {
        "models": [prefix + "first", prefix + "second"]
    }
    assert [(path.split("?")[0], action) for path, action in service.seen] == [(list_path, "catalog")]
    service.status = 403
    rejected = admin_client.post(path, json=request)
    assert rejected.status_code == 502 and "权限" in rejected.json()["detail"]
    assert "private-upstream-detail" not in rejected.text
    assert admin_client.get("/api/ai/config/export").json()["providers"] == []
    assert admin_client.get("/api/ai/jobs").json()["items"] == []


def test_discover_validates_before_request_and_redacts_input(admin_client, service, monkeypatch, tmp_path):
    provider = registry(f"http://127.0.0.1:{service.server_port}")["providers"][0]
    monkeypatch.setenv("DISCOVER_API_KEY", "private-fixture-key")
    monkeypatch.setenv("DISCOVER_BASE_URL", "https://other.invalid")
    private = tmp_path / ".api"
    private.write_text(
        'model_provider = "gateway"\n[model_providers.gateway]\nwire_api = "responses"\n'
        'experimental_bearer_token = "private-fixture-key"\n'
    )
    monkeypatch.setattr(ai_config, "LOCAL_API", private)
    for change in [
        {"credential_ref": "private-fixture-key"},
        {"base_url": "https://example.invalid/?key=private-fixture-key"},
        {"enabled": False},
        {"credential_ref": "env:DISCOVER_API_KEY"},
        {"credential_ref": "local:api"},
        {"api_key": "private-fixture-key"},
    ]:
        response = admin_client.post("/api/ai/config/discover", json={"provider": {**provider, **change}})
        assert response.status_code == 422 and "private-fixture-key" not in response.text
    assert service.seen == []


def test_two_protocols_real_sdk_and_rate_limit(db, service):
    ai_config.put_private(db, "ai_registry", registry(f"http://127.0.0.1:{service.server_port}"))
    db.commit()
    for role, expected_path in [("text", "/responses"), ("review", "/v1/messages")]:
        j = ai.enqueue(
            db,
            kind="probe",
            role=role,
            prompt_group="document_analysis",
            payload={"probe": "json_schema"},
            max_calls=1,
        )
        db.commit()
        assert ai.run_next()
        db.refresh(j)
        assert j.status == "completed" and j.results == [{"ok": True}] and j.runs[0]["tokens"] == 8, (
            role,
            j.status,
            j.error_code,
            service.seen,
        )
        assert service.seen[-1][0] == expected_path
    service.status = 429
    j = ai.enqueue(
        db,
        kind="probe",
        role="text",
        prompt_group="document_analysis",
        payload={"probe": "json"},
        max_calls=1,
    )
    db.commit()
    assert ai.run_next()
    db.refresh(j)
    assert (j.status, j.error_code) == (
        "failed",
        "rate_limited",
    ) and "private-upstream-detail" not in json.dumps(j.runs)


def test_control_during_inflight_and_failed_unit_retry(db, monkeypatch):
    install(db)
    j = ai.enqueue(db, kind="probe", role="text", prompt_group="document_analysis", payload={"probe": "text"})
    db.commit()

    def cancel(*args, **kwargs):
        with SessionLocal() as other:
            ai.control(j.id, "cancel", other)
        return {"ok": True}, {"tokens": 4}

    monkeypatch.setattr(ai_provider, "generate", cancel)
    ai.run_next()
    db.refresh(j)
    assert j.status == "cancelled" and j.results == [] and j.runs[0]["status"] == "discarded"

    def timeout(*args, **kwargs):
        raise ai_provider.ProviderError("timeout")

    monkeypatch.setattr(ai_provider, "generate", timeout)
    j = ai.enqueue(
        db,
        kind="ai",
        role="text",
        prompt_group="knowledge_enrichment",
        payload={"question_id": 123},
        units=[{"question": "synthetic"}],
    )
    db.commit()
    ai.run_next()
    ai.run_next()
    db.refresh(j)
    # A read timeout may already be billable. Ordinary resume must not send twice.
    assert (j.error_code, j.status, len(j.runs)) == ("result_unknown", "interrupted", 1)
    assert j.runs[0]["error_code"] == "timeout"
    with pytest.raises(HTTPException):
        ai.control(j.id, "resume", db)
    assert all(r["reserve"] > 0 for r in j.runs)


def test_private_surfaces(client):
    for path in ("config", "config/export", "prompts", "prompts/qa_extraction", "jobs", "jobs/1"):
        assert client.get("/api/ai/" + path).status_code == 401
    for path in (
        "config/discover",
        "config/models",
        "config/preview",
        "config/confirm",
        "probe",
        "evaluation",
        "jobs/1/resume",
        "prompts/qa_extraction",
    ):
        assert client.post("/api/ai/" + path, json={}).status_code == 401
    assert client.put("/api/ai/config/providers/sample/key", json={}).status_code == 401


def test_local_api2_is_separate_and_preferred(tmp_path, monkeypatch):
    cfg = tmp_path / ".api"
    cfg.write_text(
        'model_provider="first"\nmodel="luna"\n[model_providers.first]\nwire_api="responses"\nbase_url="https://first.invalid/v1"\nexperimental_bearer_token="first-fixture"\n# api2\nbase_url="http://localhost:12345/v1"\nmodel="luna"\napi_key="second-fixture"\n'
    )
    monkeypatch.setattr(ai_config, "LOCAL_API", cfg)
    r = ai_config.local_registry()
    assert set(r.roles.values()) == {"local-model2"}
    first, second = [p.model_dump() for p in r.providers]
    assert ai_config.credentials(second) == ("second-fixture", {})
    assert ai_config.credentials(first) == ("first-fixture", {})
    with pytest.raises(ValueError):
        ai_config.credentials({**second, "base_url": first["base_url"]})
    assert "second-fixture" not in r.model_dump_json()


def test_smoke_schema_can_pass_while_business_schema_requires_plain_json(db, monkeypatch):
    install(db)
    job = ai.enqueue(
        db,
        kind="inspect",
        role="text",
        prompt_group="content_normalization",
        payload={},
        units=[{"output_schema": {"type": "object"}}],
    )
    ai_config.put_private(
        db, "ai_probes", {ai_config.digest(job.model_snapshot): {"json_schema": {"status": "supported"}}}
    )
    db.commit()
    modes = []

    def respond(profile, prompt, unit, *, probe, schema_mode, timeout):
        modes.append(schema_mode)
        if schema_mode:
            raise ai_provider.ProviderError("http_400")
        return {"body_md": "fixture"}, {"tokens": 10}

    monkeypatch.setattr(ai_provider, "generate", respond)
    assert ai.run_next() and ai.run_next()
    db.refresh(job)
    assert modes == [True, False]
    assert job.status == "completed" and len(job.results) == 1
    assert [r["status"] for r in job.runs] == ["failed", "validated"]


def test_page_images_request_high_detail_while_color_probe_keeps_low_detail(db, service):
    import base64

    ai_config.put_private(db, "ai_registry", registry(f"http://127.0.0.1:{service.server_port}"))
    db.commit()
    profile = ai.profile_for(db, "text")
    prompt = {"system_prompt": "Return JSON", "examples": []}
    ai_provider.generate(
        profile, prompt, {"vision_review": True, "image_jpeg": base64.b64encode(b"fixture").decode()}
    )
    picture = service.seen[-1][1]["input"][0]["content"][-1]
    assert picture["type"] == "input_image" and picture["detail"] == "high"
    ai_provider.generate(
        profile,
        prompt,
        {"table_crops": [{"attachment": 1}], "image_jpeg": base64.b64encode(b"fixture").decode()},
    )
    assert service.seen[-1][1]["input"][0]["content"][-1]["detail"] == "high"
    # This HTTP fixture returns {"ok": true}; a real color probe requires the observed color.
    with pytest.raises(ai_provider.ProviderError, match="invalid_output"):
        ai_provider.generate(profile, prompt, {}, probe="vision")
    assert service.seen[-1][1]["input"][0]["content"][-1]["detail"] == "low"
