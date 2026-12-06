"""Saved per-model reasoning settings, task snapshots and outbound SDK requests."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select

from app import ai, ai_config, ai_provider
from app.ai_models import Dispatch
from app.db import SessionLocal


@pytest.fixture
def gateway():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.requests.append(body)
            message = {"role": "assistant", "content": '{"answer":2}'}
            block = {"text": message["content"], "type": "text"}
            report = {"effort": self.server.effort} if self.server.effort else body.get("reasoning")
            if self.path.endswith("/responses"):
                response = {
                    "object": "response",
                    "id": "r",
                    "created_at": 1,
                    "status": "completed",
                    "model": body["model"],
                    "reasoning": report,
                    "output": [
                        {
                            "type": "message",
                            "id": "m",
                            "role": "assistant",
                            "content": [{**block, "type": "output_text", "annotations": []}],
                        }
                    ],
                }
            elif self.path.endswith("/chat/completions"):
                response = {
                    "object": "chat.completion",
                    "id": "c",
                    "created": 1,
                    "model": body["model"],
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                }
            elif self.path.endswith("/messages"):
                response = {
                    "type": "message",
                    "id": "m",
                    "model": body["model"],
                    "role": "assistant",
                    "content": [block],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 4, "output_tokens": 2},
                }
            else:
                response = {
                    "candidates": [
                        {
                            "content": {"role": "model", "parts": [{"text": block["text"]}]},
                            "finishReason": "STOP",
                        }
                    ]
                }
            status = 200
            if self.server.rejection:
                status, response = self.server.rejection(response)
            if body.get("stream"):
                events = [
                    {"type": "response.created", "response": response, "sequence_number": 0},
                    {
                        "type": "response.output_text.delta",
                        "item_id": "m",
                        "output_index": 0,
                        "content_index": 0,
                        "sequence_number": 1,
                        "logprobs": [],
                        "delta": "test",
                    },
                ]
                raw = "".join(f"data: {json.dumps(item)}\n\n" for item in events).encode()
                content_type = "text/event-stream"
            else:
                raw = json.dumps(response).encode()
                content_type = "application/json"
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.requests, server.effort, server.rejection = [], None, None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def registry(port, protocol="openai_responses", model_id="gpt-6-luna"):
    return {
        "providers": [
            {
                "id": "service",
                "name": "service",
                "protocol": protocol,
                "base_url": f"http://127.0.0.1:{port}",
                "credential_ref": "none",
            }
        ],
        "models": [{"id": "saved", "model_id": model_id, "provider_id": "service"}],
        "roles": {"text": "saved"},
    }


@pytest.mark.parametrize(
    ("protocol", "marker", "expected"),
    [
        ("openai_responses", "max_output_tokens", "output_truncated"),
        ("openai_responses", "content_filter", "output_filtered"),
        ("openai_responses", None, "output_incomplete"),
        ("openai_compatible", "length", "output_truncated"),
        ("openai_compatible", "tool_calls", "output_incomplete"),
        ("anthropic", "max_tokens", "output_truncated"),
        ("anthropic", "refusal", "output_filtered"),
        ("gemini", "MAX_TOKENS", "output_truncated"),
        ("gemini", "SAFETY", "output_filtered"),
    ],
)
def test_incomplete_json_is_rejected_at_vendor_boundary(db, gateway, protocol, marker, expected):
    ai_config.put_private(db, "ai_registry", registry(gateway.server_port, protocol, "sample"))

    def reject(response):
        if protocol == "openai_responses":
            response.update(status="incomplete", incomplete_details={"reason": marker} if marker else None)
        elif protocol == "openai_compatible":
            response["choices"][0]["finish_reason"] = marker
        elif protocol == "anthropic":
            response["stop_reason"] = marker
        else:
            response["candidates"][0]["finishReason"] = marker
        return 200, response

    gateway.rejection = reject
    with pytest.raises(ai_provider.ProviderError, match=f"^{expected}$"):
        ai_provider.generate(
            ai.profile_for(db, "text"),
            {"system_prompt": "Return JSON", "examples": []},
            {"question": "Example"},
        )
    assert len(gateway.requests) == 1


def test_provider_context_error_keeps_only_machine_code(db, gateway):
    ai_config.put_private(db, "ai_registry", registry(gateway.server_port))
    gateway.rejection = lambda _: (
        400,
        {"error": {"code": "context_length_exceeded", "message": "private upstream detail"}},
    )
    with pytest.raises(ai_provider.ProviderError, match="^context_limit$"):
        ai_provider.generate(
            ai.profile_for(db, "text"),
            {"system_prompt": "Return JSON", "examples": []},
            {"question": "Example"},
        )


@pytest.mark.parametrize(
    ("parallel", "error"),
    [(False, "output_truncated"), (True, "output_truncated"), (False, "context_limit")],
)
def test_failed_extraction_resumes_from_smaller_source_ranges(admin_client, db, gateway, parallel, error):
    from app.ocr_worker import process_job
    from app.v2_models import ImportReview

    client = admin_client
    ai_config.put_private(db, "ai_registry", registry(gateway.server_port))
    db.commit()
    titles = [
        "1. What is paging?",
        "2. How does the kernel distinguish a process from a thread during scheduling?",
        "3. What is a mutex?",
    ]
    answers = ["A" * 4290, "Own address space", "Mutual exclusion"]
    source = "\n".join(f"{title}\n{answer}" for title, answer in zip(titles, answers, strict=True))
    uploaded = client.post("/api/import", files={"file": ("ordered.md", source, "text/markdown")})
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    process_job(jid)
    reviewed = f"/api/v2/import/{jid}"
    response = client.post(reviewed + "/analyze", json={"parallel": parallel})
    response.raise_for_status()
    parent = db.get(ai.AIJob, response.json()["job_id"])
    assert len(parent.units) == 2
    failed = db.get(ai.AIJob, parent.payload["children"][1]) if parallel else parent
    index = 0 if parallel else 1
    uri = f"/api/v3/imports/{jid}/units/{failed.id}/{index}"
    seen = []

    def reply(response):
        unit = json.loads(gateway.requests[-1]["input"][0]["content"][0]["text"])
        blocks = unit["blocks"]
        seen.append([line for _, line in blocks])
        head, answer = [b[0] for b in blocks[:2]]
        response["output"][0]["content"][0]["text"] = json.dumps(
            {"questions": [{"question": head, "answers": [{"start": answer, "end": answer}]}]}
        )
        if len(blocks) == 4:
            if error == "context_limit":
                return 400, {"error": {"code": "context_length_exceeded", "message": "Input exceeds context"}}
            response.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
        return 200, response

    gateway.rejection = reply
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    db.expire_all()
    assert failed.error_code == error
    assert len(failed.results) == index and parent.progress_done == 1
    assert db.get(ImportReview, jid) is None
    assert db.scalars(select(Dispatch.state).order_by(Dispatch.id)).all() == ["applied", "failed"]
    before = client.get(uri).json()
    preview = before["split"]
    assert before["result"] is None and not before["replay"]
    assert preview["kept"] == 1 and [p["blocks"] for p in preview["parts"]] == [2, 2]
    pre = client.get("/api/v3/imports/control/preview", params={"key": f"file:{jid}"}).json()
    assert pre["failed"] == [] and pre["resize"] == [failed.id]
    req = {"expected": preview["expected"]}
    assert client.post(uri + "/split", json=req, headers={"X-CSRF-Token": ""}).status_code == 403
    assert client.post(uri + "/split", json={"expected": "0" * 64}).status_code == 409
    accepted = client.post(uri + "/split", json=req)
    accepted.raise_for_status()
    assert client.post(uri + "/split", json=req).json() == accepted.json()
    assert client.get(uri).json()["attempts"][0]["before_split"]
    ai.recover_worker()
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    db.expire_all()
    assert parent.status == "completed" and parent.progress_done == 3
    assert len(parent.units) == 3 and len(parent.runs) == 4
    actual = client.get(reviewed + "/review").json()
    assert [(r["title"], r["answer"]) for r in actual["drafts"]] == list(zip(titles, answers, strict=True))
    assert not actual["unassigned"]
    assert seen == [
        [titles[0], answers[0]],
        [titles[1], answers[1], titles[2], answers[2]],
        [titles[1], answers[1]],
        [titles[2], answers[2]],
    ]


def test_setting_survives_export_and_captures_each_job_at_enqueue(admin_client, gateway):
    data = registry(gateway.server_port)
    api = "/api/ai/config"
    effort = api + "/models/saved/reasoning"
    params = {"protocol": "openai_responses", "model_id": "gpt-6-luna"}
    levels = admin_client.post(api + "/reasoning-options", json=params).json()["levels"]
    assert "low" in levels and "high" in levels and "minimal" not in levels
    assert admin_client.post(api + "/reasoning-options", json={**params, "model_id": "arbitrary"}).json() == {
        "levels": []
    }
    with SessionLocal() as db:
        ai_config.put_private(db, "ai_registry", data)
        db.commit()
        legacy_profile = ai.profile_for(db, "text")
        assert "reasoning_effort" not in legacy_profile
        old = ai.enqueue(
            db,
            kind="evaluation",
            role="text",
            prompt_group="qa_extraction",
            payload={"expected": [{"answer": 2}]},
            units=[{"question": "1+1"}],
        )
        db.commit()
        old_id = old.id
    conf = admin_client.get(api).json()
    original_hash = conf["active_profiles"]["saved"]
    assert conf["reasoning_options"]["saved"] == levels
    assert ai_config.digest(legacy_profile) == original_hash
    new_setting = {"reasoning_effort": "high", "expected_profile": original_hash}
    assert admin_client.put(effort, json=new_setting, headers={"X-CSRF-Token": ""}).status_code == 403
    assert admin_client.put(effort, json={**new_setting, "reasoning_effort": "minimal"}).status_code == 422
    conf = admin_client.put(effort, json=new_setting).json()
    changed_hash = conf["active_profiles"]["saved"]
    assert changed_hash != original_hash
    assert admin_client.get(api + "/export").json()["models"][0]["reasoning_effort"] == "high"
    assert admin_client.put(effort, json={**new_setting, "reasoning_effort": None}).status_code == 409
    with SessionLocal() as db:
        new = ai.enqueue(
            db,
            kind="evaluation",
            role="text",
            prompt_group="qa_extraction",
            payload={"expected": [{"answer": 2}]},
            units=[{"question": "1+1"}],
        )
        db.commit()
        new_id = new.id
    reset = admin_client.put(effort, json={"reasoning_effort": None, "expected_profile": changed_hash})
    assert reset.json()["active_profiles"]["saved"] == original_hash
    assert "reasoning_effort" not in admin_client.get(api + "/export").json()["models"][0]
    assert ai.run_next() and ai.run_next()
    assert "reasoning" not in gateway.requests[0]
    assert gateway.requests[1]["reasoning"] == {"effort": "high"}
    rows = [admin_client.get(f"/api/ai/jobs/{id}").json() for id in (old_id, new_id)]
    assert [r["status"] for r in rows] == ["completed", "completed"]
    assert [r["model_snapshot"].get("reasoning_effort") for r in rows] == [None, "high"]
    data["models"][0]["reasoning_effort"] = "minimal"
    assert (
        admin_client.post(api + "/preview", json={"text": json.dumps(data), "conflict": "update"}).status_code
        == 422
    )


def test_new_model_paths_validate_and_save_explicit_effort(admin_client):
    registry_input = registry(12345)
    model = {**registry_input["models"][0], "reasoning_effort": "high"}
    request = {
        "provider": {**registry_input["providers"][0], "credential_ref": "direct"},
        "model": model,
        "api_key": "synthetic-key-only",
    }
    api = "/api/ai/config"
    rejected = admin_client.post(
        api + "/models", json={**request, "model": {**model, "reasoning_effort": "minimal"}}
    )
    assert rejected.status_code == 422
    assert admin_client.get(api).json()["providers"] == []
    created = admin_client.post(api + "/models", json=request)
    assert created.is_success and created.json()["models"][0]["reasoning_effort"] == "high"
    req = {"text": json.dumps({"models": [{**model, "id": "second", "reasoning_effort": "low"}]})}
    preview = admin_client.post(api + "/preview", json=req)
    assert preview.status_code == 200
    confirmed = admin_client.post(
        api + "/confirm", json={**req, "preview_hash": preview.json()["preview_hash"]}
    )
    assert [m["reasoning_effort"] for m in confirmed.json()["models"]] == ["high", "low"]


def test_unauthenticated_reasoning_routes(client):
    assert (
        client.post(
            "/api/ai/config/reasoning-options",
            json={"protocol": "openai_responses", "model_id": "gpt-6-luna"},
        ).status_code
        == 401
    )
    assert client.put("/api/ai/config/models/saved/reasoning", json={}).status_code == 401


@pytest.mark.parametrize(
    ("proto", "model"),
    [
        ("openai_compatible", "gpt-6-luna"),
        ("anthropic", "claude-opus-4-6"),
        ("gemini", "gemini-3.1-pro-preview"),
    ],
)
def test_native_protocol_receives_effort_without_losing_schema(db, gateway, proto, model):
    data = registry(gateway.server_port, proto, model)
    data["models"][0]["reasoning_effort"] = "high"
    ai_config.put_private(db, "ai_registry", data)
    profile = ai.profile_for(db, "text")
    schema = {"type": "object", "properties": {"answer": {"type": "integer"}}, "required": ["answer"]}
    result, _ = ai_provider.generate(
        profile, {"system_prompt": "Test", "examples": []}, {"output_schema": schema}, schema_mode=True
    )
    assert result == {"answer": 2}
    [body] = gateway.requests
    if proto == "anthropic":
        assert body["output_config"] == {
            "effort": "high",
            "format": {"type": "json_schema", "schema": schema},
        }
        assert body["thinking"] == {"type": "adaptive"}
    elif proto == "gemini":
        config = body["generationConfig"]
        # ProtoJSON accepts both field spellings. The locked Google SDK emits the proto name here.
        assert config["thinkingConfig"] in ({"thinking_level": "HIGH"}, {"thinkingLevel": "HIGH"})
        assert config["responseJsonSchema"] == schema
    else:
        assert (
            body["reasoning_effort"] == "high"
            and body["max_completion_tokens"] == profile["max_output_tokens"]
        )
        assert "max_tokens" not in body and body["response_format"]["json_schema"]["schema"] == schema


def test_responses_checks_effort_on_wire_and_stream(db, gateway):
    data = registry(gateway.server_port)
    data["models"][0]["reasoning_effort"] = "high"
    ai_config.put_private(db, "ai_registry", data)
    profile = ai.profile_for(db, "text")
    prompt = {"system_prompt": "Test", "examples": []}
    ai_provider.generate(profile, prompt, {}, probe="stream_close")
    assert gateway.requests[-1]["reasoning"] == {"effort": "high"}
    gateway.effort = "low"
    for probe in (None, "stream_close"):
        with pytest.raises(ai_provider.ProviderError, match="reasoning_effort_mismatch"):
            ai_provider.generate(profile, prompt, {}, probe=probe)


def test_capability_probe_is_independent_of_published_business_instructions(db, gateway, monkeypatch):
    data = registry(gateway.server_port)
    data["models"][0]["reasoning_effort"] = "high"
    ai_config.put_private(db, "ai_registry", data)
    profile = ai.profile_for(db, "text")
    prompt = {
        "system_prompt": "List document sections and never produce an 'ok' field.",
        "examples": [{"sections": ["Test chapter"]}],
    }
    job = ai.enqueue(
        db, kind="probe", role="text", prompt_group="capability_probe", payload={"probe": "text"}
    )
    assert job.prompt_snapshot["group"] == "capability_probe" and not job.prompt_snapshot["examples"]
    # The local server deliberately returns the normal business result; inspect the real SDK requests.
    with pytest.raises(ai_provider.ProviderError, match="invalid_output"):
        ai_provider.generate(profile, prompt, {}, probe="text")
    ai_provider.generate(profile, prompt, {"question": "1+1"})
    probe, business = gateway.requests
    assert probe["instructions"] == job.prompt_snapshot["system_prompt"]
    assert prompt["system_prompt"] not in probe["instructions"]
    assert "Test chapter" not in probe["instructions"]
    assert prompt["system_prompt"] in business["instructions"] and "Test chapter" in business["instructions"]
    assert probe["reasoning"] == business["reasoning"] == {"effort": "high"}
    monkeypatch.setattr(ai_provider, "PROBE_INSTRUCTION", "New diagnostic version")
    next_job = ai.enqueue(
        db, kind="probe", role="text", prompt_group="capability_probe", payload={"probe": "text"}
    )
    assert next_job.prompt_snapshot["version"] == job.prompt_snapshot["version"] + 1
    # Simulate old queued jobs executed after the diagnostic was revised, including legacy document prompts.
    for snapshot in (job.prompt_snapshot, next_job.prompt_snapshot, {**prompt, "group": "document_analysis"}):
        with pytest.raises(ai_provider.ProviderError, match="invalid_output"):
            ai_provider.generate(profile, snapshot, {}, probe="text")
    assert [b["instructions"] for b in gateway.requests[-3:]] == [
        job.prompt_snapshot["system_prompt"],
        "New diagnostic version",
        business["instructions"],
    ]


@pytest.mark.parametrize("model", ["o3", "o4-mini-2025-04-16"])
def test_chat_default_preserves_reasoning_model_output_limit(db, gateway, model):
    ai_config.put_private(db, "ai_registry", registry(gateway.server_port, "openai_compatible", model))
    profile = ai.profile_for(db, "text")
    ai_provider.generate(profile, {"system_prompt": "Test", "examples": []}, {})
    [request] = gateway.requests
    assert request["max_completion_tokens"] == profile["max_output_tokens"]
    assert "max_tokens" not in request and "reasoning_effort" not in request


def test_repeat_exhausted_probe_uses_new_budget_and_keeps_history(admin_client, db, monkeypatch):
    ai_config.put_private(db, "ai_registry", registry(12345))
    db.commit()
    attempts = []

    def generate(profile, prompt, unit, **kwargs):
        attempts.append(kwargs["probe"])
        if len(attempts) == 1:
            raise ai_provider.ProviderError("timeout")
        return {"ok": True}, {"tokens": 8}

    monkeypatch.setattr(ai_provider, "generate", generate)
    c = admin_client
    jid = c.post("/api/ai/probe", json={"models": ["saved"], "tests": ["text"]}).json()["job_ids"][0]
    base = f"/api/ai/jobs/{jid}"
    assert ai.run_next()
    original = c.get(base).json()
    assert original["status"] == "failed" and original["calls"] == original["max_calls"] == 1
    assert c.post(base + "/resume").status_code == 409
    path = base + "/repeat-probe"
    assert c.post(path, headers={"X-CSRF-Token": ""}).status_code == 403
    fresh = c.post(path).json()
    assert fresh["id"] != jid and fresh["status"] == "queued" and fresh["max_calls"] == 1
    assert ai.run_next()
    assert c.get(f"/api/ai/jobs/{fresh['id']}").json()["status"] == "completed"
    assert c.post(path).json()["id"] == fresh["id"]
    assert not ai.run_next()
    assert c.get(base).json()["runs"] == original["runs"]
    assert attempts == ["text", "text"]
