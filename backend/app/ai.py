"""Private configuration, prompt publication and a single checkpointed model worker."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from filelock import FileLock, Timeout
from pydantic import AfterValidator, Field, SecretStr, ValidationError, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import ai_config as cfg
from . import ai_keys, ai_provider, evaluation
from . import ai_prompts as prompts
from .ai_config import ID, Strict
from .ai_models import AIJob, PromptVersion
from .auth import require_admin
from .config import DATA_DIR
from .db import SessionLocal, get_db
from .models import utcnow
from .reasoning import effort_levels

router = APIRouter(prefix="/api/ai", dependencies=[Depends(require_admin)], tags=["AI"])
router.include_router(evaluation.router)
_process = None


def profile_for(db, role, model_id=None):
    conf = cfg.current(db)
    pick = model_id or conf.roles.get(role)
    model = next((m for m in conf.models if m.id == pick), None)
    if not model:
        raise HTTPException(422, f"请先在 AI 模型中绑定 {role} 角色")
    provider = next((p for p in conf.providers if p.id == model.provider_id), None)
    if not provider or not provider.enabled or not cfg.configured(provider.model_dump()):
        raise HTTPException(422, "模型服务未启用或服务端凭据未配置")
    return model.snapshot(provider)


def enqueue(
    db,
    *,
    kind,
    role,
    prompt_group,
    payload,
    model_id=None,
    units=None,
    max_calls=None,
    token_budget=None,
    import_unlimited=False,
    prompt_version_id=None,
):
    profile = profile_for(db, role, model_id)
    if kind == "probe" and prompt_group == "capability_probe":
        # Fixed diagnostics must not change when an owner publishes new business prompts.
        version = db.scalar(
            select(PromptVersion)
            .where(PromptVersion.group_name == prompt_group)
            .order_by(PromptVersion.version.desc())
            .limit(1)
        )
        if version is None or version.system_prompt != ai_provider.PROBE_INSTRUCTION:
            version = PromptVersion(
                group_name=prompt_group,
                version=1 if version is None else version.version + 1,
                system_prompt=ai_provider.PROBE_INSTRUCTION,
                examples=[],
            )
            db.add(version)
            db.flush()
    else:
        active = prompts.active_ids(db)
        version = db.get(PromptVersion, prompt_version_id or active.get(prompt_group))
        if not version or version.group_name != prompt_group:
            raise HTTPException(422, "Prompt 版本与任务不匹配")
    units = [payload] if units is None else units
    if (
        not 0 < len(units) <= 1000
        or len(json.dumps([payload, units], ensure_ascii=False).encode()) > 12_000_000
    ):
        raise HTTPException(422, "任务输入过大，请分批处理")
    # Zero on both counters means no cumulative cap. Explicit limits from older clients still apply.
    if import_unlimited or (kind in {"extract", "import_audit", "inspect"} and token_budget is None):
        max_calls = token_budget = 0
    else:
        max_calls = max_calls if max_calls is not None else len(units) * 2
        token_budget = (
            token_budget
            if token_budget is not None
            else min(20_000_000, max_calls * profile["context_limit"])
        )
        if not 1 <= max_calls <= 2000 or not 1 <= token_budget <= 20_000_000:
            raise HTTPException(422, "调用或 Token 预算超出范围")
    job = AIJob(
        kind=kind,
        role=role,
        status="queued",
        payload=payload,
        units=units,
        progress_total=len(units),
        model_snapshot=profile,
        prompt_version_id=version.id,
        prompt_snapshot=prompts.snapshot(version),
        max_calls=max_calls,
        token_budget=token_budget,
    )
    db.add(job)
    db.flush()
    return job


class ImportRequest(Strict):
    source: Literal["json", "yaml", "local"] = "json"
    text: str = Field(default="", max_length=256000)
    conflict: Literal["update", "skip"] = "skip"
    preview_hash: str = Field(default="", max_length=64)


def config_preview(db, req):
    incoming, ignored = cfg.parse_config(req.source, req.text)
    current = cfg.current(db)
    result, changes = cfg.merge_config(current, incoming, req.conflict)
    config = result.model_dump()
    stamp = cfg.digest([current.model_dump(), config, req.conflict, changes])
    return {
        "config": config,
        "changes": changes,
        "ignored_fields": ignored,
        "preview_hash": stamp,
        "configured": {p.id: cfg.configured(p.model_dump()) for p in result.providers},
    }


@router.get("/config")
def config(db: Session = Depends(get_db)):
    conf = cfg.current(db)
    providers = {p.id: p for p in conf.providers}
    return {
        **conf.model_dump(),
        "active_profiles": {
            m.id: cfg.digest(m.snapshot(providers[m.provider_id]))
            for m in conf.models
            if m.provider_id in providers
        },
        "reasoning_options": {
            m.id: effort_levels(providers[m.provider_id].protocol, m.model_id)
            for m in conf.models
            if m.provider_id in providers
        },
        "configured": {p.id: cfg.configured(p.model_dump()) for p in conf.providers},
        "observations": cfg.read_private(db, "ai_probes", {}),
    }


@router.get("/config/export")
def export_config(db: Session = Depends(get_db)):
    return cfg.current(db).model_dump()


class SensitiveRequest(Strict):
    @model_validator(mode="wrap")
    @classmethod
    def avoid_echoing_credentials(cls, value, handler):
        try:
            return handler(value)
        except ValidationError:
            # FastAPI validation errors include raw input, which could contain a pasted key.
            raise HTTPException(422, "服务配置无效，请检查接口地址、协议和密钥设置。") from None


class ReasoningQuery(SensitiveRequest):
    protocol: cfg.Protocol
    model_id: str = Field(min_length=1, max_length=160)


@router.post("/config/reasoning-options")
def reasoning_options(req: ReasoningQuery):
    return {"levels": effort_levels(req.protocol, req.model_id)}


class ReasoningUpdate(SensitiveRequest):
    reasoning_effort: cfg.Effort | None
    expected_profile: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.put("/config/models/{model_id}/reasoning")
def update_reasoning(model_id: ID, req: ReasoningUpdate, db: Session = Depends(get_db)):
    registry = cfg.current(db)
    model = next((m for m in registry.models if m.id == model_id), None)
    if model is None:
        raise HTTPException(404, "模型不存在")
    provider = next(p for p in registry.providers if p.id == model.provider_id)
    if cfg.digest(model.snapshot(provider)) != req.expected_profile:
        raise HTTPException(409, "模型配置已变化，请刷新后重新设置。")
    incoming = cfg.Registry(models=[model.model_copy(update={"reasoning_effort": req.reasoning_effort})])
    updated, _ = cfg.merge_config(registry, incoming, "update")
    cfg.put_private(db, "ai_registry", updated.model_dump())
    db.commit()
    return config(db)


def valid_secret(secret: SecretStr):
    if not ai_keys.valid_key(secret.get_secret_value()):
        raise ValueError("密钥无效")
    return secret


KeyInput = Annotated[SecretStr, AfterValidator(valid_secret)]


class DraftProvider(cfg.Provider):
    credential_ref: Literal["direct"] | cfg.CredentialRef


class DiscoverRequest(SensitiveRequest):
    provider: DraftProvider
    api_key: KeyInput | None = None

    @model_validator(mode="after")
    def validate_source(self):
        if (self.provider.credential_ref == "direct") != (self.api_key is not None):
            raise HTTPException(422, "直接填写时需要 API Key，其他凭据方式无需填写。")
        return self


def check_key_fields(secret, *fields):
    # A pasted key in a URL, display name or model ID would otherwise be exported and logged as metadata.
    if any(ai_keys.in_metadata(secret, value) for value in fields):
        raise HTTPException(422, "请只在 API Key 输入框填写密钥。")


@router.post("/config/discover")
def discover_models(req: DiscoverRequest, db: Session = Depends(get_db)) -> dict[str, list[str]]:
    if not req.provider.enabled:
        raise HTTPException(422, "此服务已停用。")
    provider = req.provider.model_dump()
    if provider["credential_ref"].startswith("key:"):
        saved = next((p for p in cfg.current(db).providers if p.id == req.provider.id), None)
        if not saved or not saved.enabled or saved.model_dump() != provider:
            raise HTTPException(409, "服务连接已变化，请刷新后重试。")
    secret = req.api_key.get_secret_value() if req.api_key is not None else None
    if secret is not None:
        check_key_fields(secret, provider["id"], provider["name"], provider["base_url"])
    try:
        catalog, _ = ai_provider.generate(
            {"provider": provider}, {}, {}, probe="list", timeout=12, catalog_key=secret
        )
    except ai_provider.ProviderError as exc:
        if exc.code == "credential_unavailable":
            raise HTTPException(422, "服务端凭据不可用，请核对凭据引用及对应的服务地址。") from None
        detail = {
            "http_401": "服务商拒绝了凭据，请检查服务端密钥。",
            "http_403": "此凭据没有访问模型目录的权限，可以手动填写模型 ID。",
            "http_404": "未找到模型目录，请检查接口地址，或手动填写模型 ID。",
            "http_405": "服务商不支持读取模型目录，可以手动填写模型 ID。",
            "rate_limited": "服务商请求过于频繁，请稍后重试。",
            "timeout": "获取模型目录超时，请检查连接后重试。",
        }.get(exc.code, "未能获取模型目录，请检查连接，或手动填写模型 ID。")
        raise HTTPException(502, detail) from None
    return catalog


class DirectModelRequest(SensitiveRequest):
    provider: DraftProvider
    api_key: KeyInput
    model: cfg.Model


def save_secret(db, registry, provider, secret, model=None):
    try:
        with ai_keys.new_key(provider.model_dump(), secret) as ref:
            saved_provider = cfg.Provider.model_validate({**provider.model_dump(), "credential_ref": ref})
            incoming = cfg.Registry(providers=[saved_provider], models=[model] if model else [])
            merged, _ = cfg.merge_config(registry, incoming, "update")
            cfg.put_private(db, "ai_registry", merged.model_dump())
            db.commit()
    except (ValueError, OSError):
        raise HTTPException(503, "无法保存本机密钥，请检查工作区密钥目录权限。") from None
    return config(db)


@router.post("/config/models")
def add_direct_model(req: DirectModelRequest, db: Session = Depends(get_db)):
    provider, model = req.provider, req.model
    if provider.credential_ref != "direct" or model.provider_id != provider.id or not provider.enabled:
        raise HTTPException(422, "请核对服务及模型的连接设置。")
    secret = req.api_key.get_secret_value()
    check_key_fields(secret, provider.name, provider.base_url, provider.id, model.id, model.model_id)
    registry = cfg.current(db)
    old = next((p for p in registry.providers if p.id == provider.id), None)
    duplicate = next(
        (
            m
            for m in registry.models
            if m.id == model.id or (m.provider_id, m.model_id) == (provider.id, model.model_id)
        ),
        None,
    )
    if old:
        # A retry after a lost success response is read-only; IDs never authorize replacement.
        if (
            duplicate == model
            and old.credential_ref.startswith("key:")
            and old.model_dump(exclude={"credential_ref"}) == provider.model_dump(exclude={"credential_ref"})
            and cfg.configured(old.model_dump())
            and secrets.compare_digest(cfg.credentials(old.model_dump())[0], secret)
        ):
            return config(db)
        raise HTTPException(409, "服务 ID 已存在，请选择已有服务或重新添加。")
    if duplicate:
        raise HTTPException(409, "模型已存在，请刷新模型列表。")
    return save_secret(db, registry, provider, secret, model)


class KeyUpdate(SensitiveRequest):
    expected_ref: str = Field(pattern=rf"^{ai_keys.KEY_REF}$")
    api_key: KeyInput


@router.put("/config/providers/{provider_id}/key")
def update_direct_key(provider_id: str, req: KeyUpdate, db: Session = Depends(get_db)):
    registry = cfg.current(db)
    old = next((p for p in registry.providers if p.id == provider_id), None)
    if old is None:
        raise HTTPException(404, "服务不存在。")
    if old.credential_ref != req.expected_ref:
        raise HTTPException(409, "密钥设置已变化，请刷新后重试。")
    secret = req.api_key.get_secret_value()
    check_key_fields(
        secret,
        old.name,
        old.base_url,
        old.id,
        *(m.model_id for m in registry.models if m.provider_id == old.id),
    )
    return save_secret(db, registry, old, secret)


@router.post("/config/preview")
def preview(req: ImportRequest, db: Session = Depends(get_db)):
    return config_preview(db, req)


@router.post("/config/confirm")
def confirm(req: ImportRequest, db: Session = Depends(get_db)):
    data = config_preview(db, req)
    if data["preview_hash"] != req.preview_hash:
        raise HTTPException(409, "配置已变化，请重新预览")
    cfg.put_private(db, "ai_registry", data["config"])
    db.commit()
    return config(db)


class RolesIn(Strict):
    roles: dict[cfg.Role, ID]


@router.put("/config/roles")
def role_bindings(req: RolesIn, db: Session = Depends(get_db)):
    conf = cfg.current(db)
    if not set(req.roles.values()) <= {m.id for m in conf.models}:
        raise HTTPException(422, "绑定的模型不存在")
    cfg.put_private(db, "ai_registry", conf.model_copy(update={"roles": req.roles}).model_dump())
    db.commit()
    return config(db)


def job_out(job, detail=False):
    data = {
        "id": job.id,
        "kind": job.kind,
        "status": job.status,
        "role": job.role,
        "model_id": job.model_snapshot["id"],
        "model": job.model_snapshot["model_id"],
        "prompt_group": job.prompt_snapshot["group"],
        "prompt_version": job.prompt_snapshot["version"],
        "prompt_version_id": job.prompt_version_id,
        "progress_done": job.progress_done,
        "progress_total": job.progress_total,
        "error_code": job.error_code,
        "calls": len(job.runs),
        "max_calls": job.max_calls,
        "token_budget": job.token_budget,
        "tokens": sum(x.get("tokens") or 0 for x in job.runs if x.get("tokens") is not None)
        if any(x.get("tokens") is not None for x in job.runs)
        else None,
        "latency_ms": sum(x.get("latency_ms") or 0 for x in job.runs),
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }
    if detail and job.kind == "evaluation":
        expected = job.payload.get("expected") or []
        data["evaluation_samples"] = [
            {"inputs": unit, "expected": expected[i] if i < len(expected) else None}
            for i, unit in enumerate(job.units)
        ]
    if detail:
        data.update(
            results=job.results,
            runs=job.runs,
            model_snapshot=job.model_snapshot,
            prompt_snapshot=job.prompt_snapshot,
            input_hash=cfg.digest([job.payload, job.units]),
        )
    return data


@router.get("/jobs")
def jobs(db: Session = Depends(get_db), limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
    from sqlalchemy.orm import defer

    # Counts are derived from durable checkpoints; heavyweight source payloads remain deferred.
    rows = db.scalars(
        select(AIJob)
        .options(defer(AIJob.payload), defer(AIJob.units), defer(AIJob.results))
        .order_by(AIJob.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return {"items": [job_out(j) for j in rows]}


def require_job(db, id):
    j = db.get(AIJob, id)
    if j is None:
        raise HTTPException(404, "任务不存在")
    return j


@router.get("/jobs/{id}")
def job_detail(id: int, db: Session = Depends(get_db)):
    return job_out(require_job(db, id), True)


def queue_probe(db, model, mode, *, repeat_of=None):
    payload = {"probe": mode}
    if repeat_of is not None:
        payload["repeat_of"] = repeat_of
    return enqueue(
        db,
        kind="probe",
        role="text",
        prompt_group="capability_probe",
        model_id=model,
        payload=payload,
        max_calls=1,
    )


@router.post("/jobs/{id}/repeat-probe")
def repeat_probe(id: int, db: Session = Depends(get_db)):
    old = require_job(db, id)
    if old.kind != "probe" or old.status not in {"failed", "budget_exceeded", "paused", "interrupted"}:
        raise HTTPException(409, "仅可重新发起已停止的能力检测")
    # Each attempt has its own budget. Replaying the same button must not bill twice.
    previous = db.scalar(
        select(AIJob).where(AIJob.kind == "probe", AIJob.payload["repeat_of"].as_integer() == id)
    )
    if previous is not None:
        return job_out(previous)
    model = old.model_snapshot["id"]
    mode = old.payload["probe"]
    if (
        mode == "stream_close"
        and profile_for(db, "text", model)["provider"]["protocol"] != "openai_responses"
    ):
        raise HTTPException(422, "当前模型协议不支持流式首段检测")
    job = queue_probe(db, model, mode, repeat_of=id)
    db.commit()
    return job_out(job)


@router.post("/jobs/{id}/{action}")
def control(
    id: int,
    action: Literal["pause", "cancel", "resume", "retry", "resume_import"],
    db: Session = Depends(get_db),
):
    j = require_job(db, id)
    if j.kind == "probe" and action in ("retry", "resume") and len(j.runs) >= j.max_calls:
        raise HTTPException(409, "本次检测已用完调用次数，请重新检测")
    if j.kind == "research" and action in ("retry", "resume"):
        from .research import legacy_enabled

        if not legacy_enabled():
            raise HTTPException(410, "研究工作台已归档")
        from .research_models import ResearchRun

        r = db.get(ResearchRun, j.payload["run_id"])
        if r.report:
            raise HTTPException(409, "研究结果已固定，请新建追研")
    changes = {}
    if action == "resume_import":
        if j.kind not in ("extract", "import_audit"):
            raise HTTPException(409, "仅适用于已达到旧限额的导入")
        allowed, target = ["budget_exceeded"], "queued"
        changes = dict(max_calls=0, token_budget=0)
    elif action in ("pause", "cancel"):
        allowed = ["queued", "running", "paused", "interrupted", "failed"]
        target = "paused" if action == "pause" else "cancelled"
    else:
        allowed, target = ["failed", "paused", "interrupted"], "queued"
    if not db.execute(
        update(AIJob)
        .where(AIJob.id == id, AIJob.status.in_(allowed))
        .values(status=target, error_code="", **changes)
    ).rowcount:
        raise HTTPException(409, "任务状态已变化")
    research_event(db, j, "run." + target)
    db.commit()
    db.refresh(j)
    return job_out(j)


class Probe(Strict):
    models: list[ID] = Field(min_length=1, max_length=16)
    tests: list[Literal["list", "text", "json", "json_schema", "vision", "stream_close"]] = Field(
        min_length=1, max_length=6
    )


@router.post("/probe")
def probe(req: Probe, db: Session = Depends(get_db)):
    conf = cfg.current(db)
    other_protocols = {p.id for p in conf.providers if p.protocol != "openai_responses"}
    ineligible = {m.id for m in conf.models if m.provider_id in other_protocols}
    ids, skipped = [], []
    for model in dict.fromkeys(req.models):
        for mode in dict.fromkeys(req.tests):
            if mode == "stream_close" and model in ineligible:
                skipped.append({"model_id": model, "test": mode, "status": "not_applicable"})
                continue
            j = queue_probe(db, model, mode)
            ids.append(j.id)
    db.commit()
    return {"job_ids": ids, "skipped": skipped}


class PromptIn(Strict):
    system_prompt: str = Field(min_length=1, max_length=18000)
    examples: list[dict] = Field(default_factory=list, max_length=20)


@router.get("/prompts")
def all_prompts(db: Session = Depends(get_db)):
    active = prompts.active_ids(db)
    db.commit()
    return {"active": active, "groups": list(prompts.PROMPTS)}


@router.get("/prompts/{group}")
def versions(group: str, db: Session = Depends(get_db)):
    ids = prompts.active_ids(db)
    if group not in ids:
        raise HTTPException(404, "模板不存在")
    db.commit()
    return {
        "active_id": ids[group],
        "versions": [
            prompts.snapshot(v)
            for v in db.scalars(
                select(PromptVersion)
                .where(PromptVersion.group_name == group)
                .order_by(PromptVersion.version.desc())
            )
        ],
    }


@router.post("/prompts/{group}")
def new_version(group: str, req: PromptIn, db: Session = Depends(get_db)):
    if group not in prompts.PROMPTS or len(json.dumps(req.examples).encode()) > 64000:
        raise HTTPException(422, "模板或示例无效")
    v = prompts.save_version(db, group, req.system_prompt, req.examples)
    db.commit()
    return prompts.snapshot(v)


@router.post("/prompts/{group}/publish/{id}")
def publish(group: str, id: int, db: Session = Depends(get_db)):
    active = prompts.active_ids(db)
    v = db.get(PromptVersion, id)
    if not v or v.group_name != group:
        raise HTTPException(404, "版本不存在")
    cfg.put_private(db, "ai_prompt_active", {**active, group: id})
    db.commit()
    return prompts.snapshot(v)


class Sample(Strict):
    inputs: dict
    expected: dict = Field(min_length=1)


class EvalIn(Strict):
    versions: list[int] = Field(min_length=1, max_length=4)
    models: list[ID] = Field(min_length=1, max_length=4)
    samples: list[Sample] = Field(min_length=1, max_length=20)


@router.post("/evaluation")
def evaluate(req: EvalIn, db: Session = Depends(get_db)):
    if (
        len(req.models) * len(req.versions) * len(req.samples) > 60
        or len(req.model_dump_json()) > evaluation.MAX_EVALUATION_CHARS
    ):
        raise HTTPException(422, "评估最多允许 60 次请求，请减少组合")
    ids = []
    for vid in dict.fromkeys(req.versions):
        v = db.get(PromptVersion, vid)
        if not v:
            raise HTTPException(422, "Prompt 版本无效")
        for model in dict.fromkeys(req.models):
            job = enqueue(
                db,
                kind="evaluation",
                role="text",
                prompt_group=v.group_name,
                prompt_version_id=v.id,
                model_id=model,
                payload={"expected": [s.expected for s in req.samples]},
                units=[s.inputs for s in req.samples],
                max_calls=len(req.samples),
            )
            ids.append(job.id)
    db.commit()
    return {"job_ids": ids}


def probe_record(db, job, status, result=None):
    key = cfg.digest(job.model_snapshot)
    results = cfg.read_private(db, "ai_probes", {})
    mode = job.payload["probe"]
    observation = {"status": status, "job_id": job.id}
    if mode == "stream_close" and result is not None:
        observation.update(
            first_delta_ms=result["first_delta_ms"], client_stream_closed=result["client_stream_closed"]
        )
    cfg.put_private(
        db,
        "ai_probes",
        {
            **results,
            key: {
                **results.get(key, {}),
                "id": job.model_snapshot["id"],
                mode: observation,
            },
        },
    )


def business_input(db, job, index):
    if job.kind in ("probe", "evaluation"):
        return job.units[index]
    from . import ai_business

    prepare = getattr(ai_business, "prepare_unit", None)
    return prepare(db, job, index) if prepare else job.units[index]


def research_event(db, job, kind, **details):
    if job.kind == "research":
        from .research import job_event

        job_event(db, job, kind, **details)


@contextmanager
def heartbeat(jid, attempt):
    stop = Event()

    def renew():
        while not stop.wait(20):
            with SessionLocal() as db:
                alive = db.execute(
                    update(AIJob)
                    .where(AIJob.id == jid, AIJob.attempt == attempt, AIJob.status == "running")
                    .values(updated_at=utcnow())
                ).rowcount
                db.commit()
                if not alive:
                    return

    thread = Thread(target=renew, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def recover_expired(db):
    # A request may already have been billed. Keep its reservation until explicit resume.
    stale = utcnow() - timedelta(minutes=3)
    ids = list(db.scalars(select(AIJob.id).where(AIJob.status == "running", AIJob.updated_at < stale)))
    if ids:
        db.execute(
            update(AIJob)
            .where(AIJob.id.in_(ids), AIJob.status == "running", AIJob.updated_at < stale)
            .values(status="interrupted", attempt=AIJob.attempt + 1, error_code="lease_expired")
        )
        db.commit()


def run_next():
    """Claim one unit, reserve its budget, then release DB before the external call."""
    with SessionLocal() as db:
        from .research import legacy_enabled

        recover_expired(db)
        pending = select(AIJob).where(AIJob.status == "queued")
        if not legacy_enabled():
            pending = pending.where(AIJob.kind != "research")
        j = db.scalar(pending.order_by(AIJob.id).limit(1))
        if not j:
            return False
        attempt = db.scalar(
            update(AIJob)
            .where(AIJob.id == j.id, AIJob.status == "queued")
            .values(status="running", attempt=AIJob.attempt + 1)
            .returning(AIJob.attempt)
        )
        if attempt is None:
            return True
        idx = len(j.results)
        jid, profile, prompt, kind = j.id, j.model_snapshot, j.prompt_snapshot, j.kind
        if kind == "extract" and prompt.get("repair"):
            from .ai_business import rejected_assignment

            if j.units[idx].get("classification_retry"):
                prompt = prompt["category_repair"]
            elif rejected_assignment(j, idx):
                prompt = prompt["repair"]
        try:
            unit = business_input(db, j, idx)
            if not isinstance(unit, dict):
                raise ValueError
            estimate = (
                len(
                    json.dumps(
                        [{k: v for k, v in unit.items() if k != "image_jpeg"}, prompt], ensure_ascii=False
                    ).encode()
                )
                + (2000 if "image_jpeg" in unit else 0)
                + profile["max_output_tokens"]
                + 256
            )
        except Exception:
            j.status, j.error_code = "failed", "invalid_input"
            research_event(db, j, "run.failed", code=j.error_code)
            db.commit()
            return True
        used = (
            sum(x["tokens"] if x.get("tokens") is not None else x["reserve"] for x in j.runs)
            if j.token_budget
            else 0
        )
        if (j.max_calls and len(j.runs) >= j.max_calls) or (
            j.token_budget and (estimate + used > j.token_budget or estimate > profile["context_limit"])
        ):
            j.status, j.error_code = "budget_exceeded", "budget_exceeded"
            research_event(db, j, "budget.exhausted", step=idx + 1)
            db.commit()
            return True
        if estimate > profile["context_limit"]:
            j.status, j.error_code = "failed", "context_limit"
            research_event(db, j, "run.failed", code=j.error_code)
            db.commit()
            return True
        record = {
            "attempt": attempt,
            "index": idx,
            "reserve": estimate,
            "input_hash": cfg.digest(unit),
            "status": "sent",
        }
        mode = j.payload["probe"] if kind == "probe" else None
        validated_schema = (
            cfg.read_private(db, "ai_probes", {})
            .get(cfg.digest(profile), {})
            .get("json_schema", {})
            .get("status")
            == "supported"
        )
        schema_key = cfg.digest(unit["output_schema"]) if unit.get("output_schema") else None
        if schema_key and validated_schema:
            validated_schema = not any(
                r.get("strict_schema") == schema_key and r.get("error_code") in ("http_400", "http_422")
                for r in j.runs
            )
            if validated_schema:
                record["strict_schema"] = schema_key
        j.runs = [*j.runs, record]
        research_event(db, j, "model.started", step=idx + 1, model=profile["model_id"], reserve=estimate)
        db.commit()
    start = time.monotonic()
    info = {}
    try:
        with heartbeat(jid, attempt):
            result, info = ai_provider.generate(
                profile, prompt, unit, probe=mode, schema_mode=validated_schema
            )
        with SessionLocal() as db:
            j = db.get(AIJob, jid)
            if not j:
                return True
            # Taking the SQLite write lock before refreshing prevents ABA on pause/resume.
            if not db.execute(
                update(AIJob).where(AIJob.id == jid, AIJob.attempt == attempt).values(attempt=attempt)
            ).rowcount:
                return True
            db.refresh(j)
            if j.status != "running":
                record.update(**info, status="discarded")
                j.runs = [*j.runs[:-1], record]
                db.commit()
                return True
            if kind == "evaluation":
                expected = j.payload["expected"][idx]
                if j.prompt_snapshot["group"] == "qa_extraction":
                    metrics = evaluation.ownership_metrics(expected, result)
                    if metrics is not None:
                        record["ownership_metrics"] = metrics
                record["passed"] = all(
                    k in result and json.dumps(result[k], sort_keys=True) == json.dumps(v, sort_keys=True)
                    for k, v in expected.items()
                )
            elif kind == "note_selection":
                from .note_suggestions import Suggestion

                if not Suggestion.model_validate(result).body_md.strip():
                    raise ValueError("empty_suggestion")
            elif kind == "probe":
                probe_record(db, j, "supported", result)
            else:
                from .ai_business import apply_unit

                apply_unit(db, j, idx, result)
            j.results = [*j.results, result]
            j.progress_done = len(j.results)
            record.update(
                **info,
                status="needs_review"
                if result.get("validation") == "unassigned_invalid_output"
                else "validated",
            )
            j.runs = [*j.runs[:-1], record]
            j.status = "completed" if len(j.results) == len(j.units) else "queued"
            j.error_code = ""
            research_event(db, j, "step.completed", step=idx + 1, status=j.status, tokens=info.get("tokens"))
            db.commit()
    except Exception as e:
        code = e.code if isinstance(e, ai_provider.ProviderError) else "invalid_result"
        with SessionLocal() as db:
            j = db.get(AIJob, jid)
            if not j:
                return True
            if not db.execute(
                update(AIJob).where(AIJob.id == jid, AIJob.attempt == attempt).values(attempt=attempt)
            ).rowcount:
                return True
            db.refresh(j)
            record.update(
                {
                    "latency_ms": round((time.monotonic() - start) * 1000),
                    **info,
                    "status": "failed",
                    "error_code": code,
                }
            )
            j.runs = [*j.runs[:-1], record]
            if j.status == "running":
                attempts = sum(r["index"] == idx for r in j.runs)
                retry = (
                    kind not in ("probe", "evaluation")
                    and (
                        code
                        in (
                            "timeout",
                            "rate_limited",
                            "network_error",
                            "http_502",
                            "http_503",
                            "invalid_result",
                            "invalid_output",
                        )
                        or (record.get("strict_schema") and code in ("http_400", "http_422"))
                    )
                    and attempts < 2
                    and (not j.max_calls or len(j.runs) < j.max_calls)
                )
                j.status, j.error_code = ("queued" if retry else "failed"), code
                if kind == "extract" and code in {
                    "http_401",
                    "http_403",
                    "http_402",
                    "quota_exhausted",
                    "credential_unavailable",
                }:
                    j.status = "paused"
                research_event(db, j, "model.failed", step=idx + 1, code=code, status=j.status)
                if kind == "probe":
                    probe_record(
                        db,
                        j,
                        "unsupported" if code in ("invalid_output", "http_400", "http_422") else "unknown",
                    )
            db.commit()
        if code in {"rate_limited", "network_error", "timeout", "http_502", "http_503"}:
            time.sleep(min(30, 2 ** min(attempt, 5)))
    return True


def worker():
    try:
        with FileLock(str(DATA_DIR / ".ai-worker.lock"), timeout=0):
            with SessionLocal() as db:
                interrupted = db.scalars(select(AIJob).where(AIJob.status == "running")).all()
                for job in interrupted:
                    job.status, job.error_code = "interrupted", "process_interrupted"
                    research_event(db, job, "run.interrupted", reason="process_interrupted")
                db.commit()
            while True:
                if not run_next():
                    time.sleep(0.7)
    except Timeout:
        return


def start_worker():
    global _process
    if (
        os.getenv("WORKSPACE_TESTING") == "1"
        or os.getenv("AI_WORKER_ENABLED") == "0"
        or (_process and _process.poll() is None)
    ):
        return
    _process = subprocess.Popen(
        [sys.executable, "-m", "app.ai"],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_worker():
    global _process
    if _process and _process.poll() is None:
        _process.terminate()
        try:
            _process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            _process.kill()
            _process.wait()
    _process = None


if __name__ == "__main__":
    worker()
