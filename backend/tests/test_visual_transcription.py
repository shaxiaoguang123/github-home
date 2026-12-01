import hashlib
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from app.import_vision import validate_vision, vision_unit

BID = "p001-b002"


def unit(focus, anchor=None):
    return {
        "focus": focus,
        "page": 1,
        "preview_sha256": "evidence",
        "source": [[BID, "example"]],
        "target_block_id": anchor,
    }


def test_table_keeps_blank_unknown_and_trailing_zero_separate():
    result = {
        "page": 1,
        "tables": [
            {
                "block_id": BID,
                "headers": ["", "p", "F"],
                "rows": [
                    ["A|B", "0.0330", "3.4"],
                    ["rest", "", None],
                ],
                "source_note": "pooled = 0.040",
                "uncertainty": "low resolution",
            }
        ],
    }
    validate_vision(unit("table", BID), result)
    md = result["transcription_md"]
    assert "| A\\|B | 0.0330 | 3.4 |" in md and "| rest |  | 〔待核〕 |" in md
    assert (
        "pooled = 0.040" in md
        and "原文文字未匹配" in md
        and md.endswith("> 待核说明 · low resolution")
        and result["preview_sha256"] == "evidence"
    )


def test_rejects_wrong_page_or_block_and_ragged_table():
    table = {
        "block_id": BID,
        "headers": ["a", "b"],
        "rows": [["value"]],
        "source_note": "",
        "uncertainty": "",
    }
    with pytest.raises(ValueError, match="invalid_table_width"):
        validate_vision(unit("table"), {"page": 1, "tables": [table]})
    for page, block in [(2, BID), (1, "p002-b003"), (1, None)]:
        with pytest.raises(ValueError, match="invalid_vision_reference"):
            validate_vision(
                unit("formula", BID),
                {"page": page, "formulas": [{"block_id": block, "latex": "x", "uncertainty": ""}]},
            )


def test_unreadable_formula_stays_explicit_and_tex_is_copyable():
    result = {
        "page": 1,
        "formulas": [
            {"block_id": BID, "latex": r"\frac{a}{b}", "uncertainty": ""},
            {"block_id": None, "latex": None, "uncertainty": "superscript unreadable"},
        ],
    }
    validate_vision(unit("formula"), result)
    assert (
        result["transcription_md"]
        == "$$\n\\frac{a}{b}\n$$\n\n〔待核〕\n\n> 待核说明 · superscript unreadable"
    )
    with pytest.raises(ValueError, match="unexplained_unreadable_formula"):
        validate_vision(
            unit("formula"), {"page": 1, "formulas": [{"block_id": None, "latex": None, "uncertainty": ""}]}
        )
    with pytest.raises(ValidationError):
        validate_vision(unit("formula"), {"page": 1, "tables": []})


def test_focus_anchor_must_exist_on_exact_page(tmp_path, monkeypatch):
    img = Path(tmp_path) / "page.png"
    Image.new("RGB", (40, 40), "white").save(img)
    monkeypatch.setattr("app.import_vision.preview_path", lambda *args: img)
    poly = [[0, 0], [0.3, 0], [0.3, 0.3], [0, 0.3]]
    ir = {
        "pages": [{"page": 1, "preview_sha256": hashlib.sha256(img.read_bytes()).hexdigest()}],
        "blocks": [{"page": 1, "id": BID, "raw_text": "ref", "regions": [{"page": 1, "polygon": poly}]}],
    }
    focused = vision_unit(1, ir, 1, focus="formula", block_id=BID)
    assert focused["target_regions"] == [poly] and focused["source"] == [[BID, "ref"]]
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        vision_unit(1, ir, 1, focus="table", block_id="p002-b001")
    assert error.value.status_code == 422


def test_text_check_flags_an_unsupported_row_label_without_changing_the_table():
    from app.visual_transcription import Table, match_table_text

    table = Table(
        block_id=BID,
        headers=["", "value"],
        rows=[["observed", "0.0100"], ["proposed", "0.0800"]],
        source_note="",
        uncertainty="",
    )
    evidence = {**unit("table", BID), "nearby_text": ["observed 0.0100"]}
    assert match_table_text(table, evidence) == [[2, 1], [2, 2]]
    assert table.rows[1] == ["proposed", "0.0800"]


def test_inspection_history_requires_private_session(client):
    response = client.get(
        "/api/v2/import/1/inspect-page", params={"document_version": "a" * 32, "page": 1, "focus": "table"}
    )
    assert response.status_code == 401
