"""Short-lived private receipts bridging provider return and the SQLite commit."""

import json
import os

from . import ai_config as cfg
from . import import_monitor as monitor
from . import scheduling as sched
from .ai_models import AIJob, Dispatch
from .config import DATA_DIR
from .db import SessionLocal

ROOT = DATA_DIR / ".pending-responses"
LIMIT = 16 * 1024 * 1024


def stage(dispatch, nonce, result, info):
    body = dict(dispatch=dispatch, nonce=nonce, result=result, info=info)
    raw = json.dumps(dict(body=body, checksum=cfg.digest(body)), ensure_ascii=False, allow_nan=False).encode()
    if len(raw) > LIMIT:
        return None
    ROOT.mkdir(mode=0o700, exist_ok=True)
    path = ROOT / (nonce + ".json")
    tmp = path.with_suffix(".tmp")
    try:
        with tmp.open("xb") as out:
            os.chmod(tmp, 0o600)
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        if os.name == "posix":
            folder = os.open(ROOT, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def save(dispatch, nonce, result, info, finished, *, recover=False):
    with SessionLocal() as db:
        sched.lock(db)
        d = db.get(Dispatch, dispatch)
        if not d or d.state != "sent" or not d.job_id:
            return False
        j = db.get(AIJob, d.job_id)
        if not j or not j.runs or j.runs[-1].get("receipt") != nonce:
            return False
        valid = (
            j.attempt == d.attempt
            and len(j.results) == d.unit
            and j.status in ("running", "paused", "queued")
        )
        d.finished = finished
        sched.feedback(db, d)
        d.state = "saved" if valid else "discarded"
        if valid:
            monitor.event(
                db,
                j.payload.get("import_id"),
                "model.saved",
                job=j.id,
                unit=d.unit + 1,
                attempt=d.attempt,
                recovered=recover,
            )
            d.response = result
            if recover and j.status == "running":
                j.status = "queued"
        if j.attempt == d.attempt:
            j.runs = [
                *j.runs[:-1],
                {**j.runs[-1], **info, "status": d.state, "response_hash": cfg.digest(result)},
            ]
        db.commit()
        return valid


def recover(*, startup=False):
    # Only the worker holding the process lock scavenges receipts. A second
    # consumer is harmless because save checks both the nonce and dispatch state.
    if startup:
        for tmp in ROOT.glob("*.tmp"):
            # The process may have died after flush but before rename. Validate the
            # complete envelope below, never discard an intact response on startup.
            path = tmp.with_suffix(".json")
            tmp.replace(path if not path.exists() else tmp.with_suffix(".duplicate"))
    for path in ROOT.glob("*.json"):
        try:
            stat = path.stat()
            if path.is_symlink() or stat.st_size > LIMIT:
                raise ValueError
            envelope = json.loads(path.read_bytes())
            body = envelope["body"]
            if cfg.digest(body) != envelope["checksum"] or path.stem != body["nonce"]:
                raise ValueError
            save(**body, finished=stat.st_mtime, recover=True)
            path.unlink(missing_ok=True)
        except FileNotFoundError:
            continue
        except (ValueError, KeyError, TypeError):
            # No verified receipt. Lease recovery must require explicit resend.
            path.replace(path.with_suffix(".invalid"))
