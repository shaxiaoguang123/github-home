import io
from contextlib import closing

import pypdfium2 as pdfium
from reportlab.pdfgen import canvas

from app.document_ir import build_ir, pdf_lines
from app.question_extraction import chunk_units, suggest_answer_gaps


def test_only_raised_unique_markers_link_within_their_page():
    content = io.BytesIO()
    doc = canvas.Canvas(content, pagesize=(450, 600))

    def ref(y, message, number, raised=True):
        line = doc.beginText(40, y)
        line.setFont("Helvetica", 12)
        line.textOut(message)
        if raised:
            line.setFont("Helvetica", 8)
            line.setRise(4)
        line.textOut(number)
        doc.drawText(line)

    def label(y, number, text, raised=True):
        line = doc.beginText(40, y)
        line.setFont("Helvetica", 7 if raised else 10)
        line.setRise(3 if raised else 0)
        line.textOut(number)
        line.setFont("Helvetica", 10)
        line.setRise(0)
        line.textOut(text)
        doc.drawText(line)

    ref(510, "Which unit is used?", "7")
    ref(475, "Value is 3.", "14", False)
    ref(445, "x", "2")  # exponent, no reference punctuation
    ref(415, "Two references?", "8")
    ref(395, "Other reference?", "8")
    ref(365, "Plain footer label?", "9")
    ref(335, "Different page?", "6")
    label(105, "14", "A decimal is not a footnote.")
    label(92, "2", "This is not an exponent target.")
    label(79, "8", "Ambiguous repeated reference.")
    label(66, "9", "Regular-size numbering.", False)
    label(49, "7", "The unit is a minute.")
    doc.setFont("Helvetica", 10)
    doc.drawString(40, 38, "Sixty seconds.")
    doc.showPage()
    label(85, "6", "Only on the next page.")
    doc.showPage()
    doc.save()
    pages = []
    with closing(pdfium.PdfDocument(content.getvalue())) as pdf:
        for n, page in enumerate(pdf, 1):
            blocks = pdf_lines(page, (450, 600))
            pages.append(
                {
                    "number": n,
                    "width": 450,
                    "height": 600,
                    "method": "native",
                    "preview_sha256": "a" * 64,
                    "blocks": blocks,
                    "text": "",
                }
            )
    ir = build_ir(1, "fixture", "fixture", pages, 1)
    assert [n["marker"] for n in ir["footnotes"]] == ["7"]
    note = ir["footnotes"][0]
    by = {b["id"]: b["raw_text"] for b in ir["blocks"]}
    assert by[note["reference"]] == "Which unit is used?7"
    assert [by[k] for k in note["nearby_note_blocks"]] == ["7The unit is a minute.", "Sixty seconds."]
    assert chunk_units(ir, [], "standard", 1, 1)[0]["footnotes"] == [note]
    assert all("footnotes" not in u for u in chunk_units(ir, [], "standard", 2, 2))
    drafts = [{"id": "q", "question_block_ids": [note["reference"]], "answer_block_ids": []}]
    suggest_answer_gaps(drafts, ir["blocks"], set(note["nearby_note_blocks"]), ir["footnotes"])
    assert drafts[0]["gap_suggestions"][0]["reason"] == "source_footnote"
    assert drafts[0]["answer_block_ids"] == []


def test_wrong_answer_ownership_is_pending_and_a_footnote_bounds_the_final_question():
    from app.question_extraction import disputed_footnote_answers

    ids = [f"p001-b{i:03}" for i in range(1, 8)]
    blocks = [
        {"id": bid, "page": 1, "raw_text": text, "regions": []}
        for bid, text in zip(
            ids,
            [
                "1. Why?",
                "See note.7",
                "2. Explain B.",
                "Part one",
                "Final comparison",
                "7 Both values",
                "Second line",
            ],
            strict=True,
        )
    ]
    notes = [{"marker": "7", "reference": ids[1], "label": ids[5], "nearby_note_blocks": ids[5:]}]
    q1 = {"id": ids[0], "question_block_ids": ids[:2], "answer_block_ids": [], "flags": []}
    q2 = {
        "id": ids[2],
        "question_block_ids": [ids[2]],
        "answer_block_ids": [ids[3], ids[5], ids[6]],
        "flags": [],
    }
    recovered = disputed_footnote_answers([q1, q2], notes)
    assert recovered == set(ids[5:]) and q1["answer_block_ids"] == [] and q2["answer_block_ids"] == [ids[3]]
    suggest_answer_gaps([q1, q2], blocks, recovered | {ids[4]}, notes)
    assert q1["gap_suggestions"][0]["block_ids"] == ids[5:]
    assert q2["gap_suggestions"][0] == {
        "block_ids": [ids[4]],
        "first_page": 1,
        "last_page": 1,
        "reason": "before_footnote",
    }
    assert q1["flags"] == q2["flags"] == ["answer_mismatch"]


def test_keep_linked_footnotes_with_the_question_without_crossing_limits():
    from types import SimpleNamespace

    from app.ai_business import prepare_unit, use_starts

    def block(page, i):
        return {"id": f"p{page:03}-b{i:03}", "page": page, "raw_text": "x" * 60, "chapter_path": []}

    page = [block(2, i) for i in range(62)]
    note = {"reference": page[2]["id"], "label": page[-1]["id"], "nearby_note_blocks": [page[-1]["id"]]}
    ir = {"document_version": "v", "blocks": [block(1, 0), *page, block(3, 0)], "footnotes": [note]}
    units = chunk_units(ir, [], "standard")
    linked = [u for u in units if u.get("footnotes")]
    assert len(linked) == 1
    assert linked[0]["primary_block_ids"] == [b["id"] for b in page]
    assert [bid for u in units for bid in u["primary_block_ids"]] == [b["id"] for b in ir["blocks"]]
    failed = SimpleNamespace(
        kind="extract", results=[], units=linked, runs=[{"index": 0, "error_code": "invalid_output"}]
    )
    assert not use_starts(failed, 0)
    repair = prepare_unit(None, failed, 0)
    assert repair["footnotes"] == [note] and repair["output_schema"] == linked[0]["output_schema"]
    assert repair["_contract"] != linked[0]["_contract"]
    small = chunk_units(ir, [], "standard", 2, 2, context_limit=6000)
    assert len(small) > 1
    assert [bid for u in small for bid in u["primary_block_ids"]] == [b["id"] for b in page]
    ir["blocks"] += [block(3, i) for i in range(1, 102)]
    ir["footnotes"] = [{"reference": "p003-b001", "label": "p003-b100"}]
    assert all(len(u["blocks"]) <= 100 for u in chunk_units(ir, [], "fast", 3, 3))


def test_only_isolated_followup_prose_with_a_complete_linked_note_is_set_aside():
    from app.question_extraction import detached_prose

    blocks = {
        bid: {"page": 1, "order": order, "raw_text": text, "kind": "paragraph"}
        for order, (bid, text) in enumerate(
            [
                ("q", "Which result follows?1"),
                ("figure", "Chart"),
                ("body", "Another question arises. Can we generalize?"),
                ("chapter", "Further reading"),
                ("n", "1 The sample"),
                ("end", "is insufficient."),
            ],
            1,
        )
    }
    note = {"reference": "q", "label": "n", "nearby_note_blocks": ["n", "end"]}

    def check(ids=("body", "n", "end"), next_start=7):
        return detached_prose({"answer_block_ids": list(ids)}, note, blocks, next_start)

    assert check() == ["body"]
    assert not check(next_start=2)
    assert not check(["body", "n"])
    assert not check(["figure", "body", "n", "end"])
    assert not check(["body", "chapter", "n", "end"])
    blocks["body"]["kind"] = "code"
    assert not check()
    blocks["body"].update(kind="paragraph", raw_text="Solution. Another question arises. Can we generalize?")
    assert not check()
    blocks["body"]["raw_text"] = "The estimate is noisy. Why? Because observations overlap."
    assert not check()
    blocks["body"]["raw_text"] = "Another question arises. Can we generalize?"
    blocks["n"]["raw_text"] = "1See the chart."
    assert not check()


def test_bibliography_and_reading_tail_return_to_review_while_solution_notes_stay():
    from app.question_extraction import separate_references

    texts = [
        "Question",
        "Conditions",
        "A. Writer et al. Journal",
        "(2021), pp. 14–17",
        "Solve by induction.",
        "For further reading, see the handbook.",
        "Chapter 2.",
    ]
    blocks = {
        str(i): dict(raw_text=t, page=1, order=i, kind="paragraph", extraction_method="native-pdf")
        for i, t in enumerate(texts)
    }

    def row():
        return dict(
            title_block_ids=["0"],
            question_block_ids=["0", "1", "2", "3"],
            answer_block_ids=["4", "5", "6"],
            flags=[],
        )

    notes = [dict(nearby_note_blocks=["2", "3"])]
    draft = row()
    assert separate_references([draft], blocks, notes) == {"2", "3", "5", "6"}
    assert draft["question_block_ids"] == ["0", "1"] and draft["answer_block_ids"] == ["4"]
    assert draft["flags"] == ["reference_review"]
    blocks["2"]["raw_text"] = "Solution. Apply the recurrence from Writer et al."
    blocks["5"]["kind"] = "code"
    assert not separate_references([row()], blocks, notes)


def test_only_verified_bibliography_is_scoped_to_its_own_question():
    from app.auto_import import uncertain_pages

    blocks = {
        k: dict(page=1, extraction_method="native-pdf", raw_text=t)
        for k, t in {
            "q1": "First?",
            "q2": "Second?",
            "n": "Author et al. (2022), p. 19.",
            "extra": "Unidentified line",
        }.items()
    }
    rows = [dict(question_block_ids=[q], answer_block_ids=[], flags=[]) for q in ["q1", "q2"]]
    notes = [dict(reference="q1", nearby_note_blocks=["n"])]
    assert uncertain_pages(rows, blocks, notes, ["n"]) == set()
    assert rows[0]["flags"] == ["reference_review"] and not rows[1]["flags"]
    assert uncertain_pages(rows, blocks, notes, ["n", "extra"]) == {1}
    blocks["n"]["raw_text"] = "Solution. Author et al. (2022), p. 19."
    assert uncertain_pages(rows, blocks, notes, ["n"]) == {1}


def test_only_whole_linked_journal_citations_leave_automatic_review():
    from copy import deepcopy

    from app.question_extraction import collect_citations

    blocks = {
        "q": {"page": 1, "note_refs": ["8"]},
        "n": {
            "page": 1,
            "note_label": "8",
            "raw_text": '8A. Reader et al. "Measured data". In: Stats Methods',
            "extraction_method": "native-pdf",
            "kind": "paragraph",
        },
        "n2": {
            "page": 1,
            "raw_text": "(2025), p. 9.",
            "extraction_method": "native-pdf",
            "kind": "paragraph",
        },
    }
    notes = [{"reference": "q", "marker": "8", "nearby_note_blocks": ["n", "n2"]}]
    original = [dict(title_block_ids=["q"], question_block_ids=["q", "n"], answer_block_ids=[])]
    rows = deepcopy(original)
    assert collect_citations(rows, blocks, notes, set(blocks)) == [
        {"id": i, "reason": "citation", "marker": "8", "reference": "q"} for i in ["n", "n2"]
    ]
    assert rows[0]["question_block_ids"] == ["q"]
    assert not collect_citations(deepcopy(original), blocks, notes, {"q", "n"})
    blocked = deepcopy(original) + [
        dict(title_block_ids=["other"], question_block_ids=["other"], answer_block_ids=["n2"])
    ]
    assert not collect_citations(blocked, blocks, notes, set(blocks))
    blocks["n2"]["raw_text"] += " Solution: 7."
    rows = deepcopy(original)
    assert not collect_citations(rows, blocks, notes, set(blocks))
    assert rows == original
