import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import ai, ai_config, ai_provider
from app.db import SessionLocal


@pytest.fixture
def endpoint():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.server.requests.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for seq, delta in enumerate(self.server.deltas):
                item = {
                    "type": "response.output_text.delta",
                    "item_id": "msg",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": delta,
                    "sequence_number": seq,
                    "logprobs": [],
                }
                self.wfile.write(f"event: response.output_text.delta\ndata: {json.dumps(item)}\n\n".encode())
                self.wfile.flush()
            if self.server.wait_for_close:
                self.connection.settimeout(3)
                if self.connection.recv(1) == b"":
                    self.server.closed.set()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.requests, httpd.closed = [], threading.Event()
    httpd.deltas, httpd.wait_for_close = [" ", "synthetic-first-delta"], True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        thread.join()
        httpd.server_close()


def registry(endpoint):
    protocols = {
        "responses": "openai_responses",
        "chat": "openai_compatible",
        "claude": "anthropic",
        "gem": "gemini",
    }
    return {
        "providers": [
            {
                "id": id,
                "name": id,
                "protocol": proto,
                "base_url": f"http://127.0.0.1:{endpoint.server_port}",
                "credential_ref": "none",
            }
            for id, proto in protocols.items()
        ],
        "models": [{"id": id, "provider_id": id, "model_id": "fixture"} for id in protocols],
    }


def test_stream_probe_uses_one_request_and_closes_without_reading_the_remainder(
    admin_client, endpoint, monkeypatch
):
    data = registry(endpoint)
    monkeypatch.delenv("STREAM_FIXTURE_UNUSED_API_KEY", raising=False)
    for provider in data["providers"]:
        if provider["protocol"] != "openai_responses":
            provider["credential_ref"] = "env:STREAM_FIXTURE_UNUSED_API_KEY"
    with SessionLocal() as db:
        ai_config.put_private(db, "ai_registry", data)
        db.commit()
    response = admin_client.post(
        "/api/ai/probe", json={"models": ["chat", "claude", "gem", "responses"], "tests": ["stream_close"]}
    )
    assert response.status_code == 200, response.text
    batch = response.json()
    assert [r["model_id"] for r in batch["skipped"]] == ["chat", "claude", "gem"]
    assert all(r["status"] == "not_applicable" for r in batch["skipped"])
    assert len(batch["job_ids"]) == 1 and ai.run_next() and not ai.run_next()
    job = admin_client.get(f"/api/ai/jobs/{batch['job_ids'][0]}").json()
    assert job["status"] == "completed" and job["calls"] == 1 and job["tokens"] is None
    assert endpoint.closed.wait(2)
    [sent] = endpoint.requests
    assert (
        sent["stream"] is True and sent["store"] is False and sent["input"] == ai_provider.STREAM_PROBE_INPUT
    )
    assert "instructions" not in sent and sent["max_output_tokens"] <= 256
    result = job["results"][0]
    assert result["client_stream_closed"] is True and 0 <= result["first_delta_ms"] <= job["latency_ms"]
    observations = admin_client.get("/api/ai/config").json()["observations"]
    record = next(iter(observations.values()))["stream_close"]
    assert record == {"status": "supported", "job_id": job["id"], **result}
    assert "synthetic-first-delta" not in json.dumps([job, record])
    old_key = next(iter(observations))
    assert admin_client.get("/api/ai/config").json()["active_profiles"]["responses"] == old_key
    changed = registry(endpoint)
    changed["models"][0]["model_id"] = "different-model"
    with SessionLocal() as db:
        ai_config.put_private(db, "ai_registry", changed)
        db.commit()
    config = admin_client.get("/api/ai/config").json()
    assert config["active_profiles"]["responses"] != old_key and old_key in config["observations"]


@pytest.mark.parametrize("hold, expected", [(False, "stream_no_text_delta"), (True, "timeout")])
def test_empty_or_stalled_stream_remains_unconfirmed(admin_client, endpoint, monkeypatch, hold, expected):
    endpoint.deltas, endpoint.wait_for_close = [" "], hold
    if hold:
        monkeypatch.setattr(ai_provider, "STREAM_PROBE_TIMEOUT", 0.3)
    with SessionLocal() as db:
        ai_config.put_private(db, "ai_registry", registry(endpoint))
        db.commit()
    [jid] = admin_client.post(
        "/api/ai/probe", json={"models": ["responses"], "tests": ["stream_close"]}
    ).json()["job_ids"]
    assert ai.run_next()
    job = admin_client.get(f"/api/ai/jobs/{jid}").json()
    assert (job["status"], job["error_code"], job["calls"]) == ("failed", expected, 1)
    assert not job["results"]
    assert (
        next(iter(admin_client.get("/api/ai/config").json()["observations"].values()))["stream_close"][
            "status"
        ]
        == "unknown"
    )
