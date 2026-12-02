"""Credential-free portable model profiles. Secret lookup stays on the server."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from typing import Annotated, Literal
from urllib.parse import urlsplit

import yaml
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import ai_keys
from .config import ROOT
from .models import SiteSetting
from .reasoning import Effort, effort_levels

LOCAL_API = ROOT / ".api"
Role = Literal["text", "vision", "review", "answer", "project"]
ROLES = ("text", "vision", "review", "answer", "project")
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,80}$")]
Protocol = Literal["openai_compatible", "openai_responses", "anthropic", "gemini"]
CredentialRef = Annotated[
    str, Field(pattern=rf"^(local:api2?|none|env:[A-Z][A-Z0-9_]{{1,79}}_API_KEY|{ai_keys.KEY_REF})$")
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provider(Strict):
    id: ID
    name: str = Field(max_length=100)
    protocol: Protocol
    base_url: str = Field(max_length=512)
    credential_ref: CredentialRef
    enabled: bool = True

    @field_validator("base_url")
    @classmethod
    def valid_url(cls, url):
        p = urlsplit(url)
        local = p.hostname in ("localhost", "127.0.0.1", "::1")
        if (
            (p.scheme != "https" and not (local and p.scheme == "http"))
            or not p.hostname
            or p.username
            or p.password
            or p.query
            or p.fragment
            or any(c.isspace() for c in url)
        ):
            raise ValueError("需要无凭据的 HTTPS 服务地址；本机服务支持 HTTP")
        return url.rstrip("/")


class Model(Strict):
    id: ID
    provider_id: ID
    model_id: str = Field(min_length=1, max_length=160)
    capabilities: list[Literal["text", "json", "vision", "json_schema"]] = Field(
        default_factory=lambda: ["text"], max_length=4
    )
    context_limit: int = Field(default=128000, ge=512, le=2_000_000)
    max_output_tokens: int = Field(default=4096, ge=64, le=32768)
    # Omit the default so pre-existing snapshots, observation hashes and exports remain byte-compatible.
    reasoning_effort: Effort | None = Field(default=None, exclude_if=lambda level: level is None)

    def snapshot(self, provider: Provider) -> dict:
        return {**self.model_dump(), "provider": provider.model_dump()}


class Registry(Strict):
    schema_version: Literal[1] = 1
    providers: list[Provider] = Field(default_factory=list, max_length=100)
    models: list[Model] = Field(default_factory=list, max_length=300)
    roles: dict[Role, ID] = Field(default_factory=dict)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def read_private(db, key, default):
    row = db.get(SiteSetting, key)
    return row.value if row else default


def put_private(db, key, value):
    row = db.get(SiteSetting, key)
    if row:
        row.value = value
    else:
        db.add(SiteSetting(key=key, value=value))
    db.flush()


def current(db):
    return Registry.model_validate(read_private(db, "ai_registry", {}))


def local_data(ref="local:api"):
    if not LOCAL_API.is_file() or LOCAL_API.stat().st_size > 64000:
        raise ValueError("服务端项目根目录缺少可读取的 .api 配置")
    try:
        parts = re.split(r"(?im)^\s*#\s*api2\s*$", LOCAL_API.read_text(encoding="utf-8-sig"), maxsplit=1)
        if ref == "local:api2":
            if len(parts) != 2:
                return None, None
            cfg = tomllib.loads(parts[1])
            return cfg, {
                "base_url": cfg["base_url"],
                "wire_api": cfg.get("wire_api", "responses"),
                "experimental_bearer_token": cfg["api_key"],
            }
        d = tomllib.loads(parts[0])
        p = d["model_providers"][d["model_provider"]]
        if p.get("wire_api") not in ("responses", "chat"):
            raise ValueError
        return d, p
    except (KeyError, ValueError, TypeError, OSError):
        raise ValueError("本地 .api 格式无效") from None


def local_registry():
    d, p = local_data()
    proto = "openai_responses" if p["wire_api"] == "responses" else "openai_compatible"
    provider = Provider(
        id="local-api", name="本机 .api", protocol=proto, base_url=p["base_url"], credential_ref="local:api"
    )
    models = [Model(id="local-model", provider_id=provider.id, model_id=d["model"])]
    roles = dict.fromkeys(ROLES, models[0].id)
    if d.get("review_model") and d["review_model"] != d["model"]:
        models.append(Model(id="local-review", provider_id=provider.id, model_id=d["review_model"]))
        roles["review"] = "local-review"
    providers = [provider]
    second, endpoint = local_data("local:api2")
    if second is not None:
        if endpoint["wire_api"] not in ("chat", "responses"):
            raise ValueError("api2 协议无效")
        providers.append(
            Provider(
                id="local-api2",
                name="本机 api2",
                protocol="openai_responses" if endpoint["wire_api"] == "responses" else "openai_compatible",
                base_url=endpoint["base_url"],
                credential_ref="local:api2",
            )
        )
        models.append(Model(id="local-model2", provider_id="local-api2", model_id=second["model"]))
        roles = dict.fromkeys(ROLES, "local-model2")
    return Registry(providers=providers, models=models, roles=roles)


def credentials(p):
    ref = p["credential_ref"]
    if ref.startswith("key:"):
        return ai_keys.read_key(p), {}
    if ref in ("local:api", "local:api2"):
        _, private = local_data(ref)
        if (
            private is None
            or not isinstance(private.get("base_url"), str)
            or private["base_url"].rstrip("/") != p["base_url"].rstrip("/")
            or (
                {"responses": "openai_responses", "chat": "openai_compatible"}.get(private["wire_api"])
                != p["protocol"]
            )
        ):
            raise ValueError("本地凭据与服务地址不匹配")
        key = private.get("experimental_bearer_token")
        headers = {
            k: v
            for k, v in private.get("http_headers", {}).items()
            if k.lower() == "x-openai-actor-authorization"
        }
    elif ref == "none" and urlsplit(p["base_url"]).hostname in ("localhost", "127.0.0.1", "::1"):
        return "local-model", {}
    elif re.fullmatch(r"env:[A-Z][A-Z0-9_]{1,79}_API_KEY", ref):
        name = ref[4:]
        if os.getenv(name.removesuffix("_API_KEY") + "_BASE_URL", "").rstrip("/") != p["base_url"]:
            raise ValueError("请在服务端为此环境变量配置匹配的 *_BASE_URL")
        key, headers = os.getenv(name), {}
    else:
        raise ValueError("凭据引用不可用")
    if not key:
        raise ValueError("模型凭据未配置")
    return key, headers


def configured(p):
    try:
        credentials(p)
        return True
    except (ValueError, OSError, KeyError):
        return False


def parse_config(source, body):
    try:
        if source == "local":
            return local_registry(), []
        if source == "json":
            return Registry.model_validate_json(body), []
        # Exclude anchors, aliases and custom tags before constructing any YAML objects.
        for token in yaml.scan(body):
            if isinstance(token, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken, yaml.tokens.TagToken)):
                raise ValueError("不支持 YAML 别名、锚点或标签")
        data = yaml.safe_load(body)
        rows = data["model_list"]
        if not isinstance(rows, list) or not 0 < len(rows) <= 100:
            raise ValueError
        providers, models, ignored = {}, [], set(data) - {"model_list"}
        for row in rows:
            params = row["litellm_params"]
            ignored.update(set(row) - {"model_name", "litellm_params"})
            ignored.update(set(params) - {"model", "api_base", "base_url", "api_key"})
            family, model = params["model"].split("/", 1)
            protocol = {
                "openai": "openai_compatible",
                "responses": "openai_responses",
                "anthropic": "anthropic",
                "gemini": "gemini",
            }[family]
            url = params.get("api_base") or params.get("base_url")
            key = params.get("api_key", "")
            if not key.startswith("os.environ/"):
                raise ValueError
            ref = "env:" + key.removeprefix("os.environ/")
            pid = "provider-" + digest([url, protocol, ref])[:12]
            providers[pid] = Provider(
                id=pid, name=family, base_url=url, protocol=protocol, credential_ref=ref
            )
            models.append(Model(id=row["model_name"], provider_id=pid, model_id=model))
        return Registry(providers=list(providers.values()), models=models), sorted(ignored)
    except (ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError, RecursionError, OSError):
        # Validation exceptions can contain the raw input, including accidental keys.
        raise HTTPException(422, "配置无效。请检查字段、协议及凭据引用，不支持直接导入密钥。") from None


def merge_config(old, incoming, conflict):
    merged, changes = {}, {}
    for key in ("providers", "models"):
        base = {v.id: v for v in getattr(old, key)}
        seen = set()
        changes[key] = []
        for obj in getattr(incoming, key):
            if obj.id in seen:
                raise HTTPException(422, "配置文件内存在重复 ID")
            seen.add(obj.id)
            action = ("unchanged" if base[obj.id] == obj else conflict) if obj.id in base else "add"
            changes[key].append({"id": obj.id, "action": action})
            if action not in ("skip", "unchanged"):
                if key == "providers" and obj.credential_ref.startswith("key:"):
                    owner = next((p for p in old.providers if p.credential_ref == obj.credential_ref), None)
                    if owner and ai_keys.binding(owner.model_dump()) != ai_keys.binding(obj.model_dump()):
                        raise HTTPException(422, "本机凭据与服务不匹配。")
                    try:
                        ai_keys.read_key(obj.model_dump())
                    except FileNotFoundError:
                        pass  # Portable references are unconfigured on another host.
                    except (OSError, ValueError):
                        raise HTTPException(422, "本机凭据与服务不匹配，或无法读取。") from None
                base[obj.id] = obj
        merged[key] = list(base.values())
    roles = {
        **old.roles,
        **{k: v for k, v in incoming.roles.items() if conflict == "update" or k not in old.roles},
    }
    try:
        result = Registry(**merged, roles=roles)
    except ValidationError:
        raise HTTPException(422, "配置数量超限") from None
    protocols = {p.id: p.protocol for p in result.providers}
    if not {m.provider_id for m in result.models} <= protocols.keys() or not set(roles.values()) <= {
        m.id for m in result.models
    }:
        raise HTTPException(422, "绑定的服务商或模型不存在")
    for model in result.models:
        if model.reasoning_effort is not None and model.reasoning_effort not in effort_levels(
            protocols[model.provider_id], model.model_id
        ):
            raise HTTPException(422, "该模型没有列出所选推理强度，请选择可用档位或使用服务默认。")
    return result, changes
