"""Deterministic scoring counts duplicate predictions and incomplete continuations."""

import importlib.util
from pathlib import Path

module = Path(__file__).resolve().parents[2] / "scripts/evaluate_v2_extraction.py"
spec = importlib.util.spec_from_file_location("quality", module)
quality = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quality)


def test_public_faq_suite_keeps_missing_questions_in_the_denominator(tmp_path, monkeypatch):
    import json

    import pytest

    monkeypatch.syspath_prepend(str(module.parent))
    from v3_faq_suite import SCORES, read_score, summarize

    row = dict.fromkeys(SCORES, 0)
    row.update(
        case="public_faq", fixture="go", expected=2, provider="local-api2", model="gpt-6-luna",
        extracted=2, stem_exact=2, answer_exact=2, stored_exact=2, strict_gate=True,
    )
    log = tmp_path / "pilot.log"
    log.write_text("{incomplete log line\n" + json.dumps(row) + "\n")
    score = read_score(log, "go", 2)
    with pytest.raises(ValueError, match="Unexpected evaluation identity"):
        read_score(log, "python", 2)
    totals = summarize({"go": 2, "python": 2}, {"go": score})
    assert totals["expected"] == 4 and totals["evaluated"] == 2
    assert totals["precision"] == 1 and totals["recall"] == totals["automatic_rate"] == 0.5
    assert not totals["strict_gate"]


def test_live_import_pilot_requires_designated_local_api2(monkeypatch):
    monkeypatch.syspath_prepend(str(module.parent))
    from v3_import_pilot import designated_api2

    for url in ("http://localhost:52011/v1", "http://127.0.0.1:52011/v1/", "http://[::1]:52011/v1"):
        assert designated_api2({"id": "local-api2", "base_url": url})
    for url in (
        "https://localhost:52011/v1", "http://localhost:52012/v1", "http://localhost:52011/v2",
        "http://example.com:52011/v1", "http://localhost:52011/v1?other=1",
        "http://user@localhost:52011/v1", "http://localhost:invalid/v1", None,
    ):
        assert not designated_api2({"id": "local-api2", "base_url": url})
    assert not designated_api2({"id": "other", "base_url": "http://localhost:52011/v1"})


def test_public_faq_taxonomy_keeps_frozen_aliases_separate_from_canonical_names(monkeypatch):
    monkeypatch.syspath_prepend(str(module.parent))
    from public_faq_fixture import bind_reference, score_faq

    text = "## First?\nOne.\n## Second?\nTwo.\n"
    blocks = [dict(id=str(i), line=i, raw_text=line) for i, line in enumerate(text.splitlines(), 1)]
    fixture = dict(
        first=1, excluded_lines=[], category="Vue", category_aliases=["Vue.js"],
        cases=[dict(id="one", stem=[1, 1], answer=[2, 2]),
               dict(id="two", stem=[3, 3], answer=[4, 4], category="ESLint", category_aliases=[])],
    )
    gold = bind_reference(fixture, text.encode(), blocks)
    rows = [(["1"], ["2"], True, "Vue.JS"), (["3"], ["4"], True, "ESLint")]
    score = score_faq(gold, rows)
    assert score["category_exact"] == 2 and score["canonical_category_exact"] == 1
    rows[1] = (["3"], ["4"], True, "Vue.js")
    assert score_faq(gold, rows)["category_exact"] == 1


def test_import_pilot_reuses_idle_workers_for_new_format_jobs(monkeypatch):
    from collections import deque
    from threading import Barrier, Event, Lock

    monkeypatch.syspath_prepend(str(module.parent))
    from v3_import_pilot import drain_queue

    jobs = deque(["extract"])
    producer = Event()
    format_calls = Barrier(4)
    lock = Lock()
    initial_idle = 0

    def has_queued():
        with lock:
            return bool(jobs)

    def run_next():
        nonlocal initial_idle
        with lock:
            if not jobs:
                initial_idle += 1
                if initial_idle == 3:
                    producer.set()
                return False
            job = jobs.popleft()
        if job == "extract":
            assert producer.wait(timeout=5)
            with lock:
                jobs.extend(["format"] * 4)
        else:
            format_calls.wait(timeout=5)
        return True

    drain_queue(run_next, has_queued, workers=4)
    assert not jobs


def test_import_pilot_stops_scheduling_when_only_blocked_work_is_left(monkeypatch):
    from itertools import count
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(module.parent))
    import v3_import_pilot as pilot

    times = count(step=45)
    monkeypatch.setattr(pilot, "time", SimpleNamespace(monotonic=lambda: next(times), sleep=lambda _: None))
    pilot.drain_queue(lambda: False, lambda: True, workers=4)
    assert next(times) < 900


def test_reviewed_chapter_spacing_keeps_strict_and_adjusted_scores_separate(monkeypatch):
    monkeypatch.syspath_prepend(str(module.parent))
    from public_faq_fixture import bind_reference, faq_passed, score_faq, without_chapter_spacing

    text = "## First question?\nThe answer.\n<br><br>\n# Next chapter\n"
    blocks = [dict(id=str(i), line=i, raw_text=line) for i, line in enumerate(text.splitlines(), 1)]
    fixture = dict(first=1, category="Rust", excluded_lines=[4], chapter_spacing_lines=[3],
                   cases=[dict(id="q", stem=[1, 1], answer=[2, 3])])
    frozen = bind_reference(fixture, text.encode(), blocks)
    rows = [(["1"], ["2"], True, "Rust")]
    assert not faq_passed(score_faq(frozen, rows))
    adjusted = without_chapter_spacing(frozen)
    assert faq_passed(score_faq(adjusted, rows))
    assert not faq_passed(score_faq(adjusted, [(["1"], ["2", "3"], True, "Rust")]))
    assert frozen["cases"][0]["answer"] == ["2", "3"]


def test_usage_counts_parent_classification_retry_once_without_counting_joined_runs(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(module.parent))
    from v3_import_pilot import provider_receipts

    extracted = dict(index=0, receipt=1, tokens=120)
    corrected = dict(index=1, receipt=2, tokens=40)
    jobs = [SimpleNamespace(runs=[extracted]), SimpleNamespace(runs=[{**extracted, "child": 7}, corrected])]
    assert provider_receipts(jobs) == [extracted, corrected]


def test_pdf_boundary_digest_rejects_changed_ocr_before_use(monkeypatch):
    import pytest

    monkeypatch.syspath_prepend(str(module.parent))
    from public_faq_fixture import text_digest
    from v3_import_pilot import validate_boundary_blocks

    original = [
        dict(id="p001-b001", raw_text="What was measured?", extraction_method="rapidocr-cpu"),
        dict(id="p001-b002", raw_text="Three events.", extraction_method="rapidocr-cpu"),
        dict(id="p001-b003", raw_text="Appendix", extraction_method="rapidocr-cpu"),
    ]
    gold = dict(
        ir_text_sha256=text_digest((b["id"], b["raw_text"], b["extraction_method"]) for b in original),
        cases=[dict(number="1", page=1, stem=[1, 1], answer=[2, 2])], reference_only=["p001-b003"],
    )
    validate_boundary_blocks(gold, original)
    with pytest.raises(ValueError, match="differs from the frozen PDF"):
        validate_boundary_blocks(gold, [original[0], {**original[1], "raw_text": "Thirty events."}, original[2]])
    with pytest.raises(ValueError, match="must each be owned"):
        validate_boundary_blocks({**gold, "reference_only": []}, original)


def test_duplicate_questions_and_wrong_source_blocks_are_penalized():
    blocks = [
        {"id": str(i), "page": 1 if i < 2 else 2, "raw_text": raw}
        for i, raw in enumerate(["1、Question A", "line A", "line B", "2、Question B", "line C"])
    ]
    predictions = quality.map_text(
        [
            {"title": "Question A", "answer": "line A\ninvented"},
            {"title": "Question A", "answer": "line A"},
            {"title": "Question B", "answer": "line C"},
        ],
        blocks,
    )
    result = quality.score(predictions, blocks, ["0", "3"])
    assert (result["correct_titles"], result["titles"], result["gold_titles"]) == (2, 3, 2)
    assert (result["answer_tp"], result["answer_fp"], result["answer_fn"]) == (1, 2, 1)
    assert (result["cross_complete"], result["cross_gold"]) == (0, 1)


def test_evaluation_copy_only_selected_document(tmp_path):
    import hashlib
    import json
    import sqlite3

    runner = module.with_name("run_v2_extraction_eval.py")
    loader = importlib.util.spec_from_file_location("eval_runner", runner)
    selected = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(selected)
    source, destination = tmp_path / "source", tmp_path / "destination"
    for directory in (source, destination):
        (directory / "uploads").mkdir(parents=True)
        with sqlite3.connect(directory / "workspace.sqlite3") as conn:
            conn.executescript(
                "create table attachments (id integer primary key,storage_key text,sha256 text);"
                "create table import_jobs (id integer primary key,attachment_id integer,options text,status text)"
            )
    raw = b"original"
    (source / "uploads" / "a.txt").write_bytes(raw)
    version = "a" * 32
    ir = source / "uploads" / "import-7"
    ir.mkdir()
    previews = [b"test first preview", b"test last preview"]
    digests = [hashlib.sha256(image).hexdigest() for image in previews]
    for digest, image in zip(digests, previews, strict=True):
        (ir / f"{digest}.png").write_bytes(image)
    (ir / f"{version}.json").write_text(
        json.dumps({"pages": [{"page": i, "preview_sha256": digest} for i, digest in enumerate(digests, 1)]})
    )
    with sqlite3.connect(source / "workspace.sqlite3") as conn:
        conn.execute("insert into attachments values(1,'a.txt',?)", (hashlib.sha256(raw).hexdigest(),))
        conn.execute(
            "insert into import_jobs values(7,1,?,'ready')", (json.dumps({"document_version": version}),)
        )
        conn.execute("insert into import_jobs values(8,1,'{}','ready')")
    assert selected.copy_source(source, destination, 7, 1, 1) == {"verified": 1, "unavailable": 0}
    assert (destination / "uploads" / "import-7" / (digests[0] + ".png")).read_bytes() == previews[0]
    assert not (destination / "uploads" / "import-7" / (digests[1] + ".png")).exists()
    assert (destination / "uploads" / "a.txt").read_bytes() == raw
    assert (destination / "uploads" / "import-7" / f"{version}.json").is_file()
    with sqlite3.connect(destination / "workspace.sqlite3") as conn:
        assert conn.execute("select id from import_jobs").fetchall() == [(7,)]


def test_explicit_gold_binds_snapshot_and_distinguishes_missing_answers(tmp_path):
    import json

    import pytest

    info = {"document_version": "fixed", "file_sha256": "abc"}
    blocks = [{"id": s, "page": p, "raw_text": s} for s, p in [("a", 1), ("b", 1), ("c", 2), ("d", 2)]]
    labels = {
        "questions": [
            {"id": "a", "question_block_ids": ["a", "b"], "answer_block_ids": []},
            {"id": "c", "answer_block_ids": ["d"]},
        ],
        **info,
    }
    path = tmp_path / "gold.json"
    path.write_text(json.dumps(labels))
    keys, refs, stems = quality.read_gold(path, info, blocks)
    result = quality.score([("a", ["d"])], blocks, keys, refs)
    assert (result["answer_exact"], result["answer_scored"]) == (0, 2)
    assert result["answer_block_insertions_or_deletions"] == 2
    assert result["title_insertions_or_deletions"] == 1
    assert stems == {"a": ["a", "b"]}
    with pytest.raises(ValueError, match="snapshot"):
        quality.read_gold(path, {**info, "document_version": "different"}, blocks)
    labels["questions"][1]["answer_block_ids"] = ["b"]
    path.write_text(json.dumps(labels))
    with pytest.raises(ValueError, match="multiply owned"):
        quality.read_gold(path, info, blocks)


def test_gap_simulation_excludes_page_order_conflicts_and_keeps_actual_score():
    blocks = [{"id": str(i), "page": 1 if i < 3 else 2, "raw_text": str(i)} for i in range(6)]
    draft = {
        "id": "0",
        "answer_block_ids": ["1", "3"],
        "gap_suggestions": [
            {"block_ids": ["2"], "reason": "inside_answer"},
            {"block_ids": ["4"], "reason": "check_layout"},
        ],
    }
    predictions = [("0", draft["answer_block_ids"]), ("5", [])]
    originals = quality.score(predictions, blocks, ["0", "5"])
    simulated = quality.proposal_score([draft, {"id": "5", "answer_block_ids": []}], blocks, ["0", "5"])
    assert originals["omissions"] == {"numeric_only": 2} and originals["cross_complete"] == 0
    assert simulated["answer_fn_if_accepted"] == 1 and simulated["suggested_correct"] == 1
    assert simulated["blocks_by_reason"] == {"inside_answer": 1, "check_layout": 1}
    assert draft["answer_block_ids"] == ["1", "3"]


def test_public_faq_uses_fixed_source_and_penalizes_duplicate_or_unsafe_rows(tmp_path, monkeypatch):
    import hashlib
    import json

    import pytest

    loader = importlib.util.spec_from_file_location("faq_fixture", module.with_name("public_faq_fixture.py"))
    faq = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(faq)
    lines = ["outside excerpt", "Section", "One?", "Answer", "Two?", "Second answer"]
    raw = "\n".join(lines).encode() + b"\n"
    excerpt = "\n".join(lines[1:]).encode() + b"\n"
    fixture = {
        "filename": "sample.md",
        "category": "Go",
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "import_sha256": hashlib.sha256(excerpt).hexdigest(),
        "first": 2,
        "last": 6,
        "excluded_lines": [2],
        "cases": [
            {"id": "one", "stem": [3, 3], "answer": [4, 4]},
            {"id": "two", "stem": [5, 5], "answer": [6, 6]},
        ],
    }
    path = tmp_path / "source.md"
    path.write_bytes(raw)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"go": fixture}))
    monkeypatch.setattr(faq, "MANIFEST", manifest)
    _, uploaded, labels = faq.load_fixture("go", path)
    blocks = [dict(id=f"b{i}", line=i, raw_text=text) for i, text in enumerate(lines[1:], 1)]
    gold = faq.bind_reference(labels, uploaded, blocks)
    rows = [
        (["b2"], ["b3"], True, "Go"),
        (["b2"], ["b3"], True, "Go"),
        (["b4"], ["b1", "b5"], True, "Other"),
    ]
    score = faq.score_faq(gold, rows)
    assert score["expected"] == score["stem_exact"] == 2
    assert score["precision"] == 2 / 3
    assert score["answer_exact"] == score["stored_exact"] == score["category_exact"] == 1
    assert score["stored_inexact"] == score["stored_duplicates"] == score["reference_leaks"] == 1
    with pytest.raises(ValueError, match="preserve"):
        faq.bind_reference(labels, uploaded, blocks[:-1])
    path.write_bytes(raw + b"extra text")
    with pytest.raises(ValueError, match="frozen"):
        faq.load_fixture("go", path)


    # The imported Word parser must agree with the independently saved paragraph text.
    from zipfile import ZipFile

    word = tmp_path / "source.docx"
    main_xml = b"<document>FAQ paragraphs</document>"
    with ZipFile(word, "w") as archive:
        archive.writestr("word/document.xml", main_xml)
    labels = {
        **fixture,
        "filename": "sample.docx",
        "import_sha256": hashlib.sha256(main_xml).hexdigest(),
        "word_text_sha256": faq.text_digest(enumerate(lines[1:], 1)),
    }
    manifest.write_text(json.dumps({"word": labels}))
    _, raw_word, labels = faq.load_fixture("word", word)
    paragraphs = [dict(id=b["id"], paragraph=b["line"], raw_text=b["raw_text"]) for b in blocks]
    assert faq.bind_reference(labels, raw_word, paragraphs)["cases"] == gold["cases"]
    paragraphs[2]["raw_text"] = "A changed answer"
    with pytest.raises(ValueError, match="Word paragraphs"):
        faq.bind_reference(labels, raw_word, paragraphs)


def test_importing_the_pilot_does_not_initialize_an_app_database(tmp_path):
    import os
    import subprocess
    import sys

    app_data = tmp_path / "sentinel"
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import v3_import_pilot; assert not any(m.startswith('app.') for m in sys.modules)",
        ],
        cwd=module.parent,
        env={**os.environ, "WORKSPACE_DATA_DIR": str(app_data)},
        check=True,
    )
    assert not app_data.exists()


def test_retained_pilot_workspace_is_separate_even_when_startup_fails(tmp_path):
    import os
    import subprocess
    import sys

    target = tmp_path / "runs"
    target.mkdir()
    existing = target / "test.sqlite3"
    existing.write_bytes(b"sentinel")
    result = subprocess.run(
        [
            sys.executable,
            str(module.with_name("v3_import_pilot.py")),
            "--live-api2",
            "--api-file",
            str(tmp_path / "missing.api"),
            "--evidence-dir",
            str(target),
        ],
        env={
            **os.environ,
            "WORKSPACE_DATA_DIR": str(target),
            "DATABASE_URL": f"sqlite:///{existing}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0 and "missing.api" in result.stderr
    (run,) = target.glob("margin-pilot-*")
    assert run.is_dir() and run.stat().st_mode & 0o077 == 0
    assert str(run) in result.stderr
    assert existing.read_bytes() == b"sentinel"
