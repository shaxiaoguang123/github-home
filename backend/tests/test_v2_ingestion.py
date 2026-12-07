import hashlib

import pytest
from sqlalchemy import func, select

from app import ingestion
from app.answer_models import AnswerEntry, AnswerRevision
from app.document_ir import read_ir
from app.ingestion import assigned
from app.models import Content, ReviewCard
from app.ocr_worker import process_job
from app.v2_models import ImportReview


@pytest.fixture
def document(admin_client, db):
    data = b"1. Why RAII?\nAcquire in constructor.\nRelease in destructor.\n2. What is a mutex?"
    response = admin_client.post("/api/import", files={"file": ("questions.md", data, "text/markdown")})
    jid = response.json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    assert hashlib.sha256(data).hexdigest() == ir["file_sha256"]
    ids = [b["id"] for b in ir["blocks"]]
    units = ingestion.chunk_units(ir, [], "standard")
    result = {
        "questions": [
            {"question": ids[0], "answers": [{"start": ids[1], "end": ids[2]}]},
            {"question": ids[3], "answers": []},
        ]
    }
    from types import SimpleNamespace

    job = SimpleNamespace(
        payload={"import_id": jid, "document_version": ir["document_version"], "expected_revision": 0},
        units=units,
    )
    ingestion.finish_extraction(db, job, [result])
    db.commit()
    return jid, ir, ids


def test_partial_confirm_replay_and_conflict(admin_client, db, document):
    jid, ir, ids = document

    def confirm(data):
        return admin_client.post(f"/api/import/{jid}/confirm", json=data)

    rev = admin_client.get(f"/api/v2/import/{jid}/review").json()["version"]
    data = {
        "items": [{"draft_id": ids[0], "action": "create_question"}],
        "expected_draft_revision": rev,
        "idempotency_key": "first",
    }
    r = confirm(data)
    assert r.status_code == 200, r.text
    assert r.json()["remaining_draft_count"] == 1
    assert confirm(data).json() == r.json()
    assert confirm({**data, "items": [{"draft_id": ids[3], "action": "skip"}]}).status_code == 409
    assert confirm({**data, "idempotency_key": "stale"}).status_code == 409
    rev = admin_client.get(f"/api/v2/import/{jid}/review").json()["version"]
    last = confirm(
        {
            **data,
            "idempotency_key": "second",
            "expected_draft_revision": rev,
            "items": [{"draft_id": ids[3], "action": "create_question"}],
        }
    )
    assert last.status_code == 200, last.text
    assert last.json()["created_answer_ids"] == []
    assert db.scalar(select(func.count()).select_from(Content)) == 2
    assert db.scalar(select(func.count()).select_from(AnswerEntry)) == 1
    assert db.scalar(select(func.count()).select_from(ReviewCard)) == 0
    revision = db.scalar(select(AnswerRevision))
    assert revision.provenance["block_ids"] == ids[1:3]
    assert revision.provenance["file_sha256"] == ir["file_sha256"]
    assert revision.provenance["raw_text"] == "Acquire in constructor.\nRelease in destructor."


def test_range_assignment_guards_and_continuation():
    unit = {"primary_block_ids": ["p002-b001", "p002-b002"], "categories": []}
    output = {
        "questions": [{"question": "p001-b003", "answers": [{"start": "p002-b001", "end": "p002-b002"}]}]
    }
    assert assigned(unit, output, "p001-b003")[0][0]["answer_block_ids"] == unit["primary_block_ids"]
    with pytest.raises(ValueError):
        assigned(unit, output)
    with pytest.raises(ValueError):
        assigned(
            unit,
            {**output, "ignored": [{"start": "p002-b001", "end": "p002-b001", "reason": "header"}]},
            "p001-b003",
        )


def test_private_note_deduplicated(admin_client, document, db):
    jid, ir, ids = document
    payload = {"kind": "article", "title": "Notes", "document_version": ir["document_version"]}
    path = f"/api/v2/import/{jid}/content"
    first = admin_client.post(path, json=payload)
    assert first.status_code == 200, first.text
    assert first.json() == admin_client.post(path, json=payload).json()
    c = db.get(Content, first.json()["id"])
    assert (c.visibility, c.status) == ("private", "draft")
    assert ir["blocks"][1]["raw_text"] in c.body
    assert db.get(ImportReview, jid).drafts


@pytest.mark.parametrize(
    "path",
    [
        "/ai/config",
        "/ai/config/export",
        "/ai/jobs",
        "/ai/prompts",
        "/v2/projects/1",
        "/v2/projects/1/evidence",
        "/v2/projects/1/training",
        "/v2/import/1/review",
        "/answers/1",
        "/answers/1/reflections",
        "/import/1/ir",
    ],
)
def test_v2_private_routes(client, path):
    assert client.get("/api" + path).status_code in (401, 403, 404)


def test_retry_expands_only_authorized_ordered_starts():
    ids = [f"p001-b00{n}" for n in range(1, 9)]
    unit = {"primary_block_ids": ids, "categories": []}
    result = ingestion.expand_starts(
        unit, {"starts": [[1, "A"], [3, "Q", 2], [7, "H"], [8, "U"]]}, "p000-b027"
    )
    rows, ignored, pending = assigned(unit, result, "p000-b027")
    assert rows[0]["question_block_ids"] == [] and rows[0]["answer_block_ids"] == ids[:2]
    assert rows[1]["question_block_ids"] == ids[2:4] and rows[1]["answer_block_ids"] == ids[4:6]
    assert ignored == [{"id": ids[6], "reason": "header"}] and pending == [ids[7]]
    no_anchor = ingestion.expand_starts(unit, {"starts": [[1, "A"], [8, "Q"]]}, None)
    assert assigned(unit, no_anchor)[2] == ids[:7]


def test_markdown_question_sections_keep_nested_fences_intact():
    from app.document_ir import build_ir
    from app.question_extraction import text_question_sections

    fence = chr(96) * 4
    inner = chr(96) * 3
    lines = [
        "### How is an example delimited? {#first}",
        fence + "markdown",
        inner,
        "### Is this literal a heading? {#inside}",
        inner,
        fence,
        "### What ends the sample? {#last}",
        "The closing fence.",
    ]
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text="\n".join(lines))], 1)
    blocks = ir["blocks"]
    assert [b["kind"] for b in blocks] == ["heading", *["code"] * 5, "heading", "paragraph"]
    assert blocks[3]["chapter_path"] == [lines[0]]
    assert blocks[7]["chapter_path"][-1] == lines[6]
    sections, layout = text_question_sections(ir["blocks"])
    assert not layout
    assert sections == {
        "p001-b001": {f"p001-b{i:03}" for i in range(1, 7)},
        "p001-b007": {"p001-b007", "p001-b008"},
    }


def test_declared_answer_segments_can_resume_between_complete_questions():
    from app.document_ir import build_ir
    from app.markdown_answers import answer_details
    from app.parallel_import import smaller_unit
    from app.question_extraction import chunk_units

    source = "\n".join(
        f"### {i}. Which code runs?\n{chr(96) * 3}html\n<details><summary>Answer</summary>\n"
        f"</details>\n{chr(96) * 3}\n<details>\n<summary>Answer</summary>\nChoice {i}.\n</details>\n---"
        for i in (1, 2)
    )
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=source)], 1)
    frames = answer_details(ir["blocks"])
    assert len(frames) == 2
    assert all(len(f["stem"]) == 5 and len(f["answer"]) == 1 for f in frames)
    (unit,) = chunk_units(ir, [], "standard")
    first, second = smaller_unit(unit, ir)
    assert [p["source_answer_frames"] for p in (first, second)] == [[frames[0]], [frames[1]]]
    assert first["blocks"] + second["blocks"] == unit["blocks"]
    assert not second["context"]
    unsafe = source.replace("<details>\n<summary>Answer", '<details onclick="alert(1)">\n<summary>Answer')
    untrusted = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=unsafe)], 1)
    assert answer_details(untrusted["blocks"]) == []


def test_numbered_answer_key_cannot_guess_when_numbers_or_titles_conflict():
    from app.document_ir import build_ir
    from app.markdown_answers import numbered_answer_key

    original = (
        "## Exercises\n### 1. Sort\nFind the correct order.\n### 2. Count\nCount the rows.\n"
        "## Answer key\n### 2. Count\nSee the final row.\n### 1. Sort\nUse ascending order."
    )
    cases = (
        (original, 2),
        (original.replace("### 2. Count\nSee", "### 1. Count\nSee"), 0),
        (original.replace("### 2. Count\nSee", "### 2. Another exercise\nSee"), 0),
    )
    for source, expected in cases:
        ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=source)], 1)
        frames = numbered_answer_key(ir["blocks"])
        assert len(frames) == expected
        if frames:
            assert frames[0]["answer"] == [ir["blocks"][-1]["id"]]


def test_chapter_titles_stay_out_of_authored_question_ranges():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    source = "## Types {#types}\n### What is a type?\nA group of values.\n## Next {#next}\n### What is a queue?\nFIFO."
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=source)], 1)
    (unit,) = chunk_units(ir, [], "standard")
    first, question, answer, chapter, next_question, _ = unit["primary_block_ids"]
    assert unit["source_layout_ids"] == [first, chapter]
    assert unit["source_question_ids"] == [question, next_question]
    rows, ignored, _ = assigned(
        unit, dict(questions=[dict(question=question, answers=[dict(start=answer, end=chapter)])])
    )
    assert rows[0]["answer_block_ids"] == [answer]
    assert ignored == [dict(id=i, reason="source_layout") for i in (first, chapter)]


def test_closed_markdown_code_moves_as_a_whole_to_the_next_chunk():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    ticks = chr(96)
    lines = [
        "### How is a sample delimited?",
        "Explanation " + "words " * 60,
        ticks * 4 + "markdown",
        ticks * 3,
        "Example inside a larger listing. " * 4,
        ticks * 3,
        ticks * 4,
        "### What follows the source?",
        "Ordinary prose.",
    ]
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text="\n".join(lines))], 1)
    units = chunk_units(ir, [], "standard", context_limit=1500)
    assert [line for u in units for _, line in u["blocks"]] == lines
    (owner,) = [u for u in units if lines[2] in dict(u["blocks"]).values()]
    assert [line for _, line in owner["blocks"]][:5] == lines[2:7]


def test_markdown_examples_do_not_identify_a_document_as_asciidoc():
    from app.document_ir import build_ir

    fence = chr(96) * 3
    text = (
        "# Example\n\n" + fence + "asciidoc\n[[one]]\nFirst?::\n\tExample one.\n"
        "[[two]]\nSecond?::\n\tExample two.\n" + fence
    )
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=text)], 1)
    assert not any(b.get("adoc_title") or b.get("adoc_layout") for b in ir["blocks"])


def test_detached_asciidoc_paragraph_is_not_a_proven_answer_range():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    text = (
        "[[one]]\nWhat happens?::\n\tIt starts.\n\n"
        "A separate paragraph.\n\n"
        "[[two]]\nWhat follows?::\n\tIt stops."
    )
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=text)], 1)
    (unit,) = chunk_units(ir, [], "standard")
    a, b = unit["source_question_ids"]
    assert [item["question"] for item in unit["source_descriptions"]] == [b]
    assert next(block for block in ir["blocks"] if block["id"] == a)["adoc_unverified"]
    assert any(block["raw_text"] == "A separate paragraph." for block in ir["blocks"])
    assert not unit.get("source_descriptions_closed")


def test_closed_descriptions_reject_links_to_a_preceding_question():
    from types import SimpleNamespace

    from app.ai_business import prepare_unit

    previous, question, answer = "p001-b001", "p001-b002", "p001-b003"
    earlier = dict(blocks=[[previous, "Other question?"]], primary_block_ids=[previous])
    current = dict(
        blocks=[[question, "What happens?::"], [answer, "It starts."]],
        primary_block_ids=[question, answer],
        context=[],
        categories=[],
        source_question_ids=[question],
        source_descriptions_closed=True,
        reference_contract="indexed_stems_v1",
        _contract="Read the source",
    )
    job = SimpleNamespace(
        kind="extract",
        units=[earlier, current],
        payload={},
        runs=[],
        results=[{"questions": [dict(question=previous)]}],
    )
    request = prepare_unit(None, job, 1)
    assert request["previous_open_question"] is None and "earlier_questions" not in request
    with pytest.raises(ValueError, match="invalid_block_range"):
        assigned(current, dict(questions=[dict(question=previous)]), previous)


def test_author_question_boundaries_outrank_conflicting_layout_markers():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    lines = [
        "What is a cursor?",
        "-----------------",
        "A position in a result set.",
        "What is a queue?",
        "----------------",
        "A first-in, first-out collection.",
    ]
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text="\n".join(lines))], 1)
    (unit,) = chunk_units(ir, [], "standard")
    first, rule, answer, second, second_rule, second_answer = unit["primary_block_ids"]
    assert unit["source_question_ids"] == [first, second]
    valid = dict(
        questions=[
            dict(question=first, title_end=rule, answers=[dict(start=rule, end=answer)]),
            dict(question=second, answers=[dict(start=second_answer, end=second_answer)]),
        ],
        ignored=[dict(start=rule, end=rule, reason="blank")],
    )
    rows, ignored, remaining = assigned(unit, valid)
    assert [r["answer_block_ids"] for r in rows] == [[answer], [second_answer]]
    assert ignored == [dict(id=ident, reason="source_layout") for ident in (rule, second_rule)]
    assert not remaining
    for start in (answer, second_answer):
        with pytest.raises(ValueError, match="crosses_source_question"):
            assigned(
                unit, dict(questions=[dict(question=first, answers=[dict(start=start, end=second_answer)])])
            )
    with pytest.raises(ValueError, match="crosses_source_question"):
        previous = "p000-b003"
        assigned(
            unit,
            dict(questions=[dict(question=previous, answers=[dict(start=answer, end=answer)])]),
            previous,
        )
    with pytest.raises(ValueError, match="ignored_source_question"):
        assigned(unit, dict(questions=[], ignored=[dict(start=second, end=second, reason="header")]))
    old = {k: v for k, v in unit.items() if k != "source_question_ids"}
    with pytest.raises(ValueError, match="duplicate_block"):
        assigned(old, valid)


@pytest.mark.parametrize(
    "starts",
    [
        [],
        [[0, "Q"]],
        [[2, "Q"]],
        [[1, "Q", 4], [3, "Q"]],
        [[1, "Q"], [1, "A"]],
        [[1, "Q"], [10, "A"]],
        [[True, "Q"]],
        [[1, "unrecognized"]],
        [[1, "H", 2]],
    ],
)
def test_retry_rejects_invalid_start_ordinals(starts):
    with pytest.raises(ValueError):
        ingestion.expand_starts(
            {"primary_block_ids": ["p001-b001", "p001-b002", "p001-b003"]}, {"starts": starts}, None
        )


def test_extraction_retry_uses_pinned_strategy_without_mutating_old_jobs():
    from types import SimpleNamespace

    from app.ai_business import apply_unit, prepare_unit

    ids = ["p001-b001", "p001-b002"]
    unit = {
        "document_version": "v",
        "chunk_id": 1,
        "blocks": list(zip(ids, ["题目", "答案"])),
        "categories": [],
        "primary_block_ids": ids,
        "context": [],
        "boundary_contract": "starts_v1",
    }
    j = SimpleNamespace(kind="extract", units=[unit, unit], payload={}, results=[], runs=[])
    assert "previous_open_question" in prepare_unit(None, j, 0)
    j.runs = [{"index": 0, "error_code": "invalid_output"}]
    assert prepare_unit(None, j, 0)["source"] == [[1, "题目"], [2, "答案"]]
    result = {"starts": [[1, "Q"]]}
    apply_unit(None, j, 0, result)
    assert assigned(unit, result)[0][0]["answer_block_ids"] == ids[1:]
    result = {"starts": [[1, "Q"], [3, "Q"]]}
    apply_unit(None, j, 0, result)
    assert result["validation"] == "unassigned_invalid_output"
    unit.pop("boundary_contract")
    assert "previous_open_question" in prepare_unit(None, j, 0)


def test_retry_keeps_continued_code_with_an_already_started_answer():
    from types import SimpleNamespace

    from app.ai_business import apply_unit, prepare_unit

    question, opening = "p001-b001", "p001-b002"
    code, explanation = "p001-b003", "p001-b004"
    units = [
        dict(
            blocks=[(question, "What does it return?"), (opening, "An example:")],
            primary_block_ids=[question, opening],
            source_question_ids=[question],
            reference_contract="indexed_stems_v1",
        ),
        dict(
            blocks=[(code, "   return 1"), (explanation, "The value is one.")],
            primary_block_ids=[code, explanation],
            source_question_ids=[],
            categories=[],
            context=[],
            boundary_contract="starts_v1",
            document_version="v",
            chunk_id=2,
            _contract="Find questions",
        ),
    ]
    previous = {"questions": [dict(question=question, answers=[dict(start=opening, end=opening)])]}
    job = SimpleNamespace(kind="extract_part", units=units, payload={}, results=[previous], runs=[])
    assert prepare_unit(None, job, 1)["previous_open_question"]["answer_started"]
    wrong = dict(
        questions=[
            dict(
                question=question,
                stem=[dict(start=code, end=code)],
                answers=[dict(start=explanation, end=explanation)],
            )
        ]
    )
    with pytest.raises(ValueError, match="stem_after_source_answer"):
        apply_unit(None, job, 1, wrong)

    job.runs = [dict(index=1, error_code="invalid_result")]
    retry = {"starts": [[1, "A"]]}
    assert prepare_unit(None, job, 1)["previous_open_title"] == "What does it return?"
    apply_unit(None, job, 1, retry)
    rows, _, pending = assigned(units[1], retry, question)
    assert not pending and rows[0]["question_block_ids"] == []
    assert rows[0]["answer_block_ids"] == [code, explanation]


@pytest.mark.parametrize("already_reparsed", [False, True])
def test_retry_partially_confirmed_import_keeps_source_and_opens_fresh_review(
    admin_client, db, document, already_reparsed
):
    from app.document_ir import save_ir
    from app.models import ImportJob

    c = admin_client
    jid, ir, ids = document
    review = c.get(f"/api/v2/import/{jid}/review").json()
    payload = {
        "idempotency_key": "first",
        "expected_draft_revision": review["version"],
        "items": [{"draft_id": ids[0], "action": "create_question"}],
    }
    receipt = c.post(f"/api/import/{jid}/confirm", json=payload).json()
    if already_reparsed:
        db.expire_all()
        job = db.get(ImportJob, jid)
        other = save_ir(jid, ir["file_sha256"], job.pages, job.attachment_id)
        job.options = {**job.options, "document_version": other}
        db.commit()
    before = c.get(f"/api/v2/import/{jid}/review").json()
    new = c.post(f"/api/import/{jid}/retry", json={}).json()
    child = new["id"]
    assert child != jid
    assert c.post(f"/api/import/{jid}/retry", json={}).json()["id"] == child
    process_job(child)
    fresh = c.get(f"/api/import/{child}").json()
    assert fresh["status"] == "ready" and fresh["options"]["retry_source_id"] == jid
    assert (
        c.post(
            f"/api/v2/import/{child}/review", json={"document_version": fresh["options"]["document_version"]}
        ).json()["unassigned"]
        == ids
    )
    assert c.get(f"/api/v2/import/{jid}/review").json() == before
    assert c.post(f"/api/import/{jid}/confirm", json=payload).json() == receipt
    qid = receipt["created_question_ids"][0]
    source = c.get(f"/api/answers/{qid}/document-sources").json()["items"][0]
    assert source["document_id"] == jid and source["document_version"] == ir["document_version"]


def test_renaming_a_single_block_preserves_its_full_stem(admin_client, document):
    c = admin_client
    jid, ir, ids = document
    path = f"/api/v2/import/{jid}/review"
    initial = c.get(path).json()
    updated = c.patch(
        path,
        json={
            "expected_draft_revision": initial["version"],
            "drafts": [
                {"id": ids[0], "title": "RAII", "question_block_ids": [ids[0]], "answer_block_ids": []}
            ],
        },
    ).json()
    result = c.post(
        f"/api/import/{jid}/confirm",
        json={
            "idempotency_key": "short",
            "expected_draft_revision": updated["version"],
            "items": [{"draft_id": ids[0], "action": "create_question"}],
        },
    ).json()
    question = c.get("/api/content/" + str(result["created_question_ids"][0])).json()
    assert question["body"] == ir["blocks"][0]["raw_text"]


def test_new_duplicate_requires_fresh_choice_before_batch_is_written(admin_client, db, document):
    c = admin_client
    jid, _, ids = document
    path = f"/api/v2/import/{jid}/review"
    before = c.get(path).json()
    other = c.post("/api/content", json={"kind": "question", "title": before["drafts"][1]["title"]}).json()[
        "id"
    ]
    payload = {
        "idempotency_key": "check-again",
        "expected_draft_revision": before["version"],
        "items": [
            {"draft_id": bid, "action": "create_question", "expected_duplicate_id": None}
            for bid in (ids[0], ids[3])
        ],
    }
    stale = c.post(f"/api/import/{jid}/confirm", json=payload)
    assert stale.status_code == 409
    assert db.scalar(select(func.count(Content.id))) == 1
    fresh = c.get(path).json()
    assert fresh["drafts"][1]["duplicate_id"] == other
    payload["items"][1]["expected_duplicate_id"] = other
    result = c.post(f"/api/import/{jid}/confirm", json=payload)
    assert result.status_code == 200, result.text
    assert len(result.json()["created_question_ids"]) == 2
    assert c.post(f"/api/import/{jid}/confirm", json=payload).json() == result.json()


def test_legacy_client_can_refresh_stale_match_then_explicitly_create(admin_client, db, document):
    c = admin_client
    jid, _, ids = document
    path = f"/api/v2/import/{jid}/review"
    before = c.get(path).json()
    existing = c.post(
        "/api/content", json={"kind": "question", "title": before["drafts"][0]["title"]}
    ).json()["id"]
    assert c.get(path).json()["drafts"][0]["duplicate_id"] == existing
    payload = {
        "idempotency_key": "legacy",
        "expected_draft_revision": before["version"],
        "items": [{"draft_id": ids[0], "action": "create_question"}],
    }
    assert c.post(f"/api/import/{jid}/confirm", json=payload).status_code == 409
    assert c.post(f"/api/import/{jid}/confirm", json=payload).status_code == 409
    assert db.scalar(select(func.count(Content.id))) == 1
    refreshed = c.get(path).json()
    assert refreshed["version"] > before["version"]
    payload["expected_draft_revision"] = refreshed["version"]
    assert c.post(f"/api/import/{jid}/confirm", json=payload).status_code == 200


def test_saved_match_survives_edit_and_partial_confirmation_for_legacy_clients(admin_client, db, document):
    c = admin_client
    jid, _, ids = document
    assert [d["duplicate_id"] for d in db.get(ImportReview, jid).drafts] == [None, None]
    path = f"/api/v2/import/{jid}/review"
    before = c.get(path).json()
    drafts = [
        {"id": bid, "title": "Same title", "question_block_ids": [bid], "answer_block_ids": []}
        for bid in (ids[0], ids[3])
    ]
    saved = c.patch(path, json={"expected_draft_revision": before["version"], "drafts": drafts}).json()
    db.expire_all()
    assert [d["duplicate_id"] for d in db.get(ImportReview, jid).drafts] == [None, None]

    def create(bid, version):
        result = c.post(
            f"/api/import/{jid}/confirm",
            json={
                "expected_draft_revision": version,
                "idempotency_key": bid,
                "items": [{"action": "create_question", "draft_id": bid}],
            },
        )
        assert result.status_code == 200, result.text
        return result.json()["created_question_ids"][0]

    first = create(ids[0], saved["version"])
    db.expire_all()
    assert db.get(ImportReview, jid).drafts[0]["duplicate_id"] == first
    assert create(ids[3], c.get(path).json()["version"]) != first


def test_numbered_examples_and_subquestions_keep_stem_ranges_on_retry():
    from types import SimpleNamespace

    from app.ai_business import prepare_unit, use_starts
    from app.question_extraction import chunk_units

    for heading in ("EXAMPLE 2", "例题 3", "(b) Explain", "（a）说明原因"):
        blocks = [
            {"id": f"p001-b{i:03}", "page": 1, "raw_text": text, "chapter_path": []}
            for i, text in enumerate([heading, "条件", "表格", "求结论"], 1)
        ]
        [unit] = chunk_units({"document_version": "v", "blocks": blocks}, [], "standard")
        failed = SimpleNamespace(
            kind="extract", results=[], units=[unit], runs=[{"index": 0, "error_code": "invalid_output"}]
        )
        assert not use_starts(failed, 0)
        request = prepare_unit(None, failed, 0)
        assert request["blocks"] == unit["blocks"]
        assert "stem" in request["output_schema"]["$defs"]["Assignment"]["properties"]


def test_ignored_numbered_example_gets_one_retry_and_nonblank_evidence_stays_visible():
    from types import SimpleNamespace

    from app.ai_business import apply_unit, prepare_unit
    from app.question_extraction import chunk_units, verified_margin

    blocks = [
        {"id": f"p001-b{i:03}", "page": 1, "raw_text": text, "chapter_path": []}
        for i, text in enumerate(["例题 2.1", "给定条件", "如何计算？", "解答"], 1)
    ]
    [unit] = chunk_units({"document_version": "v", "blocks": blocks}, [], "standard")
    first, condition, question, _ = unit["primary_block_ids"]
    result = {
        "questions": [{"question": question}],
        "ignored": [
            {"start": first, "end": first, "reason": "header"},
            {"start": condition, "end": condition, "reason": "blank"},
        ],
    }
    job = SimpleNamespace(kind="extract", results=[], units=[unit, unit], runs=[])
    with pytest.raises(ValueError, match="missed_example"):
        apply_unit(None, job, 0, result)
    job.runs.append({"index": 0, "error_code": "invalid_result"})
    assert prepare_unit(None, job, 0)["numbered_examples"] == [first]
    apply_unit(None, job, 0, result)
    assert result["questions"][0]["question"] == question
    job.runs[0]["error_code"] = "timeout"
    with pytest.raises(ValueError, match="missed_example"):
        apply_unit(None, job, 0, result)
    assert not verified_margin(blocks[0], "header")
    assert not verified_margin(blocks[1], "blank")
    assert verified_margin({"raw_text": "  "}, "blank")


def test_only_complete_same_question_title_prefix_can_overlap():
    from app.question_extraction import assigned

    ids = [f"p001-b{i:03}" for i in range(1, 6)]
    unit = {"primary_block_ids": ids, "categories": []}
    q = dict(
        question=ids[0],
        title_end=ids[1],
        stem=[dict(start=ids[0], end=ids[3])],
        answers=[dict(start=ids[4], end=ids[4])],
    )
    rows, _, unknown = assigned(unit, dict(questions=[q]))
    assert not unknown and rows[0]["question_block_ids"] == ids[:4] and rows[0]["answer_block_ids"] == ids[4:]
    assert rows[0]["title_block_ids"] == ids[:2]
    for bad in [
        [{**q, "stem": [dict(start=ids[1], end=ids[3])]}],
        [{**q, "answers": [dict(start=ids[3], end=ids[4])]}],
        [q, dict(question=ids[3])],
        [{**q, "stem": q["stem"] * 2}],
    ]:
        with pytest.raises(ValueError):
            assigned(unit, dict(questions=bad))


def test_numbered_example_rechecks_skipped_premises_without_inventing_ownership():
    from types import SimpleNamespace

    from app.ai_business import apply_unit
    from app.question_extraction import assigned, chunk_units

    blocks = [
        dict(id=f"p001-b{i:03}", page=1, raw_text=t, chapter_path=[])
        for i, t in enumerate(["例题 1", "已知条件", "x + y = 2", "求 x？", "解答：信息不足"], 1)
    ]
    unit = chunk_units(dict(document_version="v", blocks=blocks), [], "standard")[0]
    anchor, a, b, c, d = unit["primary_block_ids"]
    assert unit["example_context"] == {anchor: [a, b, c]}
    result = dict(
        questions=[dict(question=anchor, stem=[dict(start=c, end=c)], answers=[dict(start=d, end=d)])]
    )
    job = SimpleNamespace(kind="extract_part", results=[], units=[unit], runs=[])
    with pytest.raises(ValueError, match="missing_example_context"):
        apply_unit(None, job, 0, result)
    job.runs = [dict(index=0, error_code="invalid_result")]
    apply_unit(None, job, 0, result)
    assert assigned(unit, result)[2] == [a, b]


def test_markdown_faq_keeps_plain_titles_and_the_original_editor_notes(admin_client, db):
    from app.markdown_checks import question_title
    from app.question_extraction import markdown_faq_frames

    text = "# 常见问题 {#faq}\n\n## 谁在维护这个项目？ {#maintainers}\n\n维护团队。\n\n"
    text += "## 代码为什么需要测试？ {#tests}\n\n测试可以发现回归。\n\n<!-- ## TODO Plan another question -->\n"
    upload = admin_client.post("/api/import", files={"file": ("faq.md", text.encode(), "text/markdown")})
    upload.raise_for_status()
    jid = upload.json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    blocks = {b["id"]: b for b in ir["blocks"]}
    first, last = markdown_faq_frames(ir["blocks"])
    assert question_title(first["stem"], blocks) == "谁在维护这个项目？"
    assert [blocks[bid]["raw_text"] for bid in last["answer"]] == ["测试可以发现回归。"]
    assert [blocks[bid]["raw_text"] for bid in last["layout"]] == ["<!-- ## TODO Plan another question -->"]


def test_static_mdx_tabs_keep_code_intact_and_do_not_promote_nested_headings(admin_client, db):
    from app.markdown_checks import join_blocks
    from app.question_extraction import markdown_faq_frames

    rows = [
        "---", 'description: "Frequently asked questions about testing."', "title: Testing", "---", "",
        "import Tabs from '@theme/Tabs';", "import TabItem from '@theme/TabItem';", "",
        "## The setup command cannot find the module", "", '<Tabs groupId="mode">', '<TabItem value="Local">',
        "```js", "  const x = 'local';", "```", "</TabItem>",
        '<TabItem value="Managed">', "```js", "  const x = 'managed';", "```", "</TabItem>", "</Tabs>", "",
        "### Why does this happen?", "", "The paths can differ.", "",
        "## How do I check the version?", "", "Use the command from the installation.", "",
        '<Tabs><TabItem onClick={run}>Example</TabItem></Tabs>',
    ]
    upload = admin_client.post("/api/import", files={"file": ("faq.md", "\n".join(rows).encode(), "text/markdown")})
    upload.raise_for_status()
    jid = upload.json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    blocks = {b["id"]: b for b in ir["blocks"]}
    first, second = markdown_faq_frames(ir["blocks"])
    raw = join_blocks(first["answer"], blocks)
    converted = join_blocks(first["answer"], blocks, display=True)
    assert '<TabItem value="Local">' in raw and "### Why does this happen?" in converted
    assert "**Local**" in converted and "**Managed**" in converted and "<TabItem" not in converted
    assert "```js\n  const x = 'local';\n```" in converted and "```js\n  const x = 'managed';\n```" in converted
    assert join_blocks(first["answer"][:2], blocks, display=True) == "\n".join(rows[10:12])
    assert '<TabItem onClick={run}>' in join_blocks(second["answer"], blocks, display=True)
    (unit,) = ingestion.chunk_units(ir, [], "standard")
    assert [text for _, text in unit["document_classification_context"]] == rows[1:3]
    assert unit["source_answer_frames"] == [first, second]


def test_faq_static_details_are_projected_only_for_complete_source_ranges():
    from app.document_ir import build_ir
    from app.markdown_checks import join_blocks, normalize_and_check
    from app.question_extraction import markdown_faq_frames

    code = "```html\n  <details>Literal example</details>\n```"
    text = (
        "# Tool FAQ\n\n## Which version is supported?\n\n"
        "<details>\n<summary>Version requirements</summary>\n\n"
        f"{code}\n\nRequires version 5.\n\n</details>\n\n"
        "## Which examples need review?\n\n"
        "<details open={enabled}>\n<summary>Dynamic</summary>\n\n- A variant.\n\n</details>\n"
    )
    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=text)], 1)
    blocks = {b["id"]: b for b in ir["blocks"]}
    first, second = markdown_faq_frames(ir["blocks"])
    ids = first["answer"]
    raw = join_blocks(ids, blocks)
    display = join_blocks(ids, blocks, display=True)
    assert "<summary>Version requirements</summary>" in raw
    assert "**Version requirements**" in display
    assert code in display
    assert "Requires version 5." in display and "<summary>" not in display
    assert "<summary>" in join_blocks(ids[:-1], blocks, display=True)
    reordered = [*ids[:-3], ids[-2], ids[-3], ids[-1]]
    assert "<summary>" in join_blocks(reordered, blocks, display=True)
    assert join_blocks(second["answer"], blocks, display=True) == join_blocks(second["answer"], blocks)
    _, issues = normalize_and_check([dict(stem="", answer=display)], set())
    assert issues == [[]]


def test_authored_faq_uses_only_confirmed_question_and_answer_blocks():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    text = (
        "=========\nUsage FAQ\n=========\n\n.. only:: html\n\n   .. contents::\n\n"
        "What happens first?\n-------------------\n\nThe answer has an example::\n\n    x = \"?\"\n\n"
        ".. _next-step:\n\nWhat follows?\n-------------\n\nWait for the result."
    )

    def units(source):
        pages = [dict(number=1, method="text", text=source)]
        return chunk_units(build_ir(1, "0" * 32, "hash", pages, 1), [], "standard")

    unit, = units(text)
    first, second = unit["source_question_ids"]
    frames = unit["source_answer_frames"]
    ids = dict(unit["blocks"])
    assert [ids[b] for b in frames[1]["layout"]] == [".. _next-step:", "-------------"]
    assert [frames[0]["stem"], frames[1]["stem"]] == [[first], [second]]
    rows, _, remaining = assigned(unit, dict(questions=[dict(question=first, stem=[{
        "start": frames[0]["answer"][0], "end": frames[0]["answer"][-1],
    }])]))
    assert [r["answer_block_ids"] for r in rows] == [f["answer"] for f in frames]
    assert [r["question_block_ids"] for r in rows] == [[first], [second]]
    assert not remaining
    for ambiguous in (
        text.replace("Usage FAQ", "Exercises"),
        text + "\n\nAppendix\n--------\nMore information.",
        text.replace("The answer has an example::", "See the answer key below."),
        text.replace("What happens first?", "What does this code print?"),
    ):
        assert not any(u.get("source_answer_frames") for u in units(ambiguous))


@pytest.mark.parametrize("troubleshooting", [False, True])
def test_rst_declared_answers_preserve_reference_targets_and_code(troubleshooting):
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    title = "Troubleshooting" if troubleshooting else "FAQ: Configuration"
    top = "=" * len(title)
    chapter = "Environment\n===========\n\n" if troubleshooting else ""
    second_chapter = "Permissions\n===========\n\n" if troubleshooting else ""
    underline = "-" * 21 if troubleshooting else "=" * 21
    first_answer = [
        "Read the `setup guide`_.",
        ".. _setup guide: https://example.org/guide",
        ".. code-block:: sql",
        "    SELECT 1;",
    ]
    text = (
        f"{top}\n{title}\n{top}\n\n{chapter}Command is missing\n{underline}\n\n"
        + "\n\n".join(first_answer)
        + f"\n\n{second_chapter}.. _file-permission:\n\nFile permissions\n{underline}\n\nCheck access."
    )

    def units(source):
        pages = [dict(number=1, method="text", text=source)]
        return chunk_units(build_ir(1, "0" * 32, "hash", pages, 1), [(1, "Python")], "standard")

    unit, = units(text)
    a, b = unit["source_question_ids"]
    parts = dict(unit["blocks"])
    rows, ignored, unassigned = assigned(unit, dict(questions=[dict(
        question=a, new_category="Example", rationale="About Example", certainty="high",
    )]))
    assert [parts[r["id"]] for r in rows] == ["Command is missing", "File permissions"]
    assert [r["id"] for r in rows] == [a, b]
    assert [[parts[bid] for bid in r["answer_block_ids"]] for r in rows] == [first_answer, ["Check access."]]
    assert ".. _file-permission:" in {parts[item["id"]] for item in ignored}
    assert not unassigned
    for unclear in (
        text.replace(".. code-block:: sql", ".. include:: private.txt"),
        text.replace(f"File permissions\n{underline}", f"Which of the following is valid?\n{underline}"),
        text.replace(title, "Installation"),
    ):
        assert not any(u.get("source_answer_frames") for u in units(unclear))


def test_standalone_html_break_before_markdown_chapter_is_source_layout():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    pages = [dict(number=1, method="text", text=(
        "# One\n\n### What happens?\n\nAnswer begins.\n\n"
        "```html\n<br><br>\n```\n\n<BR /><br>\n\n# Two\n\n### What follows?\n\n"
        "This answer includes a break.<br>\n\n### What closes?\n\nThe last answer.\n"
    ))]
    ir = build_ir(1, "0" * 32, "hash", pages, 1)
    (unit,) = chunk_units(ir, [], "standard")
    first, second, closing = unit["source_question_ids"]
    texts = dict(unit["blocks"])
    ids = {text: bid for bid, text in texts.items()}
    rows, layout, unassigned = assigned(unit, dict(questions=[
        dict(question=first, answers=[dict(start=ids["Answer begins."], end=ids["<BR /><br>"])]),
        dict(question=second, answers=[dict(start=ids["This answer includes a break.<br>"],
                                             end=ids["This answer includes a break.<br>"])]),
        dict(question=closing, answers=[dict(start=ids["The last answer."], end=ids["The last answer."])]),
    ]))
    assert not unassigned
    assert [texts[bid] for bid in rows[0]["answer_block_ids"]] == ["Answer begins.", "```html", "<br><br>", "```"]
    assert [texts[item["id"]] for item in layout] == ["# One", "<BR /><br>", "# Two"]
    assert [texts[bid] for bid in rows[1]["answer_block_ids"]] == ["This answer includes a break.<br>"]
    assert any(b["raw_text"] == "<BR /><br>" for b in ir["blocks"])


def test_closed_asciidoc_list_uses_authored_ranges_for_classification():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    text = "[[one]]\nWhat happens?::\n\tIt starts.\n\n[[two]]\nWhat follows?::\n\tIt stops."
    (unit,) = chunk_units(build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=text)], 1), [], "standard")
    frames = unit["source_answer_frames"]
    rows, _, pending = assigned(unit, dict(questions=[dict(question=f["stem"][0]) for f in frames]))
    assert len(rows) == 2 and not pending
    assert [r["answer_block_ids"] for r in rows] == [f["answer"] for f in frames]


def test_numbered_word_faq_preserves_prose_and_code_ranges():
    from app.document_ir import build_ir
    from app.question_extraction import chunk_units

    ir = build_ir(1, "0" * 32, "hash", [dict(number=1, method="text", text=(
        "SQL FAQ\n(1) How do I run this?\nStart here.\n  select 1;\n(3) The result is missing!\nTry again."
    ))], 1)
    blocks = ir["blocks"]
    for block in blocks:
        block["extraction_method"] = "docx"
    for block in (blocks[1], blocks[4]):
        block["heading_level"] = 1
    (unit,) = chunk_units(ir, [], "standard")
    first, second = unit["source_answer_frames"]
    assert first["answer"] == [b["id"] for b in blocks[2:4]]
    assert second["answer"] == [blocks[-1]["id"]]
    blocks[-1]["heading_level"] = 1
    assert not any(u.get("source_answer_frames") for u in chunk_units(ir, [], "standard"))
