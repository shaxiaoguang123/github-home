"""Private configuration, prompt publication and bounded model dispatch."""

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
from threading import Event, Thread, local
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from filelock import FileLock, Timeout
from pydantic import AfterValidator, Field, SecretStr, ValidationError, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import ai_config as cfg
from . import ai_keys, ai_provider, evaluation, parallel_import, storage_retry
from . import ai_prompts as prompts
from . import import_monitor as monitor
from . import markdown_checks as md
from . import response_checkpoint as checkpoint
from . import scheduling as sched
from .ai_config import ID, Strict
from .ai_models import AIJob, Dispatch, PromptVersion
from .auth import require_admin
from .config import DATA_DIR
from .db import SessionLocal, get_db
from .models import utcnow
from .question_extraction import UNASSIGNED_OUTPUT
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
    validate_job_input(units, payload, allow_empty=kind == "import_audit" and payload.get("source_stream"))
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
    monitor.event(db, payload.get("import_id"), "model.queued", job=job.id, kind=kind, total=len(units))
    return job


def validate_job_input(units, payload, *, allow_empty=False):
    if (
        (not units and not allow_empty)
        or len(units) > 1000
        or len(json.dumps([payload, units], ensure_ascii=False).encode()) > 12_000_000
    ):
        raise HTTPException(422, "任务输入过大，请分批处理")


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
        catalog, _ = sched.discover(
            db,
            provider,
            lambda: ai_provider.generate(
                {"provider": provider}, {}, {}, probe="list", timeout=12, catalog_key=secret
            ),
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
        "attempt": job.attempt,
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
    sched.lock(db)
    j = require_job(db, id)
    if j.error_code == "result_unknown" and action != "cancel":
        raise HTTPException(409, "请求可能已计费，请单独确认重发")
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
    if target == "cancelled" and j.payload.get("joining"):
        db.execute(
            update(AIJob)
            .where(AIJob.id.in_(j.payload["children"]), AIJob.status != "completed")
            .values(status="cancelled")
        )
    if j.kind == "extract" and target == "cancelled":
        parallel_import.finish_source(db, j)
    elif target == "queued" and j.payload.get("source_stream"):
        parallel_import.join_ready(db, j)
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
                    .where(
                        AIJob.id == jid,
                        AIJob.attempt == attempt,
                        AIJob.status.in_(("running", "paused", "queued")),
                    )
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


def recover_expired(db, *, startup=False):
    stale = utcnow() - timedelta(minutes=3)
    stmt = select(AIJob).where(AIJob.status == "running")
    if not startup:
        stmt = stmt.where(AIJob.updated_at < stale)
    for j in db.scalars(stmt):
        d = db.scalar(select(Dispatch).where(Dispatch.job_id == j.id, Dispatch.attempt == j.attempt))
        if d and d.state == "saved" and j.kind != "research":
            j.status, j.error_code = "queued", ""
            continue
        j.status = "interrupted"
        j.error_code = "process_interrupted" if startup else "lease_expired"
        if not d and j.runs and j.runs[-1].get("status") == "sent" and j.kind not in ("research", "probe"):
            j.error_code = "result_unknown"
        if d and d.state == "sent":
            d.state = "abandoned" if j.kind in ("research", "probe") else "unknown"
            if j.kind not in ("research", "probe"):
                j.error_code = "result_unknown"
        j.attempt += 1
        research_event(db, j, "run.interrupted", reason=j.error_code)
    # A paused, cancelled or restored job can still have an outstanding transport.
    dangling = (
        select(Dispatch, AIJob)
        .join(AIJob, AIJob.id == Dispatch.job_id)
        .where(Dispatch.state == "sent", AIJob.status != "running")
    )
    for d, j in db.execute(dangling):
        if not startup and j.updated_at >= stale:
            continue
        d.state = "unknown"
        if j.status != "cancelled" and j.attempt == d.attempt:
            j.status, j.error_code = "interrupted", "result_unknown"
            j.attempt += 1
    db.execute(
        update(Dispatch)
        .where(Dispatch.job_id.is_(None), Dispatch.state == "sent", Dispatch.expires < time.time())
        .values(state="unknown")
    )
    db.flush()


def next_ready(db):
    from collections import Counter
    from functools import lru_cache

    from .research import legacy_enabled

    cap = sched.Capacity(db)
    file_id = AIJob.payload["import_id"].as_integer()
    # Do not load document units, prompt bodies or stored responses while scanning a large queue.
    stmt = (
        select(
            AIJob.id,
            AIJob.kind,
            AIJob.updated_at,
            AIJob.attempt,
            AIJob.model_snapshot,
            file_id.label("file"),
            AIJob.payload["joining"].as_boolean().label("joining"),
            AIJob.payload["parent"].as_integer().label("parent"),
            AIJob.payload["review_queue_time"].as_float().label("review_queue_time"),
            Dispatch.id.label("dispatch"),
            Dispatch.state,
            Dispatch.retry_at,
        )
        .outerjoin(Dispatch, (Dispatch.job_id == AIJob.id) & (Dispatch.attempt == AIJob.attempt))
        .where(AIJob.status == "queued")
    )
    if not legacy_enabled():
        stmt = stmt.where(AIJob.kind != "research")
    candidates = db.execute(stmt).all()
    joining = {j.id for j in candidates if j.joining}
    live = Counter(
        db.scalars(
            select(file_id)
            .join_from(AIJob, Dispatch, Dispatch.job_id == AIJob.id)
            .where(Dispatch.state == "sent")
        )
    )

    def priority(j):
        age = j.updated_at.timestamp()
        if not j.attempt and j.review_queue_time is not None:
            age = min(age, j.review_queue_time)
        if j.kind in ("probe", "interview_followup", "note_selection") or (j.kind == "ai" and not j.file):
            age -= 20
        return (age // 30, live[j.file] if j.file else 0, age, j.id)

    @lru_cache(maxsize=None)
    def blocked(jid, local):
        return monitor.blocked(db, jid, local=local)

    for j in sorted(candidates, key=priority):
        if j.joining or (j.parent and j.parent not in joining) or j.state == "sent":
            continue
        if blocked(j.file, j.state == "saved"):
            continue
        if j.state == "saved":
            return db.get(AIJob, j.id), db.get(Dispatch, j.dispatch), None
        if j.retry_at and j.retry_at > cap.now:
            continue
        p = j.model_snapshot["provider"]
        # Keep request tuning pinned at enqueue, but never redirect a queued document.
        current = cap.models.get(j.model_snapshot["id"], {})
        if (
            cap.providers.get(p["id"]) != p
            or not p["enabled"]
            or any(
                current.get(k) != j.model_snapshot.get(k) for k in ("provider_id", "model_id", "capabilities")
            )
        ):
            changed = db.get(AIJob, j.id)
            changed.status, changed.error_code = "paused", "profile_changed"
            continue
        view = cap.view(p, j.kind, j.kind == "probe")
        if not view["reason"]:
            return db.get(AIJob, j.id), None, view
    return None, None, None


def repairable_response(run):
    code = run.get("error_code")
    return code in ("invalid_result", "invalid_output") or (
        bool(run.get("strict_schema")) and code in ("http_400", "http_422")
    )


def response_failures(runs, index):
    return sum(r["index"] == index and not r.get("before_split") and repairable_response(r) for r in runs)


def apply_saved(dispatch_id):
    # Roll back tentative writes before starting Node. Replay the saved response
    # under fresh revision/lease checks, reusing diagnostics only for identical input.
    cache = {}
    token = md.render_cache.set(cache)
    try:
        while True:
            try:
                return _apply_saved(dispatch_id)
            except md.RenderPending as pending:
                cache[pending.key] = md.render_groups(pending.key)
    finally:
        md.render_cache.reset(token)


def _apply_saved(dispatch_id):
    """Only this transaction consumes a saved response. A crash can replay it locally."""
    from copy import deepcopy

    from sqlalchemy.exc import SQLAlchemyError

    with SessionLocal() as db:
        sched.lock(db)
        d = db.get(Dispatch, dispatch_id)
        if not d or d.state != "saved":
            return
        j = db.get(AIJob, d.job_id)
        if not j or j.attempt != d.attempt or j.status == "cancelled" or len(j.results) != d.unit:
            d.state = "discarded"
            d.response = None
            db.commit()
            return
        if j.status not in ("running", "queued"):
            return
        if not parallel_import.parent_ready(db, j) or monitor.blocked(
            db, j.payload.get("import_id"), local=True
        ):
            j.status = "queued"
            db.commit()
            return
        result = deepcopy(d.response)
        idx = d.unit
        record = dict(j.runs[-1])
        if record.get("response_hash") and cfg.digest(result) != record["response_hash"]:
            j.status, j.error_code = "failed", "checkpoint_mismatch"
            db.commit()
            return
        try:
            with db.begin_nested():
                if j.kind == "evaluation":
                    expected = j.payload["expected"][idx]
                    if j.prompt_snapshot["group"] == "qa_extraction":
                        metrics = evaluation.ownership_metrics(expected, result)
                        if metrics is not None:
                            record["ownership_metrics"] = metrics
                    record["passed"] = all(
                        k in result and json.dumps(result[k], sort_keys=True) == json.dumps(v, sort_keys=True)
                        for k, v in expected.items()
                    )
                elif j.kind == "note_selection":
                    from .note_suggestions import Suggestion

                    if not Suggestion.model_validate(result).body_md.strip():
                        raise ValueError("empty_suggestion")
                elif j.kind == "probe":
                    probe_record(db, j, "supported", result)
                else:
                    from .ai_business import apply_unit

                    apply_unit(db, j, idx, result)
                j.results = [*j.results, result]
                j.progress_done = len(j.results)
                needs_review = j.kind in ("extract", "extract_part") and (
                    result.get("validation") == UNASSIGNED_OUTPUT
                )
                record.update(status="needs_review" if needs_review else "validated")
                j.runs = [*j.runs[:-1], record]
                j.status = "completed" if len(j.results) == len(j.units) else "queued"
                j.error_code = ""
                research_event(
                    db, j, "step.completed", step=idx + 1, status=j.status, tokens=record.get("tokens")
                )

                monitor.event(
                    db,
                    j.payload.get("import_id"),
                    "unit.needs_review" if needs_review else "model.applied",
                    job=j.id,
                    unit=idx + 1,
                    attempt=j.attempt,
                )
                if j.payload.get("parent"):
                    parallel_import.collect(db, j)
                elif j.kind == "extract" and j.status == "completed":
                    parallel_import.finish_source(db, j)
                d.state = "applied"
                d.response = None
                db.flush()
        except md.RenderPending:
            raise
        except HTTPException as exc:
            j.status, j.error_code = (
                "failed",
                "source_changed" if exc.status_code == 409 else "local_apply_failed",
            )
        except SQLAlchemyError as exc:
            if storage_retry.unavailable(exc):
                raise
            j.status, j.error_code = "failed", "local_commit_failed"
        except Exception as exc:
            if storage_retry.unavailable(exc):
                raise
            # Only explicit validation failures may trigger a fresh model repair.
            if not isinstance(exc, (ValueError, KeyError, TypeError)):
                j.status, j.error_code = "failed", "local_apply_failed"
            else:
                record.update(status="failed", error_code="invalid_result")
                j.runs = [*j.runs[:-1], record]
                d.state, d.error = "invalid", "invalid_result"
                retry = (
                    j.kind not in ("probe", "evaluation")
                    and response_failures(j.runs, idx) < 2
                    and (not j.max_calls or len(j.runs) < j.max_calls)
                )
                j.status, j.error_code = ("queued" if retry else "failed"), "invalid_result"
                research_event(db, j, "model.failed", step=idx + 1, code=j.error_code, status=j.status)
        db.commit()


def save_provider_failure(dispatch_id, record, finished, retry_after, network_retries):
    code = record["error_code"]
    with SessionLocal() as db:
        sched.lock(db)
        d = db.get(Dispatch, dispatch_id)
        if not d or d.state != "sent":
            return
        j = db.get(AIJob, d.job_id) if d.job_id else None
        d.finished = finished
        d.error = code
        d.state = "failed"
        sched.feedback(db, d, code, retry_after)
        if j and j.attempt == record["attempt"] and j.status in ("running", "paused", "queued"):
            paused = j.status == "paused"
            idx, kind = record["index"], j.kind
            j.runs = [*j.runs[:-1], record]
            attempts = sum(r["index"] == idx and not r.get("before_split") for r in j.runs)
            retry = kind not in ("probe", "evaluation") and (not j.max_calls or len(j.runs) < j.max_calls)
            if code in sched.UNCERTAIN and kind not in ("probe", "research"):
                d.state = "unknown"
                j.status, j.error_code = "interrupted", "result_unknown"
            else:
                network = code in ("connect_failed", "rate_limited")
                retry = retry and (
                    (network and attempts <= network_retries)
                    or (repairable_response(record) and response_failures(j.runs, idx) < 2)
                )
                if retry and network:
                    import random

                    d.retry_at = finished + min(60, 2**attempts) + random.random()
                j.status, j.error_code = ("queued" if retry else "failed"), code
                if paused or (kind != "probe" and code in sched.CONFIG_ERRORS):
                    j.status = "paused"
            research_event(db, j, "model.failed", step=idx + 1, code=code, status=j.status)
            monitor.event(
                db,
                j.payload.get("import_id"),
                "model.failed",
                job=j.id,
                unit=idx + 1,
                reason=j.error_code,
            )
            if kind == "probe":
                probe_record(
                    db,
                    j,
                    "unsupported" if code in ("invalid_output", "http_400", "http_422") else "unknown",
                )
        db.commit()


def run_next():
    """Reserve capacity under the write lock, then release SQLite before network I/O."""
    if storage_retry.blocked():
        return False
    with SessionLocal() as db:
        # An idle worker should not compete with note autosave for SQLite's writer lock.
        pending = db.scalar(select(AIJob.id).where(AIJob.status.in_(("queued", "running"))).limit(1))
        if not pending and not db.scalar(select(Dispatch.id).where(Dispatch.state == "sent").limit(1)):
            return False
        db.rollback()
        sched.lock(db)
        if storage_retry.blocked():
            return False
        recover_expired(db)
        j, saved, view = next_ready(db)
        if not j:
            db.commit()
            return False
        if saved:
            j.status = "running"
            db.commit()
            storage_retry.retry(apply_saved, saved.id)
            return True
        j.attempt += 1
        attempt = j.attempt
        j.status = "running"
        idx = len(j.results)
        jid, profile, prompt, kind = j.id, j.model_snapshot, j.prompt_snapshot, j.kind
        if kind == "ai" and j.units[idx].get("generated_repair"):
            prompt = prompt["generated_repair"]
        if kind in ("extract", "extract_part") and prompt.get("repair"):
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
        except Exception as exc:
            j.status, j.error_code = "failed", (
                "source_changed" if isinstance(exc, HTTPException) and exc.status_code == 409 else "invalid_input"
            )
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
            "receipt": secrets.token_hex(24),
            "input_hash": cfg.digest(unit),
            "profile_hash": cfg.digest(profile),
            "prompt_hash": cfg.digest(prompt),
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
        d = sched.reserve(db, profile["provider"], view, jid, attempt, idx)
        monitor.event(db, j.payload.get("import_id"), "model.sent", job=j.id, unit=idx + 1, attempt=attempt)
        dispatch_id = d.id
        db.commit()
    claimed = getattr(_dispatch_thread, "claimed", None)
    if claimed:
        claimed.set()
    start = time.monotonic()
    try:
        with heartbeat(jid, attempt):
            result, info = ai_provider.generate(
                profile,
                prompt,
                unit,
                probe=mode,
                schema_mode=validated_schema,
                timeout=view["settings"]["timeout"],
            )
    except Exception as exc:
        record.update(
            latency_ms=round((time.monotonic() - start) * 1000),
            status="failed",
            error_code=exc.code if isinstance(exc, ai_provider.ProviderError) else "provider_error",
            tokens=getattr(exc, "tokens", None),
        )
        storage_retry.retry(
            save_provider_failure,
            dispatch_id,
            record,
            time.time(),
            getattr(exc, "retry_after", 0),
            view["settings"]["retries"],
        )
        return True
    finished = time.time()
    try:
        path = checkpoint.stage(dispatch_id, record["receipt"], result, info)
    except (OSError, ValueError, TypeError):
        # A full or read-only spool must not prevent the authoritative SQL save.
        path = None
    valid = storage_retry.retry(checkpoint.save, dispatch_id, record["receipt"], result, info, finished)
    if valid:
        storage_retry.retry(apply_saved, dispatch_id)
    if path:
        storage_retry.retry(path.unlink, missing_ok=True)
    return True


_dispatch_thread = local()


def _dispatch_one(claimed):
    _dispatch_thread.claimed = claimed
    try:
        return run_next()
    finally:
        claimed.set()


def recover_worker():
    checkpoint.recover(startup=True)
    with SessionLocal() as db:
        sched.lock(db)
        recover_expired(db, startup=True)
        db.commit()


def worker():
    import logging
    from concurrent.futures import ThreadPoolExecutor

    from .research import legacy_enabled

    try:
        with FileLock(str(DATA_DIR / ".ai-worker.lock"), timeout=0):
            storage_retry.retry(recover_worker)
            storage_retry.ready()
            if legacy_enabled():
                while True:
                    if not run_next():
                        time.sleep(0.35)
            with ThreadPoolExecutor(max_workers=sched.POOL, thread_name_prefix="model") as pool:
                running = set()
                recover_receipts = False
                while True:
                    if recover_receipts:
                        try:
                            storage_retry.retry(checkpoint.recover)
                            recover_receipts = False
                        except Exception as exc:
                            logging.error("Receipt recovery deferred (%s)", type(exc).__name__)
                            time.sleep(5)
                            continue
                    idle = False
                    for f in list(running):
                        if f.done():
                            running.remove(f)
                            try:
                                idle = not f.result() or idle
                            except Exception as exc:
                                recover_receipts = True
                                logging.error(
                                    "Dispatch stopped (%s), checkpoint retained", type(exc).__name__
                                )
                                idle = True
                    if recover_receipts or storage_retry.blocked():
                        storage_retry.ready()
                        time.sleep(0.35)
                        continue
                    if idle or len(running) >= sched.POOL:
                        time.sleep(0.35)
                    if len(running) < sched.POOL:
                        claimed = Event()
                        running.add(pool.submit(_dispatch_one, claimed))
                        claimed.wait()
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
