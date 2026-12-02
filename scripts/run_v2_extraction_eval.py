"""Run the private B/C comparison in a fresh directory, sending only the selected pages to api2."""

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-data", required=True, type=Path, help="Local application data directory")
    p.add_argument("--import-id", required=True, type=int)
    p.add_argument("--first-page", required=True, type=int)
    p.add_argument("--last-page", required=True, type=int)
    p.add_argument("--out", required=True, type=Path, help="New private output directory")
    p.add_argument(
        "--structured-only", action="store_true", help="Evaluate C without repeating ordinary text requests"
    )
    p.add_argument("--mode", choices=["standard", "fast", "precise"], default="standard")
    args = p.parse_args()
    if args.first_page < 1 or args.last_page < args.first_page or args.import_id < 1:
        p.error("Invalid page range or import ID")
    return args


def copy_source(src, dest, jid, first_page=None, last_page=None):
    with sqlite3.connect(dest / "workspace.sqlite3", uri=True) as conn:
        conn.execute("ATTACH ? AS src", ((src / "workspace.sqlite3").resolve().as_uri() + "?mode=ro",))
        row = conn.execute(
            "SELECT j.options, a.storage_key, a.sha256 FROM src.import_jobs j "
            "JOIN src.attachments a ON a.id=j.attachment_id WHERE j.id=? AND j.status='ready'",
            (jid,),
        ).fetchone()
        if row is None:
            raise ValueError("Source must be a parsed import awaiting review")
        options, key, digest = row
        version = json.loads(options)["document_version"]
        if not re.fullmatch(r"[a-f0-9]{32}", version) or Path(key).name != key:
            raise ValueError("Invalid source path")
        uploads = (src / "uploads").resolve(strict=True)
        attachment = (uploads / key).resolve(strict=True)
        ir_file = (uploads / f"import-{jid}/{version}.json").resolve(strict=True)
        if not all(p.is_relative_to(uploads) for p in (attachment, ir_file)):
            raise ValueError("Unsafe source path")
        with attachment.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("Original file no longer matches the registered hash")
        target = dest / "uploads"
        shutil.copyfile(attachment, target / key)
        parent = target / f"import-{jid}"
        parent.mkdir()
        shutil.copyfile(ir_file, parent / f"{version}.json")
        preview_status = {"verified": 0, "unavailable": 0}
        for page in json.loads(ir_file.read_text()).get("pages", []):
            number = page["page"]
            if (first_page and number < first_page) or (last_page and number > last_page):
                continue
            sha = page.get("preview_sha256")
            if sha is None:
                continue
            if not re.fullmatch(r"[a-f0-9]{64}", sha):
                raise ValueError("Invalid page preview hash")
            png = (ir_file.parent / (sha + ".png")).resolve()
            if not png.is_relative_to(uploads):
                raise ValueError("Unsafe preview path")
            if not png.is_file():
                preview_status["unavailable"] += 1
                continue
            with png.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                    raise ValueError("Page preview no longer matches the fixed IR")
            shutil.copyfile(png, parent / (sha + ".png"))
            preview_status["verified"] += 1
        conn.execute("INSERT INTO attachments SELECT * FROM src.attachments WHERE storage_key=?", (key,))
        # Older source snapshots predate worker attempt fencing; new columns use their database defaults.
        source_columns = {row[1] for row in conn.execute("PRAGMA src.table_info(import_jobs)")}
        columns = ",".join(
            row[1] for row in conn.execute("PRAGMA main.table_info(import_jobs)") if row[1] in source_columns
        )
        conn.execute(
            f"INSERT INTO import_jobs ({columns}) SELECT {columns} FROM src.import_jobs WHERE id=?", (jid,)
        )
    return preview_status


def write(path, value):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def main():
    a = parse_args()
    out = a.out.resolve()
    if not (a.source_data / "workspace.sqlite3").is_file():
        raise ValueError("Source database is missing")
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    dest = out / "runtime"
    os.environ["WORKSPACE_DATA_DIR"] = str(dest)
    os.environ["DATABASE_URL"] = "sqlite:///" + str(dest / "workspace.sqlite3")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app import ai, ai_config
    from app.ai_models import AIJob
    from app.ai_provider import ProviderError, generate
    from app.bootstrap import initialize_database
    from app.db import SessionLocal
    from app.ingestion import Analyze, analyze, get_review

    initialize_database()
    previews = copy_source(a.source_data, dest, a.import_id, a.first_page, a.last_page)
    with SessionLocal() as db:
        ai_config.put_private(db, "ai_registry", ai_config.local_registry().model_dump())
        db.commit()
        profile = ai.profile_for(db, "text", "local-model2")
        if profile["provider"]["id"] != "local-api2" or profile["model_id"] != "gpt-6-luna":
            raise ValueError("Expected authorized api2 Luna profile")
        jid = analyze(
            a.import_id,
            Analyze(first_page=a.first_page, last_page=a.last_page, mode=a.mode, model_id=profile["id"]),
            db,
        )["job_id"]
        j = db.get(AIJob, jid)
        if j.model_snapshot["provider"]["id"] != "local-api2":
            raise ValueError("Provider snapshot mismatch")
        units = j.units
        write(out / "primary-block-ids.json", [u["primary_block_ids"] for u in units])

    def plain(index):
        started = time.monotonic()
        try:
            data, usage = generate(
                profile,
                {
                    "system_prompt": "从题库资料中拆出面试题和对应的原始答案，题名照抄，不要生成新答案。返回 JSON {questions:[{title:string,answer:string}]}。",
                    "examples": [],
                },
                {"text": "\n".join(s for _, s in units[index]["blocks"])},
            )
            qs = data["questions"]
            if not isinstance(qs, list) or any(
                not isinstance(q, dict)
                or not isinstance(q.get("title"), str)
                or not isinstance(q.get("answer"), str)
                for q in qs
            ):
                raise ValueError("Invalid question shape")
            return {"questions": qs, "usage": usage}
        except (KeyError, ValueError, ProviderError) as e:
            return {
                "error": e.code if isinstance(e, ProviderError) else "invalid_result",
                "latency_ms": round((time.monotonic() - started) * 1000),
            }

    def structured():
        started = time.monotonic()
        while True:
            with SessionLocal() as db:
                j = db.get(AIJob, jid)
                if j.status == "failed":
                    attempts = sum(r["index"] == len(j.results) for r in j.runs)
                    if (
                        j.error_code
                        in {
                            "timeout",
                            "rate_limited",
                            "invalid_result",
                            "invalid_output",
                            "http_502",
                            "http_503",
                        }
                        and attempts < 3
                        and len(j.runs) < j.max_calls
                    ):
                        ai.control(jid, "retry", db)
                if j.status != "queued":
                    break
            ai.run_next()
        with SessionLocal() as db:
            j = db.get(AIJob, jid)
            report = {
                "range": [a.first_page, a.last_page],
                "preview_files": previews,
                "provider_id": j.model_snapshot["provider"]["id"],
                "model_id": j.model_snapshot["model_id"],
                "mode": a.mode,
                "reference_contract": j.units[0].get("reference_contract"),
                "prompt_version_id": j.prompt_version_id,
                "document_version": j.payload["document_version"],
                "status": j.status,
                "runs": j.runs,
                "units": len(units),
                "wall_s": round(time.monotonic() - started, 1),
                "error_code": j.error_code,
            }
            if j.status == "completed":
                review = get_review(a.import_id, db)
                covered = {bid for u in units for bid in u["primary_block_ids"]}
                report.update(
                    drafts=review["drafts"],
                    unassigned_count=len(covered.intersection(review["unassigned"])),
                    outside_range_count=len(set(review["unassigned"]) - covered),
                    unassigned=[b for b in review["unassigned"] if b in covered],
                    ignored=[b for b in review["ignored"] if b["id"] in covered],
                )
            write(out / "structured.json", report)
            return j.status

    if a.structured_only:
        if structured() != "completed":
            raise SystemExit("Structured evaluation interrupted; inspect private checkpoint")
        return

    with ThreadPoolExecutor(1) as ordered, ThreadPoolExecutor(3) as pool:
        c = ordered.submit(structured)
        results = [None] * len(units)
        futures = {pool.submit(plain, i): i for i in range(len(units))}
        for f in as_completed(futures):
            i = futures[f]
            results[i] = f.result()
            write(out / "plain.json", results)
        status = c.result()
    if status != "completed" or any("error" in r for r in results):
        raise SystemExit(
            "Partial evaluation; inspect the private checkpoint and score only available results"
        )


if __name__ == "__main__":
    main()
