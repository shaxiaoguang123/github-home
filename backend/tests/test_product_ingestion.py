"""Exercise review and commit with real SQLite + local parser; no network model is required."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app import ai_config, ingestion
from app.ai_models import AIJob
from app.answer_models import AnswerEntry
from app.document_ir import read_ir, save_ir
from app.models import Attachment, Content, ImportJob
from app.ocr_worker import process_job
from app.v2_models import ImportReview, QuestionDocumentSource


@pytest.fixture
def material(admin_client, db):
    jid = admin_client.post(
        "/api/import", files={"file": ("questions.txt", b"original", "text/plain")}
    ).json()["id"]
    process_job(jid)
    job = db.get(ImportJob, jid)
    a = db.get(Attachment, job.attachment_id)
    pages = [
        {
            "number": 1,
            "method": "text",
            "text": "1. Which network layers are tested?\nA. Transport\nB. Application\n2. Which lock guards this state?",
        },
        {
            "number": 2,
            "method": "ocr",
            "text": "Answers\n1. Both layers.",
            "blocks": [{"text": "Answers"}, {"text": "1. Both layers.", "confidence": 0.62}],
        },
        {"number": 3, "method": "text", "text": "3. Explain this loop.\n    while ready:\n        yield x"},
    ]
    version = save_ir(jid, a.sha256, pages, a.id)
    job.options = {**job.options, "document_version": version}
    db.commit()
    return jid, read_ir(db, jid)


def produce(db, jid, ir, from_page, to_page, results, version=0):
    # Separate units exercise cross-chunk ownership independently of provider variability.
    chunks = [ingestion.chunk_units(ir, [], "standard", p, p)[0] for p in range(from_page, to_page + 1)]
    job = SimpleNamespace(
        payload={"import_id": jid, "document_version": ir["document_version"], "expected_revision": version},
        units=chunks,
    )
    ingestion.finish_extraction(db, job, results)
    db.commit()
    return ingestion.get_review(jid, db)


def test_separate_answers_options_and_unanswered_source_survive_confirm(admin_client, db, material):
    jid, ir = material
    ids = [b["id"] for b in ir["blocks"]]
    reviewed = produce(
        db,
        jid,
        ir,
        1,
        2,
        [
            {
                "questions": [
                    {"question": ids[0], "stem": [{"start": ids[1], "end": ids[2]}]},
                    {"question": ids[3]},
                ]
            },
            {
                "questions": [{"question": ids[0], "answers": [{"start": ids[5], "end": ids[5]}]}],
                "ignored": [{"start": ids[4], "end": ids[4], "reason": "chapter"}],
            },
        ],
    )
    first, second = reviewed["drafts"]
    assert first["question_block_ids"] == ids[:3]
    assert first["answer_block_ids"] == [ids[5]]
    assert {"answer_mismatch", "ocr_uncertain"} <= set(first["flags"])
    assert second["source_answer_status"] == "missing"
    assert reviewed["unassigned"] == ids[6:]
    path = f"/api/import/{jid}/confirm"
    body = {
        "expected_draft_revision": reviewed["version"],
        "idempotency_key": "batch",
        "items": [{"draft_id": d["id"], "action": "create_question"} for d in reviewed["drafts"]],
    }
    commit = admin_client.post(path, json=body)
    assert commit.status_code == 200, commit.text
    assert admin_client.post(path, json=body).json() == commit.json()
    first_id, second_id = commit.json()["created_question_ids"]
    assert db.get(Content, first_id).body.splitlines() == [b["raw_text"] for b in ir["blocks"][1:3]]
    assert db.scalar(select(func.count(AnswerEntry.id))) == 1
    assert db.scalar(select(func.count(QuestionDocumentSource.id))) == 2
    for qid, qids, aids, pages in [(first_id, ids[:3], [ids[5]], [1, 2]), (second_id, [ids[3]], [], [1])]:
        result = admin_client.get(f"/api/answers/{qid}/document-sources").json()
        assert result["total"] == 1
        source = result["items"][0]
        assert (source["question_block_ids"], source["answer_block_ids"], source["pages"]) == (
            qids,
            aids,
            pages,
        )
        assert source["document_version"] == ir["document_version"]
    details = admin_client.get(f"/api/import/{jid}").json()
    assert [(x["id"], x["kind"]) for x in details["result_items"]] == [
        (first_id, "question"),
        (second_id, "question"),
    ]
    assert details["status"] == "ready"
    snapshot = admin_client.get(f"/api/v2/import/{jid}/review").json()
    conflict = admin_client.post(
        f"/api/v2/import/{jid}/analyze",
        json={"first_page": 1, "last_page": 1, "expected_revision": snapshot["version"]},
    )
    assert conflict.status_code == 409
    db.expire_all()
    tail = produce(
        db,
        jid,
        ir,
        3,
        3,
        [{"questions": [{"question": ids[6], "stem": [{"start": ids[7], "end": ids[8]}]}]}],
        snapshot["version"],
    )
    assert tail["unassigned"] == [] and tail["drafts"][0]["question_block_ids"] == ids[6:]
    linked = admin_client.post(
        path,
        json={
            "expected_draft_revision": tail["version"],
            "idempotency_key": "link",
            "items": [{"draft_id": ids[6], "action": "link_existing", "target_question_id": second_id}],
        },
    )
    assert linked.status_code == 200, linked.text
    assert admin_client.get(f"/api/import/{jid}").json()["status"] == "imported"
    sources = admin_client.get(f"/api/answers/{second_id}/document-sources?limit=1").json()
    assert sources["total"] == 2 and sources["items"][0]["question_block_ids"] == ids[6:]
    assert db.scalar(select(func.count(AnswerEntry.id))) == 1


def test_reanalysis_keeps_previous_pages_reclaims_model_ignored_and_rejects_split_draft(
    admin_client, db, material
):
    jid, ir = material
    ids = [b["id"] for b in ir["blocks"]]
    old = produce(
        db, jid, ir, 2, 2, [{"questions": [], "ignored": [{"start": ids[4], "end": ids[5], "reason": "toc"}]}]
    )
    created = admin_client.patch(
        f"/api/v2/import/{jid}/review",
        json={
            "expected_draft_revision": old["version"],
            "drafts": [
                {
                    "id": "manual",
                    "title": "My checked title",
                    "question_block_ids": [ids[3]],
                    "answer_block_ids": [ids[5]],
                    "answer": "Checked",
                }
            ],
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["ignored"] == [{"id": ids[4], "reason": "toc"}]
    assert created.json()["review_effort"]["saves"] == 1
    assert created.json()["review_effort"]["blocks_reassigned"] == 2
    db.expire_all()
    kept = produce(db, jid, ir, 3, 3, [{"questions": [{"question": ids[6]}]}], created.json()["version"])
    assert kept["drafts"][0]["title"] == "My checked title"
    with pytest.raises(HTTPException) as error:
        ingestion.check_scope(db.get(ImportReview, jid), {ids[4], ids[5]}, False)
    assert error.value.status_code == 409
    assert (
        admin_client.post(
            f"/api/v2/import/{jid}/analyze", json={"first_page": 4, "expected_revision": kept["version"]}
        ).status_code
        == 422
    )


def test_launch_reuses_active_job_and_reports_it_before_first_review(admin_client, db, material):
    jid, ir = material
    model = {"id": "sample", "provider_id": "fixture", "model_id": "fixture"}
    provider = {
        "id": "fixture",
        "name": "fixture",
        "protocol": "openai_compatible",
        "base_url": "http://localhost:9951",
        "credential_ref": "none",
    }
    ai_config.put_private(
        db, "ai_registry", {"providers": [provider], "models": [model], "roles": {"text": "sample"}}
    )
    db.commit()
    path = f"/api/v2/import/{jid}"
    assert admin_client.get(path + "/review").json()["latest_extraction_job_id"] is None
    body = {"first_page": 1, "last_page": 1}
    one = admin_client.post(path + "/analyze", json=body)
    assert one.status_code == 200, one.text
    assert admin_client.post(path + "/analyze", json=body).json() == one.json()
    assert admin_client.get(path + "/review").json()["latest_extraction_job_id"] == one.json()["job_id"]
    assert admin_client.post(path + "/analyze", json={"first_page": 2, "last_page": 2}).status_code == 409
    assert db.scalar(select(func.count(AIJob.id))) == 1


def test_similar_candidates_never_preselect_a_question(admin_client, db):
    text = "How does the operating system schedule network requests?"
    qid = admin_client.post("/api/content", json={"kind": "question", "title": text}).json()["id"]
    rows = ingestion.mark_duplicates(db, [{"title": text}, {"title": text.replace("network", "network I/O")}])
    assert rows[0]["duplicate_id"] == qid and rows[1]["duplicate_id"] is None
    assert rows[1]["similar_questions"] == [{"id": qid, "title": text}]
    assert ingestion.mark_duplicates(db, [{"title": "C#"}])[0]["similar_questions"] == []


def test_opposite_operator_questions_are_similar_but_not_exact_matches(admin_client, db):
    title = "What happens when x == 0?"
    qid = admin_client.post("/api/content", json={"kind": "question", "title": title}).json()["id"]
    candidate, = ingestion.mark_duplicates(db, [{"title": "What happens when x != 0?"}])
    assert candidate["duplicate_id"] is None
    assert candidate["similar_questions"] == [{"id": qid, "title": title}]
    assert "duplicate_candidate" in candidate["flags"]


def test_same_visible_heading_with_different_anchors_is_a_review_candidate(admin_client, db):
    title = "### GIL? {#first}"
    qid = admin_client.post("/api/content", json={"kind": "question", "title": title}).json()["id"]
    candidate, = ingestion.mark_duplicates(db, [{"title": "### GIL? {#second}"}])
    assert candidate["duplicate_id"] is None
    assert candidate["similar_questions"] == [{"id": qid, "title": title}]
    assert "duplicate_candidate" in candidate["flags"]


def test_candidate_recall_keeps_rephrasing_when_a_closer_distractor_exists(admin_client, db):
    from app.models import Content

    names = [
        "Redis 缓存穿透有哪些解决方法 webkit？",
        "如何应对 Redis 的缓存穿透 webkit？",
        "Redis 缓存穿透有哪些解决方法 chromium？",
        *[f"Unrelated chromium item {i}" for i in range(4)],
    ]
    questions = [Content(kind="question", title=title) for title in names]
    db.add_all(questions)
    db.flush()
    candidate, = ingestion.mark_duplicates(db, [{"title": "如何应对 Redis 的缓存穿透 chromium？"}])
    assert candidate["duplicate_id"] is None
    assert questions[2].id in {row["id"] for row in candidate["similar_questions"]}
    assert questions[1].id in {row["id"] for row in candidate["similar_questions"]}


def test_similar_candidates_are_found_when_all_postings_are_common(admin_client, db):
    from app.models import Content

    questions = [Content(kind="question", title=f"Explain shared database lock timeout case {n}") for n in range(140)]
    db.add_all(questions)
    db.flush()
    (candidate,) = ingestion.mark_duplicates(db, [{"title": "Explain shared database lock timeout case"}])
    assert candidate["duplicate_id"] is None
    assert "duplicate_candidate" in candidate["flags"]
    assert candidate["similar_overflow"]
    assert [item["id"] for item in candidate["similar_questions"]] == [q.id for q in questions[:3]]
    (excluded,) = ingestion.mark_duplicates(
        db, [{"title": "Explain shared database lock timeout case"}], same_batch_ids=[questions[0].id]
    )
    assert [item["id"] for item in excluded["similar_questions"]] == [q.id for q in questions[1:4]]
    assert excluded["similar_overflow"]


def test_sources_are_private_and_require_a_question(client):
    assert client.get("/api/answers/1/document-sources").status_code == 401


def test_page_inspection_requires_transfer_consent_and_verifies_references(admin_client, db, material):
    import io

    from PIL import Image

    from app.config import UPLOAD_DIR
    from app.document_ir import save_preview

    jid, ir = material
    folder = UPLOAD_DIR / f"import-{jid}"
    stream = io.BytesIO()
    Image.new("RGB", (100, 80)).save(stream, format="PNG")
    digest = save_preview(folder, stream.getvalue())
    pages = [{"number": 1, "method": "ocr", "text": "", "width": 100, "height": 80, "preview_sha256": digest}]
    version = save_ir(jid, ir["file_sha256"], pages, ir["attachment_id"])
    orig = db.get(ImportJob, jid)
    orig.options = {**orig.options, "document_version": version}
    ai_config.put_private(
        db,
        "ai_registry",
        {
            "providers": [
                {
                    "id": "fixture",
                    "name": "local",
                    "protocol": "openai_compatible",
                    "base_url": "http://localhost:9951",
                    "credential_ref": "none",
                }
            ],
            "models": [{"id": "m", "provider_id": "fixture", "model_id": "m"}],
            "roles": {"vision": "m"},
        },
    )
    db.commit()
    path = f"/api/v2/import/{jid}"
    scope = {"document_version": version, "page": 1}
    assert admin_client.post(path + "/inspect-page", json=scope).status_code == 422
    assert (
        admin_client.post(path + "/inspect-page", json={**scope, "allow_page_image": False}).status_code
        == 422
    )
    scope["allow_page_image"] = True
    assert admin_client.post(path + "/inspect-page", json={**scope, "page": 2}).status_code == 422
    ok = admin_client.post(path + "/inspect-page", json=scope)
    assert ok.status_code == 200, ok.text
    task_id = ok.json()["job_id"]
    assert admin_client.get(path + "/review").json()["latest_page_inspection_ids"] == {"1": task_id}
    job = db.get(AIJob, task_id)
    # Old page-inspection jobs predate focus and block scoping.
    job.payload = {k: v for k, v in job.payload.items() if k not in {"focus", "block_id"}}
    db.commit()
    query = {"page": 1, "document_version": version}
    assert admin_client.get(path + "/inspect-page", params=query).json()["job_id"] == task_id
    for extra in [{"focus": "table"}, {"block_id": "p001-b001"}, {"document_version": "f" * 32}]:
        assert admin_client.get(path + "/inspect-page", params={**query, **extra}).json()["job_id"] is None
    unit = job.units[0]
    assert unit["source"] == [] and unit["image_jpeg"] and unit["preview_sha256"] == digest
    from app.ai_business import apply_unit

    item = {"issue": "unreadable", "note": "Check the glyph in the source.", "block_id": None}
    for page, block in [(2, None), (1, "p002-b001")]:
        with pytest.raises(ValueError, match="invalid_vision_reference"):
            apply_unit(db, job, 0, {"page": page, "findings": [{**item, "block_id": block}]})
    result = {"page": 1, "findings": [item]}
    apply_unit(db, job, 0, result)
    assert result["preview_sha256"] == digest and "第 1 页" in result["body_md"]
    assert db.scalar(select(func.count(Content.id))) == 0 and db.get(ImportReview, jid) is None
    (folder / (digest + ".png")).write_bytes(b"changed")
    assert admin_client.post(path + "/inspect-page", json=scope).status_code == 409


def test_finishing_unassigned_only_remainder_closes_the_job(admin_client, db, material):
    jid, ir = material
    bid = ir["blocks"][0]["id"]
    reviewed = produce(db, jid, ir, 1, 1, [{"questions": [{"question": bid}]}])
    body = {
        "expected_draft_revision": reviewed["version"],
        "idempotency_key": "batch",
        "items": [{"draft_id": bid, "action": "create_question"}],
    }
    assert admin_client.post(f"/api/import/{jid}/confirm", json=body).status_code == 200
    path = f"/api/v2/import/{jid}/review"
    left = admin_client.get(path).json()
    assert not left["drafts"] and left["unassigned"]
    res = admin_client.patch(
        path,
        json={
            "expected_draft_revision": left["version"],
            "drafts": [],
            "ignored_block_ids": left["unassigned"],
        },
    )
    assert res.status_code == 200, res.text
    assert admin_client.get(f"/api/import/{jid}").json()["status"] == "imported"


def test_concurrent_confirmation_replays_same_receipt(db, material):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.db import SessionLocal

    jid, ir = material
    key = ir["blocks"][0]["id"]
    rev = produce(db, jid, ir, 1, 1, [{"questions": [{"question": key}]}])
    data = ingestion.Confirm.model_validate(
        {
            "expected_draft_revision": rev["version"],
            "idempotency_key": "same",
            "items": [{"draft_id": key, "action": "create_question"}],
        }
    )
    ready = Barrier(2)

    def write():
        with SessionLocal() as session:
            ready.wait(5)
            return ingestion.confirm(session, jid, data)

    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(write) for _ in range(2)]
        left, right = (f.result() for f in calls)
    assert left == right and len(left["created_question_ids"]) == 1
    assert db.scalar(select(func.count(QuestionDocumentSource.id))) == 1


def test_precise_layout_matches_immutable_ir_geometry():
    ir = {
        "document_version": "v",
        "blocks": [
            {
                "id": "p001-b004",
                "page": 1,
                "kind": "code",
                "chapter_path": [],
                "raw_text": "    value=x",
                "confidence": 0.74,
                "regions": [{"polygon": [[0.3, 0.1], [0.4, 0.1], [0.4, 0.2], [0.3, 0.2]]}],
            }
        ],
    }
    unit = ingestion.chunk_units(ir, [], "precise")[0]
    assert unit["layout"] == [["p001-b004", "code", [0.3, 0.1, 0.4, 0.2], 0.74]]
    assert unit["blocks"] == [("p001-b004", "    value=x")]
    assert "layout" not in ingestion.chunk_units(ir, [], "standard")[0]


def test_repair_respects_page_position_question_boundaries_and_unanswered_items():
    from app.question_extraction import suggest_answer_gaps, verified_margin

    def b(n, text, y, page=1):
        return {
            "id": f"p{page:03}-b{n:03}",
            "page": page,
            "raw_text": text,
            "regions": [{"polygon": [[0.4, y], [0.6, y], [0.6, y + 0.01]]}],
        }

    blocks = [
        b(1, "Why?", 0.20),
        b(2, "Observed answer", 0.25),
        b(3, "A forgotten step", 0.3),
        b(4, "More answer", 0.36),
        b(5, "1", 0.05),
        b(6, "Next question?", 0.6),
        b(7, "No known owner", 0.7),
        b(8, "Last question?", 0.8),
    ]
    ids = [v["id"] for v in blocks]
    assert verified_margin(b(50, "1", 0.95), "footer")
    assert not verified_margin(b(3, "9", 0.5), "header") and not verified_margin(b(5, "•", 0.5), "footer")
    rows = [
        {"id": ids[0], "question_block_ids": ids[:1], "answer_block_ids": [ids[1], ids[3]]},
        {"id": ids[5], "question_block_ids": [ids[5]], "answer_block_ids": []},
        {"id": ids[7], "question_block_ids": [ids[7]], "answer_block_ids": []},
    ]
    suggest_answer_gaps(rows, blocks, {ids[2], ids[4], ids[6]})
    assert [(g["block_ids"], g["reason"]) for g in rows[0]["gap_suggestions"]] == [
        ([ids[2]], "inside_answer"),
        ([ids[4]], "check_layout"),
    ]
    assert "gap_suggestions" not in rows[1]
    assert rows[0]["answer_block_ids"] == [ids[1], ids[3]]
    blocks[2]["raw_text"] = "Is this a separate exercise?"
    suggest_answer_gaps(rows, blocks, {ids[2]})
    assert rows[0]["gap_suggestions"][0]["reason"] == "possible_question"


def test_evaluation_samples_only_use_confirmed_source_text(admin_client, db, material, monkeypatch):
    from app import ai, ai_provider
    from app.models import utcnow

    c = admin_client
    jid, ir = material
    ids = [b["id"] for b in ir["blocks"]]
    review = produce(
        db,
        jid,
        ir,
        1,
        2,
        [
            {
                "questions": [
                    {"question": ids[0], "stem": [{"start": ids[1], "end": ids[2]}]},
                    {"question": ids[3]},
                ]
            },
            {"questions": [{"question": ids[0], "answers": [{"start": ids[5], "end": ids[5]}]}]},
        ],
    )
    base = "/api/ai/evaluation"
    assert c.get(base + "/sources").json()["total"] == 0
    receipt = c.post(
        f"/api/import/{jid}/confirm",
        json={
            "expected_draft_revision": review["version"],
            "idempotency_key": "sample",
            "items": [{"draft_id": d["id"], "action": "create_question"} for d in review["drafts"]],
        },
    ).json()
    first, second = receipt["created_question_ids"]
    db.get(Content, first).personal_notes = "PRIVATE_NOTE"
    db.commit()
    [source] = c.get(base + "/sources").json()["items"]
    assert source["import_id"] == jid and source["questions"] == 2
    params = {"import_id": jid, "document_version": ir["document_version"]}
    sample = c.get(base + "/sample", params=params).json()["sample"]
    assert [b[0] for b in sample["inputs"]["blocks"]] == [*ids[:4], ids[5]]
    assert "PRIVATE_NOTE" not in str(sample)
    assert sample["expected"]["questions"] == [
        {"question": ids[0], "answers": [ids[5]]},
        {"question": ids[3], "answers": []},
    ]
    page = c.get(base + "/sample", params={**params, "offset": 1, "limit": 1}).json()
    assert page["total"] == 2 and [b[0] for b in page["sample"]["inputs"]["blocks"]] == [ids[3]]
    assert c.get(base + "/sample", params={**params, "document_version": "0" * 32}).status_code == 404

    ai_config.put_private(
        db,
        "ai_registry",
        {
            "providers": [
                {
                    "id": "fixture",
                    "name": "fixture",
                    "protocol": "openai_responses",
                    "base_url": "http://127.0.0.1:9",
                    "credential_ref": "none",
                }
            ],
            "models": [{"id": "fixture", "provider_id": "fixture", "model_id": "fixture"}],
        },
    )
    db.commit()

    def generate(profile, prompt, unit, **kwargs):
        assert unit == sample["inputs"] and "expected" not in unit
        return {"questions": [{"question": ids[3], "answers": [ids[5]]}]}, {"tokens": 12}

    monkeypatch.setattr(ai_provider, "generate", generate)
    version = c.get("/api/ai/prompts/qa_extraction").json()["active_id"]
    [job] = c.post(base, json={"versions": [version], "models": ["fixture"], "samples": [sample]}).json()[
        "job_ids"
    ]
    assert ai.run_next()
    detail = c.get(f"/api/ai/jobs/{job}").json()
    assert detail["evaluation_samples"] == [sample]
    assert not detail["runs"][0]["passed"]
    assert detail["runs"][0]["ownership_metrics"] == {
        "matched_questions": 1,
        "expected_questions": 2,
        "extra_questions": 0,
        "missing_answers": 1,
        "extra_answers": 1,
        "misassigned_blocks": 1,
        "cross_complete": 0,
        "cross_total": 1,
    }
    db.get(Content, second).deleted_at = utcnow()
    db.commit()
    assert c.get(base + "/sample", params=params).json()["count"] == 1
    c.cookies.clear()
    assert c.get(base + "/sources").status_code == 401
    assert c.get(base + "/sample", params=params).status_code == 401


def test_detached_followup_is_recoverable_and_manual_assignment_survives_reload(admin_client, db, material):
    jid, _ = material
    job = db.get(ImportJob, jid)
    attachment = db.get(Attachment, job.attachment_id)
    lines = [
        {"text": "从图中能读出什么？9", "note_refs": ["9"], "box": [[0, 10], [80, 10], [80, 15], [0, 15]]},
        {"text": "数据图"},
        {"text": "我们可以进一步追问，换一个样本会怎样？"},
        {"text": "下一节将讨论这个问题。"},
        {"text": "新章节"},
        {"text": "9 两组的均值不同。", "note_label": "9", "box": [[0, 90], [80, 90], [80, 95], [0, 95]]},
    ]
    page = dict(number=1, width=100, height=100, method="native", preview_sha256="a" * 64, blocks=lines)
    version = save_ir(jid, attachment.sha256, [page], attachment.id)
    job.options = {**job.options, "document_version": version}
    db.commit()
    ir = read_ir(db, jid)
    ids = [b["id"] for b in ir["blocks"]]
    answers = [{"start": ids[2], "end": ids[3]}, {"start": ids[5], "end": ids[5]}]
    state = produce(db, jid, ir, 1, 1, [{"questions": [{"question": ids[0], "answers": answers}]}])
    draft = state["drafts"][0]
    assert draft["answer_block_ids"] == ids[5:] and draft["answer"] == lines[5]["text"]
    assert state["unassigned"] == ids[1:5]
    gap = {"block_ids": ids[2:4], "reason": "detached_prose", "first_page": 1, "last_page": 1}
    assert draft["gap_suggestions"] == [gap]

    path = f"/api/v2/import/{jid}/review"
    edit = {k: draft[k] for k in ("id", "title", "question_block_ids", "answer_block_ids", "answer")}

    def save(revision):
        response = admin_client.patch(path, json={"expected_draft_revision": revision, "drafts": [edit]})
        assert response.status_code == 200, response.text
        return admin_client.get(path).json()

    edit["title"] = "校对后的题名"
    saved = save(state["version"])
    assert saved["drafts"][0]["gap_suggestions"] == [gap]
    edit.update(answer_block_ids=ids[2:4] + ids[5:], answer="保留我的整理稿和补充说明")
    restored = save(saved["version"])
    assert restored["drafts"][0]["answer"] == edit["answer"]
    assert restored["drafts"][0]["answer_block_ids"] == edit["answer_block_ids"]
    assert not restored["drafts"][0].get("gap_suggestions")
    assert restored["unassigned"] == [ids[1], ids[4]]
