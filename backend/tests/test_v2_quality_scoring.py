"""Deterministic scoring counts duplicate predictions and incomplete continuations."""

import importlib.util
from pathlib import Path

module = Path(__file__).resolve().parents[2] / "scripts/evaluate_v2_extraction.py"
spec = importlib.util.spec_from_file_location("quality", module)
quality = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quality)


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
    (ir / f"{version}.json").write_text("{}")
    with sqlite3.connect(source / "workspace.sqlite3") as conn:
        conn.execute("insert into attachments values(1,'a.txt',?)", (hashlib.sha256(raw).hexdigest(),))
        conn.execute(
            "insert into import_jobs values(7,1,?,'ready')", (json.dumps({"document_version": version}),)
        )
        conn.execute("insert into import_jobs values(8,1,'{}','ready')")
    selected.copy_source(source, destination, 7)
    assert (destination / "uploads" / "a.txt").read_bytes() == raw
    assert (destination / "uploads" / "import-7" / f"{version}.json").is_file()
    with sqlite3.connect(destination / "workspace.sqlite3") as conn:
        assert conn.execute("select id from import_jobs").fetchall() == [(7,)]
