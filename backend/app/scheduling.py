"""Admission shared by background requests and interactive model discovery."""

import time
from collections import Counter
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from . import ai_config as cfg
from . import storage_retry
from .ai_models import AIJob, Dispatch, ProviderSchedule
from .auth import require_admin
from .db import get_db

router = APIRouter(prefix="/api/v3/ai", dependencies=[Depends(require_admin)])
POOL = 64
CONFIG_ERRORS = {"http_401", "http_403", "http_402", "quota_exhausted", "credential_unavailable"}
UNCERTAIN = {"timeout", "network_error", "http_502", "http_503", "http_504", "http_500"}


class Settings(cfg.Strict):
    limit: int = Field(1, ge=1, le=POOL)
    automatic: bool = False
    paused: bool = False
    rpm: int = Field(0, ge=0, le=100000)
    timeout: int = Field(120, ge=5, le=900)
    retries: int = Field(2, ge=0, le=5)
    group: str = Field("", pattern=r"^[a-zA-Z0-9_.-]{0,80}$")
    group_limit: int = Field(18, ge=1, le=POOL)
    extract_limit: int = Field(0, ge=0, le=POOL)
    review_limit: int = Field(0, ge=0, le=POOL)
    format_limit: int = Field(0, ge=0, le=POOL)
    answer_limit: int = Field(0, ge=0, le=POOL)


class Change(Settings):
    expected_revision: int = Field(ge=0)
    clear_error: bool = False


def origin(p):
    u = urlsplit(p["base_url"])
    return (u.hostname or "").lower().rstrip(".") + ":" + str(u.port or (443 if u.scheme == "https" else 80))


def original(p):
    return p["id"] == "local-api" or p.get("credential_ref") == "local:api"


def defaults(p):
    return Settings(
        limit=4
        if original(p)
        else 8
        if p["id"] == "local-api2" or p.get("credential_ref") == "local:api2"
        else 1
    )


def lock(db):
    # Serialize admission with settings changes before examining in-flight counts.
    db.execute(update(ProviderSchedule).where(False).values(revision=ProviderSchedule.revision))


def schedule(db, pid):
    row = db.get(ProviderSchedule, pid)
    if not row:
        row = ProviderSchedule(provider_id=pid)
        db.add(row)
        db.flush()
    return row


class Capacity:
    def __init__(self, db):
        self.now = time.time()
        registry = cfg.current(db)
        self.providers = {p.id: p.model_dump() for p in registry.providers}
        self.models = {m.id: m.model_dump() for m in registry.models}
        self.rows = {r.provider_id: r for r in db.scalars(select(ProviderSchedule))}
        self.originals = {origin(p) for p in self.providers.values() if original(p)}
        self.options = {pid: self.settings(p) for pid, p in self.providers.items()}
        self.calls = db.execute(
            select(
                Dispatch.provider_id,
                Dispatch.origin,
                Dispatch.quota_group,
                Dispatch.started,
                Dispatch.state,
                Dispatch.expires,
                AIJob.kind,
            )
            .outerjoin(AIJob, AIJob.id == Dispatch.job_id)
            .where(
                or_(
                    Dispatch.started > self.now - 60,
                    Dispatch.state == "sent",
                    Dispatch.state.in_(("unknown", "resend_authorized")) & (Dispatch.expires > self.now),
                )
            )
        ).all()
        self.live = [
            r
            for r in self.calls
            if r.state == "sent" or (r.state in ("unknown", "resend_authorized") and r.expires > self.now)
        ]

    def settings(self, p):
        row = self.rows.get(p["id"])
        return Settings.model_validate(row.settings) if row and row.settings else defaults(p)

    def view(self, p, kind="", probe=False):
        pid = p["id"]
        row = self.rows.get(pid)
        s = self.settings(p)
        host = origin(p)
        hard = 18 if original(p) or host in self.originals else POOL
        peers = [key for key, v in self.options.items() if s.group and v.group == s.group]
        group_cap = min([s.group_limit] + [self.options[k].group_limit for k in peers])
        cooldown = max(
            [0]
            + [
                r.cooldown_until
                for k, r in self.rows.items()
                if k == pid or k in peers or (k in self.providers and origin(self.providers[k]) == host)
            ]
        )
        limit = min(s.limit, hard, group_cap if s.group else POOL)
        if s.automatic:
            limit = min(limit, row.adaptive_limit if row else 4)
        live = [r for r in self.live if r.provider_id == pid]
        kind = kind.removesuffix("_part")
        stage = {
            "extract": s.extract_limit,
            "classify": s.review_limit,
            "import_audit": s.review_limit,
            "format": s.format_limit,
            "ai": s.answer_limit,
        }.get(kind, 0)
        minute = sum(r.provider_id == pid and r.started > self.now - 60 for r in self.calls)
        blocked = row.blocked if row else ""
        reason = ""
        storage_paused = storage_retry.blocked()
        if storage_paused:
            reason = (
                "本地存储写入失败，已暂停新请求。请检查可用空间和写入权限，恢复后自动继续。请保持服务运行。"
            )
        elif s.paused:
            reason = "已暂停派发"
        elif blocked and not probe:
            reason = "请检查服务配置 · " + blocked
        elif cooldown > self.now:
            reason = "服务限流，等待冷却"
        elif len(self.live) >= POOL:
            reason = "全局执行槽已满"
        elif len(live) >= limit:
            reason = "已达到当前并发上限"
        elif hard == 18 and sum(r.origin == host for r in self.live) >= 18:
            reason = "原接口共享上限 18"
        elif (
            s.group
            and sum(r.quota_group == s.group or r.provider_id in peers for r in self.live) >= group_cap
        ):
            reason = "共享额度组已满"
        elif s.rpm and minute >= s.rpm:
            reason = "等待下一分钟的请求额度"
        elif stage and sum((r.kind or "").removesuffix("_part") == kind for r in live) >= stage:
            reason = "此阶段已达上限"
        return dict(
            id=pid,
            revision=row.revision if row else 0,
            settings=s.model_dump(),
            defaults=defaults(p).model_dump(),
            hard_limit=hard,
            effective=0
            if storage_paused or s.paused or (blocked and not probe) or cooldown > self.now
            else limit,
            inflight=len(live),
            uncertain=sum(r.state != "sent" for r in live),
            reason=reason,
            blocked=blocked,
            cooldown_seconds=max(0, int(cooldown - self.now + 0.999)),
            rpm_used=minute,
        )


def reserve(db, p, view, jid=None, attempt=0, index=0):
    now = time.time()
    options = view["settings"]
    d = Dispatch(
        job_id=jid,
        attempt=attempt,
        unit=index,
        provider_id=p["id"],
        origin=origin(p),
        quota_group=options["group"],
        started=now,
        expires=now + options["timeout"] + 30,
        state="sent",
    )
    db.add(d)
    db.flush()
    return d


def feedback(db, d, code="", retry_after=0):
    row = schedule(db, d.provider_id)
    auto = row.settings.get("automatic", False)
    if code == "rate_limited":
        row.cooldown_until = max(row.cooldown_until, time.time() + max(2, retry_after))
        row.successes = 0
        if auto:
            row.adaptive_limit = max(1, min(row.settings["limit"], row.adaptive_limit) // 2)
    elif code:
        row.successes = 0
        if code in CONFIG_ERRORS:
            row.blocked = code
    elif auto and row.cooldown_until <= time.time():
        row.successes += 1
        if row.successes >= max(4, row.adaptive_limit):
            row.adaptive_limit = min(row.settings["limit"], row.adaptive_limit + 1)
            row.successes = 0


@router.get("/runtime")
def runtime(db: Session = Depends(get_db)):
    cap = Capacity(db)
    queued = Counter(
        db.scalars(select(AIJob.model_snapshot["provider"]["id"].as_string()).where(AIJob.status == "queued"))
    )
    return dict(
        pool=POOL,
        providers=[
            {**cap.view(p), "queued": queued[pid], "enabled": p["enabled"]}
            for pid, p in cap.providers.items()
        ],
    )


@router.put("/providers/{pid}/scheduling")
def change(pid: cfg.ID, data: Change, db: Session = Depends(get_db)):
    lock(db)
    cap = Capacity(db)
    p = cap.providers.get(pid)
    if not p:
        raise HTTPException(404, "供应商不存在")
    row = schedule(db, pid)
    if row.revision != data.expected_revision:
        raise HTTPException(409, "设置已在其他页面更新，请刷新")
    if data.limit > cap.view(p)["hard_limit"]:
        raise HTTPException(422, "原接口并发上限为 18")
    previous = cap.settings(p)
    if data.automatic and not previous.automatic:
        row.adaptive_limit = min(4, data.limit)
        row.successes = 0
    elif data.automatic:
        row.adaptive_limit = min(row.adaptive_limit, data.limit)
    if data.clear_error:
        row.blocked = ""
    row.settings = data.model_dump(exclude={"expected_revision", "clear_error"})
    row.revision += 1
    db.commit()
    return Capacity(db).view(p)


class Resend(cfg.Strict):
    attempt: int = Field(ge=1)
    confirm_possible_charge: bool


@router.post("/jobs/{jid}/resend")
def resend(jid: int, data: Resend, db: Session = Depends(get_db)):
    lock(db)
    j = db.get(AIJob, jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    if (
        not data.confirm_possible_charge
        or j.attempt != data.attempt
        or j.status != "interrupted"
        or j.error_code != "result_unknown"
    ):
        raise HTTPException(409, "重发范围已改变或尚未确认可能重复计费")
    d = db.scalar(
        select(Dispatch)
        .where(Dispatch.job_id == jid, Dispatch.state == "unknown")
        .order_by(Dispatch.id.desc())
    )
    if d and d.unit == len(j.results):
        d.state = "resend_authorized"
    j.status, j.error_code = "queued", ""
    from .common import audit

    audit(db, "ai.resend", "ai_job", jid, dict(attempt=data.attempt, unit=len(j.results)))
    db.commit()
    return {"id": jid, "status": "queued"}


def discover(db, p, call):
    lock(db)
    cap = Capacity(db)
    view = cap.view(p, probe=True)
    if view["reason"]:
        raise HTTPException(429, view["reason"])
    d = reserve(db, p, view)
    d.expires = time.time() + 45
    db.commit()
    try:
        result = call()
    except Exception as exc:
        d.state, d.error = "failed", getattr(exc, "code", "provider_error")
        if d.error == "rate_limited":
            feedback(db, d, d.error, getattr(exc, "retry_after", 0))
        raise
    else:
        d.state = "applied"
        return result
    finally:
        d.finished = time.time()
        db.commit()


class Reauthorize(cfg.Strict):
    expected: str = Field(pattern=r"^[a-f0-9]{64}$")


def changed_target(db, jid):
    from .ai import profile_for

    j = db.get(AIJob, jid)
    if not j or j.status != "paused" or j.error_code != "profile_changed":
        raise HTTPException(409, "任务已变化，请刷新")
    old = j.model_snapshot
    new = profile_for(db, "text", old["id"])
    if old != new and (j.results or j.payload.get("parent") or j.kind in ("research", "probe")):
        raise HTTPException(409, "此任务已有绑定原模型的结果或依赖，请恢复原配置后继续，或重新授权新任务")
    if "vision" in old["capabilities"] and "vision" not in new["capabilities"]:
        raise HTTPException(409, "新配置缺少图片识别能力")

    def label(m):
        return m["provider"]["base_url"] + " / " + m["model_id"]

    view = dict(
        old=label(old),
        new=label(new),
        remaining=len(j.units) - len(j.results),
        kind=j.kind,
        source=j.payload.get("import_id"),
        vision=bool(j.payload.get("send_tables")) or "vision" in old["capabilities"],
        expected=cfg.digest([j.id, j.attempt, old, new, len(j.results), j.updated_at.isoformat()]),
    )
    return j, new, view


@router.get("/jobs/{jid}/destination")
def destination(jid: int, db: Session = Depends(get_db)):
    return changed_target(db, jid)[2]


@router.post("/jobs/{jid}/reauthorize")
def reauthorize(jid: int, data: Reauthorize, db: Session = Depends(get_db)):
    from .common import audit

    lock(db)
    j, new, view = changed_target(db, jid)
    if data.expected != view["expected"]:
        raise HTTPException(409, "模型或任务已变化，请重新确认")
    audit(
        db,
        "ai.reauthorize",
        "ai_job",
        jid,
        dict(old=cfg.digest(j.model_snapshot), new=cfg.digest(new), attempt=j.attempt),
    )
    j.model_snapshot = new
    j.status, j.error_code = "queued", ""
    db.commit()
    return {"id": jid, "status": "queued"}
