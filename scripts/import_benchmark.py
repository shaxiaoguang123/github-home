"""Isolated, provider-pinned import measurements on checked-in synthetic cases only."""

import argparse
import hashlib
import json
import math
import os
import secrets
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from v3_import_pilot import normalized

ROOT = Path(__file__).resolve().parents[1]
PROVIDER = "local-api2"


def samples(name):
    raw = (ROOT / "tests/fixtures/intake" / (name + ".tsv")).read_bytes()
    gold = []
    for line in raw.decode().splitlines():
        if not line or line.startswith("#"):
            continue
        c, q, *a = line.split("\t")
        assert c and q and len(a) <= 1
        gold.append((c, q, a[0] if a else ""))
    assert len({normalized(q) for _, q, _ in gold}) == len(gold)
    return hashlib.sha256(raw).hexdigest(), gold


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--live-api2", action="store_true", required=True)
    p.add_argument("--api-file", type=Path, required=True)
    p.add_argument("--case", choices=["speed", "acceptance"], default="speed")
    p.add_argument("--limit", type=int, choices=[1, 2, 4, 8], required=True)
    p.add_argument("--per-file", type=int, default=4)
    p.add_argument("--round", type=int, default=1)
    p.add_argument("--single", action="store_true")
    args = p.parse_args()
    checksum, gold = samples(args.case)
    width = len(gold) if args.single else args.per_file
    assert 1 <= width <= 500
    with tempfile.TemporaryDirectory(prefix="margin-eval-") as root:
        os.environ.update(
            WORKSPACE_DATA_DIR=root,
            DATABASE_URL=f"sqlite:///{root}/test.sqlite3",
            WORKSPACE_TESTING="1",
            OCR_WORKER_ENABLED="0",
            AI_WORKER_ENABLED="0",
        )
        sys.path.insert(0, str(ROOT / "backend"))
        from fastapi.testclient import TestClient
        from sqlalchemy import select

        from app import ai, ai_config
        from app.ai_models import AIJob, Dispatch
        from app.answers import entries_stmt
        from app.bootstrap import initialize_database
        from app.db import SessionLocal
        from app.main import app
        from app.models import Category, Content, ImportJob
        from app.ocr_worker import process_job
        from app.v2_models import ImportReview

        ai_config.LOCAL_API = args.api_file.resolve(strict=True)
        initialize_database()
        with TestClient(app) as c:

            def post(path, **body):
                r = c.post("/api/" + path, json=body)
                r.raise_for_status()
                return r.json()

            c.headers["X-CSRF-Token"] = post(
                "auth/setup", username="benchmark", password=secrets.token_urlsafe(24) + "Aa2!"
            )["csrf_token"]
            preview = post("ai/config/preview", source="local")
            registry = post("ai/config/confirm", source="local", preview_hash=preview["preview_hash"])
            model = next(
                m
                for m in registry["models"]
                if m["provider_id"] == PROVIDER and m["model_id"] == "gpt-6-luna"
            )
            mid = model["id"]
            profile = c.get("/api/ai/config").json()["active_profiles"][mid]
            c.put(
                "/api/v3/ai/providers/" + PROVIDER + "/scheduling",
                json=dict(expected_revision=0, limit=args.limit),
            ).raise_for_status()
            with SessionLocal.begin() as db:
                db.query(Category).delete()
                db.add_all(Category(name=n) for n in sorted({g[0] for g in gold}))
            batch = str(uuid4())
            ids = []
            start = time.monotonic()
            for offset in range(0, len(gold), width):
                lines = []
                for i, (_, q, a) in enumerate(gold[offset : offset + width], offset + 1):
                    lines.append(f"{i}. {q}")
                    if a:
                        lines.append("答：" + a)
                r = c.post(
                    "/api/v3/imports",
                    params=dict(model=mid, profile=profile, batch=batch, parallel=True, format_ai=True),
                    files={"file": (f"sample-{offset}.md", "\n".join(lines).encode(), "text/markdown")},
                )
                r.raise_for_status()
                ids.append(r.json()["id"])
            for jid in ids:
                process_job(jid)
            original = ai.ai_provider.generate
            mutex = threading.Lock()
            active = peak = 0

            def pinned(snapshot, *a, **kw):
                nonlocal active, peak
                if snapshot["provider"]["id"] != PROVIDER or snapshot["model_id"] != "gpt-6-luna":
                    raise RuntimeError("unexpected provider")
                with mutex:
                    active += 1
                    peak = max(active, peak)
                try:
                    return original(snapshot, *a, **kw)
                finally:
                    with mutex:
                        active -= 1

            ai.ai_provider.generate = pinned

            def lane():
                while ai.run_next():
                    pass

            with ThreadPoolExecutor(args.limit) as pool:
                list(pool.map(lambda _: lane(), range(args.limit)))
            elapsed = time.monotonic() - start
            with SessionLocal() as db:
                calls = list(db.scalars(select(Dispatch)))
                jobs = list(db.scalars(select(AIJob)))
                assert all(j.model_snapshot["provider"]["id"] == PROVIDER for j in jobs)
                timings = sorted(d.finished - d.started for d in calls if d.finished)
                actual = []
                for q in db.scalars(select(Content).where(Content.kind == "question")):
                    pair = db.execute(entries_stmt(q.id)).first()
                    actual.append(
                        (db.get(Category, q.category_id).name, q.title, pair[1].body_md if pair else "", True)
                    )
                for review in db.scalars(select(ImportReview)):
                    for d in review.drafts:
                        cat = db.get(Category, d["category_id"]) if d.get("category_id") else None
                        actual.append(
                            (cat.name if cat else d.get("new_category", ""), d["title"], d["answer"], False)
                        )
                expected = {normalized(q): (cat, normalized(a)) for cat, q, a in gold}
                matched = answer = empty = category = automatic = 0
                for cat, q, a, stored in sorted(actual, key=lambda x: not x[3]):
                    target = expected.pop(normalized(q), None)
                    if not target:
                        continue
                    matched += 1
                    correct = normalized(a) == target[1]
                    answer += int(correct and bool(target[1]))
                    empty += int(correct and not target[1])
                    category += int(cat == target[0])
                    automatic += int(stored and correct and cat == target[0])
                result = dict(
                    provider=PROVIDER,
                    model=model["model_id"],
                    case=args.case,
                    sha256=checksum,
                    round=args.round,
                    limit=args.limit,
                    files=len(ids),
                    peak=peak,
                    seconds=round(elapsed, 2),
                    expected=len(gold),
                    extracted=len(actual),
                    matched=matched,
                    with_answer=sum(bool(a) for _, _, a in gold),
                    paired=answer,
                    empty_preserved=empty,
                    category=category,
                    correct_automatic=automatic,
                    stored=sum(r[3] for r in actual),
                    calls=len(calls),
                    errors=dict(Counter(d.error for d in calls if d.error)),
                    states=dict(Counter(j.status for j in jobs)),
                    tokens=sum(
                        r.get("tokens") or 0 for j in jobs if not j.payload.get("children") for r in j.runs
                    ),
                    p50=round(timings[math.ceil(len(timings) * 0.5) - 1], 2) if timings else None,
                    p95=round(timings[math.ceil(len(timings) * 0.95) - 1], 2) if timings else None,
                    unassigned=sum(len(r.unassigned) for r in db.scalars(select(ImportReview))),
                    files_failed=sum(f.status == "failed" for f in db.scalars(select(ImportJob))),
                )
                print(json.dumps(result))
                if (
                    result["files_failed"]
                    or result["errors"]
                    or matched < len(gold) * 0.95
                    or matched < len(actual) * 0.95
                    or answer < result["with_answer"] * 0.95
                    or automatic < len(gold) * 0.9
                    or peak > args.limit
                ):
                    sys.exit(1)


if __name__ == "__main__":
    main()
