import io
from contextlib import closing

import pytest
from PIL import Image, ImageDraw
from pypdfium2 import PdfDocument
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app.document_ir import build_ir, pdf_lines, pdf_raster_regions
from app.markdown_checks import join_blocks, source_title
from app.pdf_scan_layout import (
    has_scan_overlay,
    mark_duplicate_transcriptions,
    mark_hidden_fragments,
    mark_overlaid_words,
    wrap_gap_marks,
)
from app.question_extraction import assigned, chunk_units


def box(left, top, right, bottom):
    return [[left, top], [right, top], [right, bottom], [left, bottom]]


@pytest.mark.parametrize(("layer", "expected"), [("opacity", True), ("invisible", True), ("visible", False)])
def test_a_large_pdf_bitmap_only_counts_as_a_scan_overlay_with_hidden_text(layer, expected):
    output = io.BytesIO()
    pdf = Canvas(output, pagesize=(600, 600))
    pdf.drawImage(ImageReader(Image.new("RGB", (600, 600), "white")), 0, 0, 600, 600)
    if layer == "opacity":
        pdf.setFillAlpha(0)
    text = pdf.beginText(80, 500)
    if layer == "invisible":
        text.setTextRenderMode(3)
    text.textLine("A search layer covering the raster.")
    pdf.drawText(text)
    pdf.save()
    with closing(PdfDocument(output.getvalue())) as source, closing(source[0]) as page:
        raster = list(pdf_raster_regions(page, (600, 600)))
        assert has_scan_overlay(page, raster, (600, 600)) is expected


def test_verified_scan_whitespace_hyphen_has_a_printable_draft_and_original_evidence():
    output = io.BytesIO()
    pdf = Canvas(output, pagesize=(600, 600))
    text = pdf.beginText(80, 500)
    text.setTextRenderMode(3)
    text.textLine("The sample is about this sub-")
    text.textLine("ject and its use in a self-test.")
    pdf.drawText(text)
    pdf.save()
    with closing(PdfDocument(output.getvalue())) as source, closing(source[0]) as page:
        lines = pdf_lines(page, (600, 600))
    entry = dict(number=1, method="native-pdf", blocks=lines, scan_overlay=True)
    (block,) = build_ir(1, "a" * 32, "b" * 64, [entry], 1)["blocks"]
    bid = block["id"]
    assert join_blocks([bid], {bid: block}) == "The sample is about this sub\x02ject and its use in a self-test."
    formatted = "The sample is about this sub-ject and its use in a self-test."
    assert join_blocks([bid], {bid: block}, display=True) == source_title(block) == formatted


@pytest.mark.parametrize(("token", "expected"), [("s", True), ("5", False)])
def test_scan_fragment_run_needs_tiny_glyphs_and_confirmed_surrounding_text(token, expected):
    before, after = "What preserves a saved entry?", "The entry persists in the workspace."
    native = [
        {"text": before, "box": box(30, 80, 460, 108)},
        {"text": ".", "box": []},
        {"text": ".", "box": []},
        {"text": ".", "box": []},
        {"text": token, "box": box(360, 122, 365, 126)},
        {"text": after, "box": box(31, 120, 465, 148)},
    ]
    recognized = [
        {"text": before, "box": box(31, 81, 468, 108), "confidence": 0.96},
        {"text": after, "box": box(31, 119, 470, 149), "confidence": 0.98},
    ]
    mark_hidden_fragments(native, recognized)
    assert [b.get("scan_layout") for b in native[1:5]] == ["transcription_noise" if expected else None] * 4
    assert [b["text"] for b in native[1:5]] == [".", ".", ".", token]


@pytest.mark.parametrize(("ordinal", "duplicate"), [("1%", True), ("19", False)])
def test_duplicate_numbered_scan_line_split_across_overlapping_hidden_fragments(ordinal, duplicate):
    native = [{"text": f"{ordinal}. What is a"}, {"text": "spoken abbreviation?"}]
    line = {"text": "17. What is a spoken abbreviation?", "confidence": 0.98}
    mark_duplicate_transcriptions(native, line, (80, 98, 481, 121), [(0, (84, 100, 266, 117)), (1, (272, 101, 478, 120))])
    assert [b.get("scan_layout") for b in native] == ["duplicate_transcription" if duplicate else None] * 2


@pytest.mark.parametrize("condition", ["matched_ink", "extra_ink", "misread_ordinal", "unmatched_text"])
def test_an_out_of_order_short_scan_word_requires_ink_from_confirmed_rows(condition):
    first, last = box(90, 90, 400, 110), box(90, 150, 425, 170)
    suspect = dict(text="ABC", box=box(110, 88, 250, 173))
    native = [
        dict(text=". Where is the original?", box=first),
        dict(text="6. What records status?", box=last),
        dict(text="A later source line.", box=box(100, 250, 405, 284)),
        suspect,
    ]
    ocr = [
        dict(text="5.Where is the original?", box=first, confidence=0.99),
        dict(text="6.What records status?", box=last, confidence=0.97),
    ]
    if condition == "unmatched_text":
        ocr[-1]["text"] = "6.How does status change?"
    if condition == "misread_ordinal":
        ocr[-1]["text"] = "9.What records status?"
    bitmap = Image.new("L", (600, 400), "white")
    ink = ImageDraw.Draw(bitmap)
    ink.rectangle((130, 95, 190, 105), fill="black")
    ink.rectangle((175, 152, 240, 163), fill="black")
    if condition == "extra_ink":
        ink.rectangle((125, 123, 135, 130), fill="black")
    mark_overlaid_words(native, ocr, bitmap)
    assert suspect.get("scan_layout") == ("transcription_noise" if condition == "matched_ink" else None)
    assert suspect["text"] == "ABC"


@pytest.mark.parametrize("orphan", [":", "42", "A footnote."])
def test_scan_punctuation_scope_requires_one_proven_wrap_and_never_claims_the_orphan(orphan):
    page = dict(
        number=1, width=1000, height=1000, method="native-pdf", scan_overlay=True, preview_sha256="c" * 64,
        blocks=[
            dict(text="24. Which statement best explains the observed", box=box(168, 220, 710, 247)),
            dict(text="change in the record?", box=box(105, 254, 421, 278)),
            dict(text=orphan, box=box(582, 249, 585, 253)),
        ],
    )
    ir = build_ir(1, "a" * 32, "b" * 64, [page], 1)
    blocks = {b["id"]: b for b in ir["blocks"]}
    a, b, pending = blocks
    rows = [dict(id=a, certainty="high", question_block_ids=[a, b])]
    expected = {a: [pending]} if orphan == ":" else {}
    assert wrap_gap_marks(rows, blocks, {1}, [pending]) == expected
    assert not wrap_gap_marks(rows, blocks, set(), [pending])
    assert not wrap_gap_marks([*rows, {**rows[0], "id": "ambiguous"}], blocks, {1}, [pending])
    assert blocks[pending]["raw_text"] == orphan


@pytest.mark.parametrize(("next_number", "verified"), [(32, True), (39, False)])
def test_printed_folio_evidence_keeps_cross_page_answers_separate(next_number, verified):
    pages = [
        {
            "number": 1,
            "blocks": [
                {"text": "1. How is a reading recorded?", "box": box(120, 120, 620, 150)},
                {"text": "Record the reading as follows.", "box": box(120, 220, 660, 250)},
                {"text": "42", "box": box(460, 355, 492, 370)},
                {"text": "31", "box": box(487, 947, 513, 961)},
            ],
        },
        {
            "number": 2,
            "blocks": [
                {"text": f"{next_number} SAMPLE WORKSHEET ANSWERS", "box": box(92, 50, 780, 64)},
                {"text": "Add it to the record.", "box": box(120, 143, 605, 156)},
                {"text": "2. What does a timestamp record?", "box": box(120, 243, 730, 260)},
                {"text": "The time of the reading.", "box": box(120, 320, 580, 342)},
            ],
        },
    ]
    for page in pages:
        page.update(width=1000, height=1000, method="native-pdf", preview_sha256="a" * 64, scan_overlay=True)
    ir = build_ir(1, "a" * 32, "b" * 64, pages, 1)
    (unit,) = chunk_units(ir, [], "standard")
    printed = {"p001-b004", "p002-b001"}
    assert set(unit.get("source_layout_ids", [])) == (printed if verified else set())
    reply = {
        "questions": [
            {"question": "p001-b001", "answers": [dict(start="p001-b002", end="p002-b002")]},
            {"question": "p002-b003", "answers": [dict(start="p002-b004", end="p002-b004")]},
        ],
        "ignored": [dict(start="p001-b004", end="p002-b001", reason="footer")],
    }
    if verified:
        rows, ignored, pending = assigned(unit, reply)
        assert rows[0]["answer_block_ids"] == ["p001-b002", "p001-b003", "p002-b002"]
        assert not pending
        assert {b["id"] for b in ignored if b["reason"] == "source_layout"} == printed
        assert ir["blocks"][3]["raw_text"] == "31"
    else:
        with pytest.raises(ValueError, match="duplicate_block"):
            assigned(unit, reply)
