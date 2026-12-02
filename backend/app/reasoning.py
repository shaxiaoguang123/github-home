"""Documented effort choices for exact provider model IDs and their request parameters."""

from typing import Literal

Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]

_BASIC = ("low", "medium", "high")
_EXTENDED = (*_BASIC, "xhigh")
_FULL = (*_EXTENDED, "max")
_WITH_NONE = ("none", *_FULL)
_WITH_MINIMAL = ("minimal", *_BASIC)
_NONE_XHIGH = ("none", *_EXTENDED)

# Per-model tables: https://developers.openai.com/api/docs/models/
_OPENAI = {
    "gpt-6.2-astra": _FULL,
    "gpt-6.2-sol": _FULL,
    "gpt-6.1-sol": _FULL,
    "gpt-6.1-terra": _WITH_NONE,
    "gpt-6-astra": _FULL,
    "gpt-6-sol": _WITH_NONE,
    "gpt-6-luna": _WITH_NONE,
    "gpt-5.6": _WITH_NONE,
    "gpt-5.6-sol": _WITH_NONE,
    "gpt-5.6-terra": _WITH_NONE,
    "gpt-5.6-luna": _WITH_NONE,
    "gpt-5.5": _NONE_XHIGH,
    "gpt-5.5-2026-04-23": _NONE_XHIGH,
    "gpt-5.4": _NONE_XHIGH,
    "gpt-5.4-2026-03-05": _NONE_XHIGH,
    "gpt-5.4-mini": _NONE_XHIGH,
    "gpt-5.4-mini-2026-03-17": _NONE_XHIGH,
    "gpt-5.4-nano": _NONE_XHIGH,
    "gpt-5.4-nano-2026-03-17": _NONE_XHIGH,
    "gpt-5.2": _NONE_XHIGH,
    "gpt-5.2-2025-12-11": _NONE_XHIGH,
    "gpt-5.1": ("none", *_BASIC),
    "gpt-5.1-2025-11-13": ("none", *_BASIC),
    "gpt-5": _WITH_MINIMAL,
    "gpt-5-2025-08-07": _WITH_MINIMAL,
    "gpt-5-mini": _WITH_MINIMAL,
    "gpt-5-mini-2025-08-07": _WITH_MINIMAL,
    "gpt-5-nano": _WITH_MINIMAL,
    "gpt-5-nano-2025-08-07": _WITH_MINIMAL,
    "o3": _BASIC,
    "o3-2025-04-16": _BASIC,
    "o4-mini": _BASIC,
    "o4-mini-2025-04-16": _BASIC,
}

# https://platform.claude.com/docs/en/build-with-claude/effort
# https://platform.claude.com/docs/en/build-with-claude/thinking-troubleshooting
_CLAUDE = {
    "claude-opus-4-5": _BASIC,
    "claude-opus-4-5-20251101": _BASIC,
    "claude-opus-4-6": (*_BASIC, "max"),
    "claude-sonnet-4-6": (*_BASIC, "max"),
    "claude-opus-4-7": _FULL,
    "claude-opus-4-8": _FULL,
    "claude-opus-5": _FULL,
    "claude-sonnet-5": _FULL,
    "claude-opus-5-5": _FULL,
    "claude-sonnet-5-5": _FULL,
    "claude-haiku-5-5": _FULL,
    "claude-fable-5": _FULL,
    "claude-fable-5-1": _FULL,
    "claude-fable-5-2": _FULL,
    "claude-mythos-preview": (*_BASIC, "max"),
    "claude-mythos-5": _FULL,
    "claude-mythos-5-1": _FULL,
    "claude-mythos-5-2": _FULL,
}

# https://ai.google.dev/gemini-api/docs/thinking#thinking-levels
# Earlier generateContent models require a numeric thinkingBudget.
_GEMINI = {
    "gemini-3-pro-preview": ("low", "high"),
    "gemini-3-flash-preview": _WITH_MINIMAL,
    "gemini-3.1-pro-preview": _BASIC,
    "gemini-3.1-flash-lite": _WITH_MINIMAL,
    "gemini-3.1-flash-lite-image": ("minimal", "high"),
    "gemini-robotics-er-2-preview": _WITH_MINIMAL,
    "gemini-3.5-flash-lite": _WITH_MINIMAL,
    "gemini-3.6-flash": _WITH_MINIMAL,
    "gemini-3.8-flash": _BASIC,
    "gemini-4-carbon": _BASIC,
    "gemini-4-argon": _BASIC,
    "gemini-4-neon": _EXTENDED,
    "gemini-4-hydrogen": _EXTENDED,
}


def effort_levels(protocol: str, model_id: str) -> tuple[str, ...]:
    if protocol == "gemini":
        # Gemini's own model listing returns the resource name, e.g. models/gemini-3-flash-preview.
        return _GEMINI.get(model_id.removeprefix("models/"), ())
    if protocol == "anthropic":
        return _CLAUDE.get(model_id, ())
    if protocol in ("openai_responses", "openai_compatible"):
        if protocol == "openai_responses" and model_id == "gpt-5.3-codex":
            return _EXTENDED
        return _OPENAI.get(model_id, ())
    return ()


def wire_options(protocol: str, model_id: str, effort: str | None) -> dict:
    if effort is None:
        return {}
    if effort not in effort_levels(protocol, model_id):
        raise ValueError("当前模型与协议不支持所选推理强度")
    if protocol == "openai_responses":
        return {"reasoning": {"effort": effort}}
    if protocol == "openai_compatible":
        return {"reasoning_effort": effort}
    if protocol == "anthropic":
        # Opus 4.5 accepts effort independently and rejects adaptive thinking.
        if model_id in ("claude-opus-4-5", "claude-opus-4-5-20251101"):
            return {"output_config": {"effort": effort}}
        return {"thinking": {"type": "adaptive"}, "output_config": {"effort": effort}}
    return {"thinking_config": {"thinking_level": effort.upper()}}
