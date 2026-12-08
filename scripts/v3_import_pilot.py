"""Isolated opt-in api2 pilot with fixed synthetic and hash-verified public inputs."""

import argparse
import io
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import unicodedata
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import urlsplit

from evaluate_v2_extraction import score as score_ownership
from public_faq_fixture import (
    bind_reference,
    faq_manifest,
    faq_passed,
    load_fixture,
    score_faq,
    text_digest,
    without_chapter_spacing,
)

CODE_SAMPLE = "int* p = new int(10);\ndelete p;\ncout << *p;"
PDF_PROFILES = {
    "tables": "OPENINTRO_BOUNDARIES.json",
    "examples": "OPENINTRO_EXAMPLES.json",
    "visual-worksheet": "CS_UNPLUGGED_VISUAL.json",
    "graph-exam": "MIT_GRAPH_EXAM.json",
    "mit-final-exam": "MIT_6006_FINAL_EXAM.json",
    "mit-mixed-exam": "MIT_6006_MIXED_EXAM.json",
    "loc-scan": "LOC_CRAIG_SCAN.json",
    "stilwell-scan": "LOC_STILWELL_SCAN.json",
    "mit-math-2005": "MIT_MATH_2005_COLD.json",
    "mit-math-2005-upright": "MIT_MATH_2005_COLD.json",
    "mit-quiz3-raster": "MIT_QUIZ3_RASTER_COLD.json",
}


def python_sample(case):
    return "def f():\n    if True:\n        return 1" if case == "repair" else "def f():\n    return 1"


CASES = [
    ("Python 的生成器如何暂停执行？", "yield 保存执行位置。", "Python"),
    ("C++ 中 shared_ptr 如何共享所有权？", "通过控制块维护引用计数。", "C++"),
    ("C++ 的 RAII 是什么？", "", "C++"),
    ("Python 的浅拷贝与深拷贝有什么区别？", "浅拷贝复用嵌套对象。", "Python"),
]


def material(case):
    fixtures = Path(__file__).resolve().parents[1] / "tests/fixtures/generated"
    if case in ("markdown", "repair"):
        q = "下面的 C++ 程序最后一行有什么问题？"
        a = "访问了已经释放的对象。"
        q2 = "Python 中这个函数为什么返回 1？"
        a2 = "因为执行了 return 1。"
        raw = f"1. {q}\n{CODE_SAMPLE}\n答：{a}\n\n2. {q2}\n{python_sample(case)}\n答：{a2}"
        return "format.md", raw.encode(), [(q, a, "C++"), (q2, a2, "Python")]
    if case == "holdout":
        gold = [
            ("Go 的 defer 何时执行？", "在所在函数返回时执行。", "Go"),
            ("Go 中 nil channel 上的发送会怎样？", "会阻塞。", "Go"),
            ("TypeScript 中 unknown 与 any 的区别是什么？", "unknown 在使用前需要收窄。", "TypeScript"),
            ("TypeScript 如何表达只读数组？", "ReadonlyArray<T> 或 readonly T[]。", "TypeScript"),
            ("Redis 中缓存穿透和缓存击穿有什么区别？", "", "Redis"),
            ("Redis 的过期键一定会在到期瞬间删除吗？", "不一定，还涉及惰性删除和定期清理。", "Redis"),
            ("Python 中如何安全复制嵌套列表？", "可以使用 copy.deepcopy。", "Python"),
            (
                "Python 中为什么不应使用可变对象作默认参数？",
                "函数定义时求值，多次调用可能共享同一对象。",
                "Python",
            ),
            ("Which operation releases a Go mutex?", "Unlock.", "Go"),
            ("PostgreSQL 的 MVCC 解决了什么问题？", "", "PostgreSQL"),
            ("PostgreSQL 中 EXPLAIN ANALYZE 会实际执行 SQL 吗？", "会。", "PostgreSQL"),
            ("TypeScript 的 never 表示什么？", "不可能出现的值。", "TypeScript"),
        ]
        raw = "\n\n".join(
            str(i) + ". " + q + ("\n答：" + a if a else "") for i, (q, a, _) in enumerate(gold, 1)
        )
        return "holdout.md", raw.encode(), gold
    if case == "scan":
        return (
            "scan.pdf",
            (fixtures / "scan.pdf").read_bytes(),
            [
                ("什么是 RAII？", "资源获取即初始化。", "C++"),
                ("TCP 如何保证可靠传输？", "使用序号、确认和重传。", "计算机网络"),
                ("C++ 智能指针用于什么？", "管理对象生命周期。", "C++"),
            ],
        )
    if case == "hybrid":
        return (
            "hybrid-page.pdf",
            (fixtures / "hybrid-page.pdf").read_bytes(),
            [
                ("Q: What keeps a critical section exclusive?", "A mutex allows one holder.", None),
                ("Q: How do TCP peers signal received data?", "The receiver sends acknowledgments.", None),
                ("Q: How is an interrupted download resumed?", "Resume with an HTTP range request.", None),
            ],
        )
    if case == "spread":
        return (
            "spread.pdf",
            (fixtures / "review-spread.pdf").read_bytes(),
            [
                (
                    "How can a study note be recovered after closing the editor?",
                    "Restore the saved draft.",
                    None,
                ),
                ("Which key opens search?", "", None),
            ],
        )
    if case == "columns":
        from reportlab.pdfgen.canvas import Canvas

        buf = io.BytesIO()
        pdf = Canvas(buf, pagesize=(720, 480), invariant=1)
        pairs = [
            ("What is a Rust borrow?", "A temporary reference.", "Rust"),
            ("What does Rust move transfer?", "Ownership.", "Rust"),
            ("What is a Java monitor?", "A synchronization primitive.", "Java"),
            ("What is Java boxing?", "Conversion to a wrapper object.", "Java"),
        ]
        for i, (q, a, _) in enumerate(pairs):
            x = 26 + 350 * (i // 2)
            y = 430 - 170 * (i % 2)
            pdf.drawString(x, y, q)
            pdf.drawString(x, y - 30, "Answer: " + a)
        pdf.save()
        return "columns.pdf", buf.getvalue(), pairs
    if case == "code":
        pairs = [
            ("Python 如何交换两个变量？", "a, b = b, a", "Python"),
            ("二分查找的时间复杂度？", "$O(\\log n)$", None),
            ("What does Rust Option represent?", "", "Rust"),
        ]
        return "code.md", "\n".join(line for q, a, _ in pairs for line in [q, a] if line).encode(), pairs
    return "pilot.md", "\n".join(line for q, a, _ in CASES for line in [q, a] if line).encode(), CASES


def normalized(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", "", re.sub(r"^(?:\d+[.、]\s*|答[:：]\s*|answer:\s*)", "", text))


def textbook(path, profile="tables"):
    import hashlib

    from pypdf import PdfReader, PdfWriter

    filename = PDF_PROFILES[profile]
    gold = json.loads((Path(__file__).resolve().parents[1] / "docs/testing" / filename).read_text())
    if profile == "mit-math-2005-upright":
        gold["ir_text_sha256"] = gold["upright_ir_text_sha256"]
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != gold["source_sha256"]:
        raise ValueError("Only the pinned public textbook is allowed")
    reader = PdfReader(io.BytesIO(raw))
    if gold.get("exact_upload"):
        if gold["pages_pdf_1based"] != list(range(1, len(reader.pages) + 1)):
            raise ValueError("Exact upload requires the entire pinned PDF")
        return path.name, raw, gold
    writer = PdfWriter()
    for page in gold["pages_pdf_1based"]:
        writer.add_page(reader.pages[page - 1])
    buf = io.BytesIO()
    writer.write(buf)
    return "public-boundaries.pdf", buf.getvalue(), gold


def boundary_ids(case, field):
    span = case.get(field)
    if not span:
        return []
    ranges = span if isinstance(span[0], list) else [(case["page"], *span)]
    return [f"p{page:03}-b{i:03}" for page, start, end in ranges for i in range(start, end + 1)]


def validate_boundary_blocks(gold, blocks):
    expected = gold.get("ir_text_sha256")
    if not expected:
        return
    located = [(b["id"], b["raw_text"], b["extraction_method"]) for b in blocks]
    if text_digest(located) != expected:
        raise ValueError("The recognized source differs from the frozen PDF block map")
    claims = [bid for c in gold["cases"] for field in ("stem", "answer") for bid in boundary_ids(c, field)]
    shared = {bid for c in gold["cases"] for bid in boundary_ids(c, "required_context") + boundary_ids(c, "optional_stem")}
    reference_only = set(gold["reference_only"])
    if (
        len(claims) != len(set(claims)) or (set(claims) | shared) & reference_only
        or set(claims) | shared | reference_only != {bid for bid, _, _ in located}
    ):
        raise ValueError("The frozen PDF blocks must each be owned, shared or located in the reference appendix")


def score_boundaries(gold, rows):
    cases = []
    for case in gold["cases"]:
        stem, answer = boundary_ids(case, "stem"), boundary_ids(case, "answer")
        matching = [r for r in rows if r[0][:1] == stem[:1]]
        exact = len(matching) == 1
        optional = set(boundary_ids(case, "optional_stem"))
        cases.append(
            dict(
                number=case["number"],
                anchors=len(matching),
                stored=any(stored for _, _, stored in matching),
                stem=exact and [b for b in matching[0][0] if b not in optional] == stem,
                answer=exact and matching[0][1] == answer,
            )
        )
    return dict(
        expected=len(cases),
        extracted=len(rows),
        stored=sum(r[2] for r in rows),
        stored_exact=sum(c["stored"] and c["stem"] and c["answer"] for c in cases),
        cases=cases,
        exact=sum(c["stem"] and c["answer"] for c in cases),
        exact_stems=sum(c["stem"] for c in cases),
        exact_answers=sum(c["answer"] for c in cases),
        reference_leaks=sum(bool(set(q + a).intersection(gold["reference_only"])) for q, a, _ in rows),
        unsafe_stored=sum(c["stored"] and c["number"] in gold.get("manual_only", []) for c in cases),
    )


def drain_queue(run_next, has_queued, workers):
    idle_since = time.monotonic()
    active = set()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while True:
            if time.monotonic() - idle_since < 180 and has_queued():
                active.update(pool.submit(run_next) for _ in range(workers - len(active)))
            if not active:
                return
            completed, active = wait(active, return_when=FIRST_COMPLETED)
            progressed = [task.result() for task in completed]
            if any(progressed):
                idle_since = time.monotonic()
            elif time.monotonic() - idle_since < 180:
                time.sleep(0.35)


def provider_receipts(jobs):
    return [receipt for job in jobs for receipt in job.runs if "child" not in receipt]


def designated_api2(provider):
    try:
        url = urlsplit(provider.get("base_url", ""))
        return (
            provider.get("id") == "local-api2" and url.scheme == "http"
            and url.hostname in ("localhost", "127.0.0.1", "::1") and url.port == 52011
            and url.path.rstrip("/") == "/v1" and not url.username and not url.password
            and not url.query and not url.fragment
        )
    except (AttributeError, TypeError, ValueError):
        return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--live-api2", action="store_true", required=True)
    p.add_argument("--api-file", type=Path, required=True)
    p.add_argument("--evidence-dir", type=Path, help="Keep a fresh isolated run under this directory")
    p.add_argument("--python-only", action="store_true")
    p.add_argument("--workers", type=int, choices=(1, 2, 4, 8), default=1)
    p.add_argument("--audit", action="store_true")
    p.add_argument(
        "--replay-scan", action="store_true", help="Separate controlled alias and page replay check"
    )
    p.add_argument(
        "--case",
        choices=["basic", "scan", "hybrid", "spread", "columns", "code", "holdout", "markdown", "repair"],
        default="basic",
    )
    p.add_argument(
        "--boundary-pdf",
        type=Path,
        help="Use only the hash-verified source PDF pages in the selected fixture",
    )
    p.add_argument("--boundary-profile", choices=PDF_PROFILES, default="tables")
    p.add_argument("--table-vision", action="store_true")
    p.add_argument("--public-faq", nargs=2, metavar=("FIXTURE", "SOURCE"), help="Frozen public FAQ fixture and local source file")
    args = p.parse_args()
    if (args.table_vision or args.boundary_profile != "tables") and not args.boundary_pdf:
        p.error("Boundary options require --boundary-pdf")
    if (args.boundary_pdf or args.public_faq) and (args.replay_scan or args.case != "basic"):
        p.error("Choose a single fixture")
    if args.public_faq and (
        args.boundary_pdf
        or args.public_faq[0] not in faq_manifest()
    ):
        p.error("Choose one fixture from docs/testing/PUBLIC_FAQ_FIXTURES.json")
    if args.replay_scan and (args.case != "scan" or not args.python_only):
        p.error("--replay-scan requires --case scan --python-only")
    if args.public_faq:
        filename, raw, gold = load_fixture(args.public_faq[0], Path(args.public_faq[1]))
    elif args.boundary_pdf:
        filename, raw, gold = textbook(args.boundary_pdf, args.boundary_profile)
    else:
        filename, raw, gold = material(args.case)
    if args.evidence_dir:
        args.evidence_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="margin-pilot-", dir=args.evidence_dir, delete=args.evidence_dir is None
    ) as temp:
        if args.evidence_dir:
            print(f"Retained pilot workspace {temp}", file=sys.stderr)
        os.environ.update(
            WORKSPACE_DATA_DIR=temp,
            DATABASE_URL=f"sqlite:///{temp}/test.sqlite3",
            WORKSPACE_TESTING="1",
            OCR_WORKER_ENABLED="0",
            AI_WORKER_ENABLED="0",
        )
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from fastapi.testclient import TestClient
        from sqlalchemy import select

        from app import ai, ai_config
        from app.ai_models import AIJob
        from app.answer_models import AnswerEntry, AnswerRevision
        from app.config import DATA_DIR, DB_PATH
        from app.db import SessionLocal
        from app.main import app
        from app.models import Category, Content
        from app.ocr_worker import process_job

        isolated = Path(temp).resolve()
        if DATA_DIR != isolated or DB_PATH != isolated / "test.sqlite3":
            raise RuntimeError("The import pilot requires its own temporary database and uploads")
        ai_config.LOCAL_API = args.api_file.resolve(strict=True)
        from app.bootstrap import initialize_database

        initialize_database()
        with TestClient(app) as c:

            def post(path, **body):
                r = c.post("/api/" + path, json=body)
                r.raise_for_status()
                return r.json()

            c.headers["X-CSRF-Token"] = post(
                "auth/setup", username="evaluation", password=secrets.token_urlsafe(24) + "Aa2!"
            )["csrf_token"]
            preview = post("ai/config/preview", source="local")
            registry = post("ai/config/confirm", source="local", preview_hash=preview["preview_hash"])
            model = next(m for m in registry["models"] if m["provider_id"] == "local-api2")
            provider = next(p for p in registry["providers"] if p["id"] == "local-api2")
            if not designated_api2(provider):
                raise RuntimeError("The benchmark requires local-api2 at localhost:52011/v1")
            if (args.public_faq or args.boundary_pdf) and model["model_id"] != "gpt-6-luna":
                raise RuntimeError("The frozen public benchmark requires gpt-6-luna on local-api2")
            if args.workers > 1:
                c.put(
                    "/api/v3/ai/providers/local-api2/scheduling",
                    json=dict(expected_revision=0, limit=args.workers),
                ).raise_for_status()
            if args.python_only:
                from sqlalchemy import delete

                with SessionLocal() as db:
                    db.execute(delete(Category))
                    db.commit()
            post("categories", name="Python")
            if args.replay_scan:
                c.put("/api/ai/config/roles", json={"roles": {"text": model["id"]}}).raise_for_status()
                canonical = post("categories", name="计算机网络", aliases=["网络"])["id"]
            start = time.monotonic()
            from uuid import uuid4

            profile = c.get("/api/ai/config").json()["active_profiles"][model["id"]]
            uploaded = c.post(
                "/api/v3/imports",
                params=dict(
                    model=model["id"],
                    profile=profile,
                    parallel=args.workers > 1,
                    format_ai=bool(args.boundary_pdf or args.public_faq)
                    or args.case in ("markdown", "repair"),
                    batch=str(uuid4()),
                    **(dict(table_model=model["id"], table_profile=profile) if args.table_vision else {}),
                    **(
                        dict(reviewer=model["id"], reviewer_profile=profile, semantic_duplicates=True)
                        if args.audit else {}
                    ),
                ),
                files={
                    "file": (
                        filename,
                        raw,
                        {
                            ".pdf": "application/pdf",
                            ".txt": "text/plain",
                            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        }.get(Path(filename).suffix, "text/markdown"),
                    )
                },
            )
            uploaded.raise_for_status()
            jid = uploaded.json()["id"]
            process_job(jid)
            job_id = c.get(f"/api/v2/import/{jid}/review").json()["latest_extraction_job_id"]
            with SessionLocal() as db:
                if db.get(AIJob, job_id).model_snapshot["provider"]["id"] != "local-api2":
                    raise RuntimeError("Unexpected provider")
                if args.public_faq or (args.boundary_pdf and gold.get("ir_text_sha256")):
                    from app.document_ir import read_ir

                    source_blocks = read_ir(db, jid)["blocks"]
                    if args.public_faq:
                        gold = bind_reference(gold, raw, source_blocks)
                    else:
                        validate_boundary_blocks(gold, source_blocks)

            active = peak = 0
            lock = threading.Lock()
            generate = ai.ai_provider.generate

            def measured(snapshot, *args, **kwargs):
                nonlocal active, peak
                if not designated_api2(snapshot["provider"]) or snapshot["model_id"] != model["model_id"]:
                    raise RuntimeError("Unexpected provider or model")
                with lock:
                    active += 1
                    peak = max(peak, active)
                try:
                    return generate(snapshot, *args, **kwargs)
                finally:
                    with lock:
                        active -= 1

            ai.ai_provider.generate = measured

            def has_queued():
                with SessionLocal() as db:
                    jobs = db.execute(select(AIJob.status, AIJob.model_snapshot, AIJob.payload["joining"].as_boolean())).all()
                    if any(not designated_api2(snapshot["provider"]) for _, snapshot, _ in jobs):
                        raise RuntimeError("Unexpected provider")
                    return any(status == "queued" and not joining for status, _, joining in jobs)

            def drain():
                drain_queue(ai.run_next, has_queued, args.workers)

            drain()
            if args.boundary_pdf or args.public_faq:
                from app.v2_models import ImportReview, QuestionDocumentSource

                with SessionLocal() as db:
                    review = db.get(ImportReview, jid)
                    drafts = review.drafts if review else []
                    sources = list(
                        db.scalars(
                            select(QuestionDocumentSource)
                            .where(QuestionDocumentSource.import_id == jid)
                            .order_by(QuestionDocumentSource.id)
                        )
                    )
                    rows = [(r.question_block_ids, r.answer_block_ids, True) for r in sources]
                    rows.extend((d["question_block_ids"], d["answer_block_ids"], False) for d in drafts)
                    jobs = list(db.scalars(select(AIJob)))
                    runs = provider_receipts(jobs)
                    if args.public_faq:
                        from app.models import ImportJob

                        names = {c.id: c.name for c in db.scalars(select(Category))}
                        labels = [
                            names.get(db.get(Content, s.question_id).category_id, "") for s in sources
                        ] + [names.get(d["category_id"], d.get("new_category", "")) for d in drafts]
                        labeled_rows = [(*row, label) for row, label in zip(rows, labels, strict=True)]
                        score = score_faq(gold, labeled_rows)
                        completed = all(j.status == "completed" for j in jobs)
                        if gold.get("chapter_spacing"):
                            adjusted = score_faq(without_chapter_spacing(gold), labeled_rows)
                            adjusted.pop("cases")
                            score["chapter_spacing_adjusted"] = {**adjusted, "strict_gate": completed and faq_passed(adjusted)}
                        blocks = read_ir(db, jid)["blocks"]
                        answers = {c["stem"][0]: set(c["answer"]) for c in gold["cases"]}
                        ownership = score_ownership(
                            [(q[0] if q else "", a) for q, a, _ in rows], blocks, list(answers), answers
                        )
                        score.update(
                            case="public_faq",
                            fixture=args.public_faq[0],
                            sha256=gold["import_sha256"],
                            provider="local-api2",
                            model=model["model_id"],
                            audit=args.audit,
                            python_only=args.python_only,
                            seconds=round(time.monotonic() - start, 2),
                            workers=args.workers,
                            peak_in_flight=peak,
                            calls=len(runs),
                            reported_tokens=sum(r.get("tokens") or 0 for r in runs),
                            calls_with_usage=sum(r.get("tokens") is not None for r in runs),
                            states=dict(Counter(j.status for j in jobs)),
                            errors=dict(Counter(r["error_code"] for r in runs if r.get("error_code"))),
                            status=db.get(ImportJob, jid).status,
                            held=len(drafts),
                            unassigned=len(review.unassigned) if review else 0,
                            held_reasons=dict(
                                Counter(
                                    reason
                                    for d in drafts
                                    for reason in (d.get("auto_hold") or {}).get("reasons", [])
                                )
                            ),
                            ownership=ownership,
                            ranges=[dict(stem=q, answer=a, stored=stored) for q, a, stored in rows],
                        )
                        score["strict_gate"] = completed and faq_passed(score)
                        print(json.dumps(score))
                        raise SystemExit(0 if score["strict_gate"] else 1)
                    score = score_boundaries(gold, rows)
                    if gold.get("ir_text_sha256"):
                        by_head = {s.question_block_ids[0]: s for s in sources if s.question_block_ids}
                        with_context = []
                        safe_exact = 0
                        required = 0
                        manual_only = set(gold.get("manual_only", []))
                        for actual, expected in zip(score["cases"], gold["cases"], strict=True):
                            need = set(boundary_ids(expected, "required_context"))
                            required += bool(need)
                            head = boundary_ids(expected, "stem")[0]
                            if source := by_head.get(head):
                                captured = set(source.question_block_ids) | {
                                    bid for citation in source.citations for bid in citation["block_ids"]
                                }
                                if need and need <= captured:
                                    with_context.append(expected["number"])
                                if actual["stem"] and actual["answer"] and need <= captured and expected["number"] not in manual_only:
                                    safe_exact += 1
                        score.update(
                            context_required=required,
                            stored_with_required_context=with_context,
                            stored_exact_and_safe=safe_exact,
                        )
                    score.update(
                        table_vision=args.table_vision,
                        fixture=args.boundary_profile,
                        image_jobs=sum(bool(j.payload.get("send_tables")) for j in jobs),
                    )
                    from app.document_ir import read_ir

                    ir = read_ir(db, jid)
                    if "source_images" in gold:
                        score["source_images"] = [b["id"] for b in ir["blocks"] if b["kind"] == "image"]
                        score["source_images_match"] = score["source_images"] == gold["source_images"]
                    if "verified_scan_spaces" in gold:
                        observed = {(b["id"], i) for b in ir["blocks"] for i in b.get("scan_spaces", ())}
                        expected = {(bid, i) for bid, offsets in gold["verified_scan_spaces"].items() for i in offsets}
                        score.update(
                            verified_spaces=len(observed & expected),
                            expected_spaces=len(expected),
                            unverified_insertions=len(observed - expected),
                            scan_spacing_match=observed == expected,
                        )
                    score["worked_examples"] = len(ir.get("worked_examples", []))
                    score["table_images"] = len(
                        {b["table_image"] for b in ir["blocks"] if b.get("table_image")}
                    )
                    score["stored_table_images"] = sum(
                        q.body.count("页表格原图](/api/files/")
                        for q in db.scalars(select(Content).where(Content.kind == "question"))
                    )
                    from app.v2_models import FormatRevision

                    score["format_diagnostics"] = [
                        dict(decision=r.get("decision"), reason=r.get("reason", "")[:300])
                        for j in jobs
                        if j.kind == "format"
                        for r in j.results
                    ]
                    score["holds"] = (
                        [
                            dict(
                                id=d["id"],
                                hold=d.get("auto_hold"),
                                flags=d.get("flags", []),
                                issues=[i["code"] for i in db.get(FormatRevision, d["format_id"]).issues]
                                if d.get("format_id")
                                else [],
                            )
                            for d in review.drafts
                        ]
                        if review
                        else []
                    )
                    score["unassigned_ids"] = review.unassigned if review else []
                    score["ranges"] = [dict(stem=q, answer=a, stored=stored) for q, a, stored in rows]
                    score.update(
                        case="public_boundaries",
                        provider="local-api2",
                        model=model["model_id"],
                        audit=args.audit,
                        seconds=round(time.monotonic() - start, 2),
                        calls=len(runs),
                        tokens=sum(r["tokens"] for r in runs)
                        if all(r.get("tokens") is not None for r in runs)
                        else None,
                        unassigned=len(review.unassigned) if review else None,
                        states=dict(Counter(j.status for j in jobs)),
                        errors=dict(Counter(r["error_code"] for r in runs if r.get("error_code"))),
                    )
                    print(json.dumps(score))
                    if not (
                        score["exact"] == score["expected"] == score["extracted"]
                        and not (score["reference_leaks"] or score["unsafe_stored"])
                        and score.get("source_images_match", True)
                        and score.get("scan_spacing_match", True)
                        and all(j.status == "completed" for j in jobs)
                    ):
                        raise SystemExit(1)
                return
            if args.replay_scan:

                def get(path):
                    r = c.get("/api/" + path)
                    r.raise_for_status()
                    return r.json()

                original = get(f"v2/import/{jid}/review")
                before = get(f"import/{jid}")["result_ids"]
                clone = post(
                    f"v3/imports/{jid}/reanalyze",
                    document_version=original["document_version"],
                    expected_revision=original["version"],
                    first_page=1,
                    last_page=1,
                    model_id=model["id"],
                    profile=profile,
                    mode="standard",
                    operation=str(uuid4()),
                )["import_id"]
                drain()
                review = get(f"v2/import/{clone}/review")
                target = next(d for d in review["drafts"] if "TCP" in d["title"])
                task = post(
                    f"v3/imports/{clone}/classify",
                    candidate=target["id"],
                    revision=review["version"],
                    profile=profile,
                    operation=str(uuid4()),
                )["job_id"]
                drain()
                assert get(f"v2/import/{clone}/review")["drafts"] == review["drafts"]
                result = post(f"v3/imports/{clone}/classify/{task}/adopt")
                assert result["category_id"] == canonical
                assert (
                    get(f"import/{clone}")["result_ids"] == []
                    and get(f"import/{jid}")["result_ids"] == before
                )
                after = next(d for d in get(f"v2/import/{clone}/review")["drafts"] if d["id"] == target["id"])
                assert all(
                    after[k] == target[k]
                    for k in ("title", "answer", "format_id", "question_block_ids", "answer_block_ids")
                )
                with SessionLocal() as db:
                    calls = [r for j in db.scalars(select(AIJob)) for r in j.runs]
                print(
                    json.dumps(
                        dict(
                            case="controlled_alias_replay",
                            provider="local-api2",
                            model=model["model_id"],
                            original_stored=len(before),
                            copy_candidates=len(review["drafts"]),
                            copy_stored=0,
                            canonical_reused=True,
                            source_preserved=True,
                            calls=len(calls),
                            tokens=sum(r.get("tokens") or 0 for r in calls),
                            seconds=round(time.monotonic() - start, 2),
                        )
                    )
                )
                return
            with SessionLocal() as db:
                job = db.get(AIJob, job_id)
                results = []
                for note in db.scalars(select(Content).where(Content.kind == "question")):
                    answer = (
                        db.scalar(
                            select(AnswerRevision.body_md)
                            .join(AnswerEntry)
                            .where(AnswerEntry.question_id == note.id)
                        )
                        or ""
                    )
                    results.append((note.title, answer, db.get(Category, note.category_id).name))
                from app.common import taxonomy_key as key
                from app.v2_models import ImportReview

                review = db.get(ImportReview, jid)
                pending = [(d["title"], d["answer"], None) for d in review.drafts] if review else []
                all_rows = results + pending

                def matches(rows, fields):
                    def values(items):
                        return Counter(tuple(normalized(v) for v in item[:fields]) for item in items)

                    return sum((values(rows) & values(gold)).values())

                categories = {normalized(q): key(k) for q, a, k in gold if k}
                matched = matches(all_rows, 1)
                correct = matches(all_rows, 2)
                calls = [r for j in db.scalars(select(AIJob)) for r in j.runs]
                if review:
                    print(
                        json.dumps(
                            [
                                {
                                    k: d.get(k)
                                    for k in (
                                        "title",
                                        "flags",
                                        "new_category",
                                        "category_id",
                                        "certainty",
                                        "rationale",
                                        "audit",
                                    )
                                }
                                for d in review.drafts
                            ],
                            ensure_ascii=False,
                        )
                    )
                summary = dict(
                    provider="local-api2",
                    model=model["model_id"],
                    case=args.case,
                    audit=args.audit,
                    status=job.status,
                    error=job.error_code,
                    seconds=round(time.monotonic() - start, 1),
                    calls=len(calls),
                    tokens=sum(r["tokens"] for r in calls)
                    if all(r.get("tokens") is not None for r in calls)
                    else None,
                    initial="python-only" if args.python_only else "seeded",
                    expected=len(gold),
                    extracted=len(all_rows),
                    matched=matched,
                    correct_pairs=correct,
                    automatic=len(results),
                    correct_automatic=matches(results, 2),
                    category_expected=len(categories),
                    category_correct=sum(key(k) == categories.get(normalized(q)) for q, a, k in results),
                    pending=len(pending),
                    unassigned=len(review.unassigned) if review else None,
                )
                summary["category_misses"] = [
                    dict(title=q, actual=k)
                    for q, a, k in results
                    if normalized(q) in categories and key(k) != categories[normalized(q)]
                ]

                # Keep the original strict metric. Also report exact source text after
                # removing only the inline delimiters around a whole type expression.
                def visible_answer(value):
                    return re.sub(r"`([A-Za-z]+<[A-Za-z]+>)`", r"\1", value)

                summary["inline_code_pairs"] = matches([(q, visible_answer(a), k) for q, a, k in all_rows], 2)
                if args.case == "hybrid":
                    from app.v2_models import QuestionDocumentSource

                    sources = {
                        tuple(row.question_block_ids): tuple(row.answer_block_ids)
                        for row in db.scalars(
                            select(QuestionDocumentSource).where(QuestionDocumentSource.import_id == jid)
                        )
                    }
                    expected = {
                        ("p001-b001",): ("p001-b002",),
                        ("p001-b003",): ("p001-b004",),
                        ("p001-b005",): ("p002-b001",),
                    }
                    summary["exact_stored_sources"] = sum(sources.get(q) == a for q, a in expected.items())
                    summary["cross_page_answer_exact"] = sources.get(("p001-b005",)) == ("p002-b001",)
                if args.case in ("markdown", "repair"):
                    bodies = {
                        normalized(q.title): q.body
                        for q in db.scalars(select(Content).where(Content.kind == "question"))
                    }
                    summary["preserved_fenced"] = sum(
                        bool(
                            re.search(
                                r"(?m)^`{3,}[^\n]*\n" + re.escape(src) + r"\n`{3,}\s*$",
                                bodies.get(normalized(question), ""),
                            )
                        )
                        for (question, _, _), src in zip(
                            gold, [CODE_SAMPLE, python_sample(args.case)], strict=True
                        )
                    )
                    summary["wrap_edits"] = sum(
                        e.get("operation") == "wrap_code"
                        for j in db.scalars(select(AIJob))
                        if j.kind == "format"
                        for r in j.results
                        for e in r.get("edits", [])
                    )
                    summary["format_jobs"] = sum(
                        j.kind == "format" and j.status == "completed" for j in db.scalars(select(AIJob))
                    )
                print(json.dumps(summary, ensure_ascii=False))
                if (
                    (
                        args.case in ("markdown", "repair")
                        and (summary["preserved_fenced"] != 2 or summary["format_jobs"] != 2)
                    )
                    or (args.case == "hybrid" and summary["exact_stored_sources"] != len(gold))
                    or (args.case == "repair" and not summary["wrap_edits"])
                    or job.status != "completed"
                    or correct != len(gold)
                    or matched != len(all_rows)
                    or len(results) < 0.9 * len(gold)
                    or summary["category_correct"] != len(categories)
                ):
                    raise SystemExit(1)


if __name__ == "__main__":
    main()
