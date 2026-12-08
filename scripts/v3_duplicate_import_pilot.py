"""Opt-in real-model import of synthetic near-duplicates into a disposable database."""

import argparse
import hashlib
import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/duplicate_pairs_holdout.json"
CASE_IDS = ("same-h03", "same-h09", "different-h01")
ANSWERS = (
    "MVCC 通过版本和快照支持并发读取。",
    "equals 的实现决定比较方式，== 比较引用或基本值。",
    "拥塞控制通过拥塞窗口等机制调节发送速率。",
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-api2", action="store_true", required=True)
    parser.add_argument("--api-file", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--semantic", action="store_true", help="Authorize sending synthetic existing titles and stems to the reviewer")
    parser.add_argument("--overflow", action="store_true", help="Add synthetic neighbours to exercise the review limit")
    args = parser.parse_args()
    if args.overflow and not args.semantic:
        parser.error("--overflow requires --semantic")
    fixture = json.loads(FIXTURE.read_text())
    cases = [next(row for row in fixture if row["id"] == key) for key in CASE_IDS]
    if [c["expected"] for c in cases] != ["same", "same", "different"] or any(
        not c.get("existing") or not c.get("candidate") for c in cases
    ):
        raise ValueError("Invalid synthetic pilot cases")
    with tempfile.TemporaryDirectory(prefix="margin-dedup-live-") as temp:
        os.environ.update(
            WORKSPACE_DATA_DIR=temp, DATABASE_URL=f"sqlite:///{temp}/test.sqlite3",
            WORKSPACE_TESTING="1", OCR_WORKER_ENABLED="0", AI_WORKER_ENABLED="0",
        )
        sys.path.insert(0, str(ROOT / "backend"))
        from fastapi.testclient import TestClient
        from sqlalchemy import select

        from app import ai, ai_config
        from app.ai_models import AIJob
        from app.bootstrap import initialize_database
        from app.config import DATA_DIR, DB_PATH
        from app.db import SessionLocal
        from app.main import app
        from app.ocr_worker import process_job

        if DATA_DIR != Path(temp).resolve() or DB_PATH != Path(temp).resolve() / "test.sqlite3":
            raise RuntimeError("The import pilot requires a disposable database and uploads")
        ai_config.LOCAL_API = args.api_file.resolve(strict=True)
        initialize_database()
        with TestClient(app) as client:
            def post(path, body):
                response = client.post("/api/" + path, json=body)
                response.raise_for_status()
                return response.json()

            client.headers["X-CSRF-Token"] = post("auth/setup", {
                "username": "evaluation", "password": secrets.token_urlsafe(24) + "Aa2!"
            })["csrf_token"]
            preview = post("ai/config/preview", {"source": "local"})
            registry = post("ai/config/confirm", {"source": "local", "preview_hash": preview["preview_hash"]})
            model = next(m for m in registry["models"] if m["provider_id"] == "local-api2")
            provider = next(p for p in registry["providers"] if p["id"] == "local-api2")
            endpoint = urlsplit(provider["base_url"])
            if (model["model_id"] != "gpt-6-luna" or endpoint.hostname not in ("localhost", "127.0.0.1", "::1")
                    or endpoint.port != 52011 or endpoint.path.rstrip("/") != "/v1"):
                raise RuntimeError("This pilot requires local-api2 at port 52011 with gpt-6-luna")
            originals = [post("content", {
                "kind": "question", "title": case["existing"], "answer": "原有独立答案。"
            }) for case in cases]
            if args.overflow:
                originals.extend(post("content", {
                    "kind": "question", "title": title, "answer": "原有独立答案。"
                }) for title in (
                    "TCP 如何实现拥塞控制？有哪些方法？",
                    "TCP 如何实现拥塞控制？主要机制？",
                    "TCP 如何实现拥塞控制？过程说明？",
                ))
            text = "\n\n".join(
                f"{i}. {case['candidate']}\n答：{answer}"
                for i, (case, answer) in enumerate(zip(cases, ANSWERS, strict=True), 1)
            ) + "\n\n4. Rust 中所有权是什么？\n答：值有唯一所有者，作用域结束时释放。"
            profile = client.get("/api/ai/config").json()["active_profiles"][model["id"]]
            response = client.post(
                "/api/v3/imports", params={
                    "model": model["id"], "profile": profile, "batch": str(uuid4()),
                    **({"reviewer": model["id"], "reviewer_profile": profile, "semantic_duplicates": True}
                       if args.semantic else {}),
                },
                files={"file": ("duplicate-pilot.md", text.encode(), "text/markdown")},
            )
            response.raise_for_status()
            jid = response.json()["id"]
            process_job(jid)
            generate = ai.ai_provider.generate

            def checked(snapshot, *a, **kw):
                if snapshot["provider"]["id"] != "local-api2" or snapshot["model_id"] != "gpt-6-luna":
                    raise RuntimeError("Unexpected model")
                return generate(snapshot, *a, **kw)

            ai.ai_provider.generate = checked
            start = time.monotonic()
            runs = 0
            while ai.run_next():
                runs += 1
                if runs > 40:
                    raise RuntimeError("Unexpected task count")
            response = client.get(f"/api/import/{jid}")
            response.raise_for_status()
            stored = [item["title"] for item in response.json().get("result_items", []) if item["kind"] == "question"]
            response = client.get(f"/api/v2/import/{jid}/review")
            response.raise_for_status()
            review = response.json()
            drafts = review.get("drafts", [])
            with SessionLocal() as db:
                jobs = list(db.scalars(select(AIJob)))
                receipts = [r for job in jobs for r in job.runs if "child" not in r]
                states = sorted({job.status for job in jobs})
            result = dict(
                provider="local-api2", model="gpt-6-luna", fixture_sha256=hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
                case_ids=CASE_IDS, seconds=round(time.monotonic() - start, 2), calls=len(receipts),
                tokens=sum(r.get("tokens") or 0 for r in receipts),
                calls_with_usage=sum(r.get("tokens") is not None for r in receipts), states=states,
                semantic_review=args.semantic,
                overflow_fixture=args.overflow,
                cases=[dict(
                    id=case["id"], held=any(case["candidate"] in d["title"] for d in drafts),
                    stored=any(case["candidate"] in title for title in stored),
                    reasons=next((d.get("auto_hold", {}).get("reasons", []) for d in drafts
                                  if case["candidate"] in d["title"]), []),
                    similar_overflow=next((d.get("similar_overflow", False) for d in drafts
                                           if case["candidate"] in d["title"]), False),
                ) for case in cases],
                control_stored=any("Rust 中所有权是什么" in title for title in stored),
                unassigned=len(review.get("unassigned", [])),
                originals_preserved=all(
                    client.get("/api/content/" + str(item["id"])).json()["answer"] == "原有独立答案。"
                    for item in originals
                ),
            )
    output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(output)
    print(output, end="")
    if not (result["originals_preserved"] and result["states"] == ["completed"]):
        raise SystemExit(1)
    if args.overflow:
        different = next(row for row in result["cases"] if row["id"] == "different-h01")
        if not (different["similar_overflow"] and different["held"] and not different["stored"]):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
