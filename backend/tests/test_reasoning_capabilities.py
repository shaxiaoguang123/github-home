import pytest

from app.reasoning import effort_levels, wire_options


def test_catalog_is_model_and_protocol_specific():
    assert effort_levels("openai_responses", "gpt-6-luna") == (
        "none",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    )
    assert effort_levels("gemini", "models/gemini-3-pro-preview") == ("low", "high")
    assert effort_levels("gemini", "gemini-3-flash-preview") == ("minimal", "low", "medium", "high")
    assert effort_levels("anthropic", "claude-opus-4-6") == ("low", "medium", "high", "max")
    assert effort_levels("openai_responses", "my-gpt-6-luna") == ()
    assert effort_levels("openai_responses", "claude-opus-4-6") == ()
    assert effort_levels("gemini", "gemini-2.5-flash") == ()
    assert wire_options("openai_responses", "my-custom-model", None) == {}
    with pytest.raises(ValueError):
        wire_options("openai_responses", "gpt-6-luna", "minimal")
    with pytest.raises(ValueError):
        wire_options("gemini", "models/gemini-3-pro-preview", "medium")


def test_default_is_distinct_from_explicit_none():
    assert wire_options("openai_responses", "gpt-6-luna", None) == {}
    assert wire_options("openai_responses", "gpt-6-luna", "none") == {"reasoning": {"effort": "none"}}
    assert wire_options("openai_compatible", "gpt-5", "minimal") == {"reasoning_effort": "minimal"}
    assert wire_options("anthropic", "claude-opus-4-5-20251101", "high") == {
        "output_config": {"effort": "high"}
    }
    assert wire_options("anthropic", "claude-opus-4-6", "max") == {
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "max"},
    }
    assert wire_options("gemini", "models/gemini-3.1-pro-preview", "medium") == {
        "thinking_config": {"thinking_level": "MEDIUM"},
    }
