"""Only the external model/network boundary is replaced. Research uses real ACLs, SQLite and the worker."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app import ai, ai_config, ai_provider, research_sources
from app.ai_models import AIJob
from app.models import Content, LearningEvent, PracticeSession, ReviewCard, ReviewLog
from app.research_sources import checksum, official_source
from app.research_workflow import verify_batch


def post(c, path, data):
    r = c.post("/api" + path, json=data)
    assert r.is_success, (path, r.status_code, r.text)
    return r.json()


def brief(c):
    data = {"request_key": str(uuid4()), "question": "如何处理锁竞争？", "plan": ["写操作的窗口多长？"]}
    r = post(c, "/research", data)
    assert post(c, "/research", data)["id"] == r["id"]
    assert c.post("/api/research", json={**data, "question": "另一目标"}).status_code == 409
    return r


def fixture_model(db):
    config = {
        "providers": [
            {
                "id": "test",
                "name": "Fixture",
                "protocol": "openai_responses",
                "base_url": "http://127.0.0.1:9/v1",
                "credential_ref": "none",
            }
        ],
        "roles": {"text": "fixture"},
        "models": [{"id": "fixture", "model_id": "test", "provider_id": "test"}],
    }
    ai_config.put_private(db, "ai_registry", config)
    db.commit()


def source(c, rid, text="🪴 原创观测：写锁最多保持 32 ms。"):
    return post(c, f"/research/{rid}/sources/excerpt", {"title": "测量", "body": text})


def queue(c, rid, source_ids, **options):
    data = {"source_ids": source_ids, "max_calls": 4, **options}
    preview = post(c, f"/research/{rid}/preview", data)
    receipt = {**data, "approved_hash": preview["approved_hash"]}
    run = post(c, f"/research/{rid}/start", receipt)
    assert post(c, f"/research/{rid}/start", receipt)["job"]["id"] == run["job"]["id"]
    assert c.post(f"/api/research/{rid}/start", json={**receipt, "max_calls": 9}).status_code == 409
    return run["job"]["id"]


def extract(src):
    return {
        "findings": [
            {"statement": "观测到的上限是 32 ms。", "source_id": src["id"], "quote": "写锁最多保持 32 ms。"}
        ],
        "gaps": [],
    }


def synthesized():
    return {
        "sections": [
            {"title": "写入窗口", "interpretation": "在这次测量中，上限为 32 ms。", "finding_ids": ["F1.1"]}
        ],
        "gaps": [],
    }


def test_research_from_pinned_scope_to_report_and_replay(admin_client, db, monkeypatch):
    c = admin_client
    fixture_model(db)
    r = brief(c)
    rid = r["id"]
    base = f"/research/{rid}"
    src = source(c, rid)
    unrelated = source(c, rid, "不在授权范围的独立内容")
    assert unrelated["id"] != src["id"]
    scope = {"source_ids": [src["id"]], "max_calls": 4}
    preview = post(c, base + "/preview", scope)
    edited = c.patch(
        "/api" + base,
        json={
            "question": r["question"] + "（第二次）",
            "plan": r["plan"],
            "version": c.get("/api" + base).json()["version"],
        },
    )
    assert edited.is_success
    assert (
        c.post(
            "/api" + base + "/start", json={**scope, "approved_hash": preview["approved_hash"]}
        ).status_code
        == 409
    )
    jid = queue(c, rid, [src["id"]])
    seen = []

    def generate(_profile, _prompt, unit, **_kwargs):
        assert "不在授权范围" not in str(unit)
        seen.append(unit["stage"])
        return (extract(src) if unit["stage"] == "extract" else synthesized()), {
            "tokens": 18,
            "latency_ms": 4,
        }

    monkeypatch.setattr(ai_provider, "generate", generate)
    assert ai.run_next()
    assert ai.run_next()
    assert not ai.run_next()
    assert seen == ["extract", "synthesis"]
    rec = c.get("/api" + base).json()
    assert rec["status"] == "completed"
    finding = rec["report"]["findings"][0]
    assert src["body"][finding["start"] : finding["end"]] == finding["quote"]
    assert finding["digest"] == checksum(src["body"])
    assert db.get(AIJob, jid).progress_done == 2
    assert not db.scalar(select(func.count()).select_from(LearningEvent))
    for model in (PracticeSession, ReviewCard, ReviewLog):
        assert not db.scalar(select(func.count()).select_from(model))
    note = post(c, base + "/save", {"expected_version": rec["version"]})
    assert post(c, base + "/save", {"expected_version": rec["version"]}) == note
    assert (
        db.get(Content, note["id"]).status == "draft" and db.get(Content, note["id"]).visibility == "private"
    )
    assert c.get("/api/public/search", params={"q": "写入窗口"}).json()["items"] == []
    history = c.get("/api" + base + "/history").json()["items"]
    kinds = [e["kind"] for e in history]
    assert kinds.count("model.started") == 2 and kinds.count("step.completed") == 2
    assert "evidence.verified" in kinds and "report.saved" in kinds
    tail = c.get("/api" + base + "/history", params={"after": history[-3]["id"]}).json()["items"]
    assert [x["id"] for x in tail] == [x["id"] for x in history[-2:]]
    next_run = post(
        c,
        "/research",
        {
            "request_key": str(uuid4()),
            "question": "改变负载后如何？",
            "plan": ["测量尾延迟"],
            "parent_id": rid,
        },
    )
    next_sources = c.get(f"/api/research/{next_run['id']}").json()["sources"]
    assert [s["digest"] for s in next_sources] == [src["digest"]]
    assert (
        c.get(
            f"/api/research/{next_run['id']}/events", headers={"Last-Event-ID": str(history[0]["id"])}
        ).status_code
        == 409
    )


def test_offline_library_versions_backlinks_and_tombstones(admin_client, db):
    c = admin_client
    item = post(c, "/content", {"kind": "note", "title": "写锁试验", "body": "测试记录中的等待间隔。"})
    r = brief(c)
    rid = r["id"]
    picked = c.get("/api/research/library", params={"q": "写锁"}).json()["items"][0]
    payload = {k: picked[k] for k in ("object_id", "kind", "digest", "version_label", "offset")}
    src = post(c, f"/research/{rid}/sources/library", payload)
    assert post(c, f"/research/{rid}/sources/library", payload)["id"] == src["id"]
    assert c.patch(
        f"/api/content/{item['id']}", json={"title": "改名后的记录", "version": item["version"]}
    ).is_success
    assert c.post(f"/api/research/{rid}/sources/library", json=payload).status_code == 409
    version = c.get(f"/api/research/{rid}").json()["version"]
    note = post(c, f"/research/{rid}/notebook", {"version": version, "source_ids": [src["id"]]})
    assert post(c, f"/research/{rid}/notebook", {"version": version, "source_ids": [src["id"]]}) == note
    assert c.get(f"/api/research/{rid}").json()["status"] == "notebook"
    assert not db.scalar(select(func.count()).select_from(AIJob))
    outgoing = c.get(f"/api/research/links/{note['id']}").json()
    assert [(v["id"], v["direction"], v["title"]) for v in outgoing] == [(item["id"], "out", "改名后的记录")]
    assert c.get(f"/api/research/links/{item['id']}").json()[0]["id"] == note["id"]
    assert c.delete(f"/api/content/{item['id']}").is_success
    assert c.get(f"/api/research/links/{note['id']}").json()[0]["deleted"]
    assert (
        c.get("/api/research/library", params={"q": "等待间隔"}).json()["items"][0]["content_id"]
        == note["id"]
    )
    assert c.get(f"/api/research/{rid}").json()["sources"][0]["body"] == src["body"]


def test_invalid_citations_do_not_create_facts(admin_client, db, monkeypatch):
    c = admin_client
    fixture_model(db)
    rid = brief(c)["id"]
    src = source(c, rid)
    queue(c, rid, [src["id"]], max_calls=2)
    monkeypatch.setattr(
        ai_provider,
        "generate",
        lambda *a, **kw: (
            {
                "findings": [{"statement": "错误", "source_id": src["id"], "quote": "资料里根本没有这句话"}],
                "gaps": [],
            },
            {"tokens": 5},
        ),
    )
    while ai.run_next():
        pass
    run = c.get(f"/api/research/{rid}").json()
    assert run["status"] == "failed" and not run["report"]
    assert (
        c.post(f"/api/research/{rid}/partial", json={"expected_version": run["version"]}).status_code == 422
    )
    with pytest.raises(ValueError):
        verify_batch(
            {"subquestion": "Q", "sources": [{"id": 3, "text": "重复段落，重复段落"}]},
            {"findings": [{"statement": "一", "source_id": 3, "quote": "重复段落"}], "gaps": []},
            0,
        )


def test_failed_synthesis_keeps_only_verified_evidence(admin_client, db, monkeypatch):
    c = admin_client
    fixture_model(db)
    rid = brief(c)["id"]
    src = source(c, rid)
    jid = queue(c, rid, [src["id"]], max_calls=2)

    def no_synthesis(_profile, _prompt, unit, **_kw):
        if unit["stage"] == "extract":
            return extract(src), {"tokens": 2}
        raise ai_provider.ProviderError("timeout")

    monkeypatch.setattr(ai_provider, "generate", no_synthesis)
    while ai.run_next():
        pass
    r = c.get(f"/api/research/{rid}").json()
    partial = post(c, f"/research/{rid}/partial", {"expected_version": r["version"]})
    assert partial["status"] == "partial" and len(partial["report"]["findings"]) == 1
    assert c.post(f"/api/ai/jobs/{jid}/retry").status_code == 409


def test_official_and_scholarly_sources_are_explicit(admin_client, monkeypatch):
    c = admin_client
    r = brief(c)
    rid = r["id"]

    def stub(url, **kwargs):
        if "crossref.org" in url:
            assert kwargs["params"]["query.bibliographic"] == "public query"
            return b'{"message":{"items":[{"DOI":"10.1234/item","title":["Public title"],"published":{"date-parts":[[2026,3]]}}]}}'
        return (
            b"<html><title>Document</title><script>irrelevant-script</script><p>SQLite uses a log.</p></html>"
        )

    monkeypatch.setattr(research_sources, "fetch", stub)
    resp = c.post(
        f"/api/research/{rid}/discover",
        json={"provider": "official", "query": "SQLite", "url": "https://sqlite.org/wal.html"},
    )
    assert resp.status_code == 422
    official = post(
        c,
        f"/research/{rid}/discover",
        {
            "network_confirmed": True,
            "provider": "official",
            "query": "SQLite",
            "url": "https://sqlite.org/wal.html",
        },
    )["items"][0]
    assert "irrelevant-script" not in official["body"] and "uses a log" in official["body"]
    papers = post(
        c,
        f"/research/{rid}/discover",
        {"network_confirmed": True, "provider": "crossref", "query": "public query"},
    )["items"]
    assert papers[0]["locator"] == "https://doi.org/10.1234/item" and papers[0]["kind"] == "crossref"
    with pytest.raises(Exception) as err:
        official_source("https://example.org/manual", "example")
    assert err.value.status_code == 422


@pytest.mark.parametrize(
    "path",
    [
        "/api/research",
        "/api/research/1",
        "/api/research/library?q=private",
        "/api/research/1/events",
        "/api/research/1/history",
        "/api/research/links/1",
    ],
)
def test_research_private_read(client, path):
    assert client.get(path).status_code == 401
