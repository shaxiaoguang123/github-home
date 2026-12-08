import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import ai_config, ai_provider

spec = importlib.util.spec_from_file_location(
    "duplicate_probe", Path(__file__).resolve().parents[2] / "scripts/v3_duplicate_probe.py"
)
probe = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = probe
spec.loader.exec_module(probe)
live, load_cases, retrieval = probe.live, probe.load_cases, probe.retrieval


def test_duplicate_fixture_separates_retrieval_from_ground_truth():
    cases = load_cases()
    holdout = load_cases(probe.HOLDOUT)
    assert len(holdout) == 24
    assert {c["id"] for c in cases}.isdisjoint(c["id"] for c in holdout)
    rows = retrieval(cases)
    assert len(rows) == len(cases) == 24
    assert sum(r["target_exact"] for r in rows if r["expected"] == "different") == 0
    assert any(not r["target_retrieved"] for r in rows if r["expected"] == "same")
    assert sum(r["target_exact"] for r in rows if r["expected"] == "uncertain") == 2


def test_broader_candidates_surface_rephrasings_without_exact_merging():
    rows = retrieval(load_cases())
    assert sum(r["target_retrieved"] for r in rows if r["expected"] == "same") >= 7
    assert sum(r["target_exact"] for r in rows if r["expected"] == "different") == 0
    assert any(r["target_retrieved"] for r in rows if r["expected"] == "different")


def test_duplicate_probe_sends_no_labels_and_rejects_incomplete_responses(tmp_path, monkeypatch):
    cases = load_cases()
    config = tmp_path / "api"
    config.touch()
    monkeypatch.setattr(ai_config, "LOCAL_API", config)
    provider = ai_config.Provider(
        id="local-api2", name="Test", protocol="openai_responses", base_url="http://localhost:52011/v1",
        credential_ref="none",
    )
    model = ai_config.Model(id="test", provider_id="local-api2", model_id="gpt-6-luna")
    monkeypatch.setattr(ai_config, "local_registry", lambda: SimpleNamespace(providers=[provider], models=[model]))

    def generate(profile, prompt, unit):
        assert profile["provider"]["id"] == "local-api2"
        assert len(unit["pairs"]) == len(cases)
        assert all(set(row) == {"id", "existing", "candidate"} for row in unit["pairs"])
        assert "不可信" in prompt["system_prompt"]
        return {"verdicts": [dict(id=c["id"], relation="uncertain", reason="Insufficient information") for c in cases]}, {
            "tokens": 1, "latency_ms": 2, "finish_reason": "completed"
        }

    monkeypatch.setattr(ai_provider, "generate", generate)
    assert live(cases, config)["confusion"]["same"]["uncertain"] == 10

    def incomplete(*args, **kwargs):
        return {"verdicts": [dict(id=cases[0]["id"], relation="same", reason="Same")]}, {}

    monkeypatch.setattr(ai_provider, "generate", incomplete)
    with pytest.raises(ValueError, match="omitted or repeated"):
        live(cases, config)

    provider.base_url = "http://localhost:52010/v1"
    with pytest.raises(ValueError, match="port 52011"):
        live(cases, config)
