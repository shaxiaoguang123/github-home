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
