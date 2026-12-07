import pytest

from app.markdown_checks import (
    inspect,
    join_blocks,
    question_title,
    source_of,
    split_pdf_math,
    unverified_pdf_code,
)
from app.parallel_import import ranges, smaller_unit
from app.pdf_objective import objective_frames
from app.question_extraction import assigned, chunk_units


def native_pages(*pages):
    blocks = []
    for page, lines in enumerate(pages, 1):
        for line, text in enumerate(lines, 1):
            y = 0.07 + line * 0.025
            blocks.append(
                dict(
                    id=f"p{page:03}-b{line:03}",
                    page=page,
                    order=len(blocks),
                    kind="paragraph",
                    extraction_method="native-pdf",
                    raw_text=text,
                    chapter_path=[],
                    regions=[
                        dict(page=page, polygon=[[0.1, y], [0.9, y], [0.9, y + 0.014], [0.1, y + 0.014]])
                    ],
                )
            )
    return dict(
        document_version="7" * 32, blocks=blocks, pages=[{"page": i} for i in range(1, len(pages) + 1)]
    )


def booklet():
    options = ("1. Binary tree", "2. Linked list", "3. Sorted array")
    return native_pages(
        (
            "Algorithms course 2 January 12, 2025",
            "Final Exam Solutions",
            "Problem 1. True or false (2 parts)",
            "Mark each statement as true or false.",
            "(a) T F [2 points] This is the first statement.",
        ),
        (
            "Algorithms course 2 Final Exam Solutions Name 2",
            "Solution: False. Keep the prior page attached.",
            "(b) T F [2 points] This is the second statement.",
            "Solution: True. There is a distinct answer.",
        ),
        (
            "Algorithms course 2 Final Exam Solutions Name 3",
            "Problem 2. Data structures (2 parts)",
            "Select the structure that minimizes time under each workload.",
            "(a) Search repeatedly with point queries.",
            *options,
            "Answer: Binary tree is suitable.",
            "(b) Iterate in sorted order without new writes.",
            *options,
            "Answer: Sorted array is suitable.",
        ),
    )


def test_author_labels_keep_cross_page_items_and_shared_instructions_intact():
    from app.import_audit import audit_input

    ir = booklet()
    frames = objective_frames(ir["blocks"])
    assert len(frames) == 4
    assert frames[0]["stem"] == ["p001-b005"]
    assert frames[0]["answer"] == ["p002-b002"]
    assert {"p001-b001", "p002-b001"} <= set(frames[0]["layout"])
    assert frames[2]["instructions"] == frames[3]["instructions"] == ["p003-b003"]
    (unit,) = chunk_units(ir, [], "standard", align_questions=True)
    left, right = smaller_unit(unit, ir)
    assert left["blocks"] + right["blocks"] == unit["blocks"]
    assert left["source_answer_frames"] + right["source_answer_frames"] == frames
    assert left["source_answer_frames"][0]["answer"] == ["p002-b002"]
    # Size reduction may separate items that refer to the same instruction.
    (first, second) = smaller_unit(right, ir)
    assert first["source_answer_frames"] == frames[2:3]
    assert second["source_answer_frames"] == frames[3:]
    assert second["context_block_ids"] == ["p003-b003"]
    rows, ignored, untouched = assigned(second, {"questions": []})
    (row,) = rows
    assert not untouched and not ignored
    assert row["question_block_ids"] == frames[3]["stem"]
    row["title"] = ir["blocks"][-5]["raw_text"]
    blocks = {b["id"]: b for b in ir["blocks"]}
    assert source_of(row, blocks, display=True)["stem"].startswith("Select the structure")
    item, _ = audit_input(row, ir["blocks"], {b["id"]: i for i, b in enumerate(ir["blocks"])}, {})
    assert item["instructions"] == ["p003-b003"]
    scoped = chunk_units(ir, [], "standard", first_page=2, last_page=3)
    assert not any("p001-b004" in u["context_block_ids"] for u in scoped)
    assert not any(
        frame["stem"][0] == "p002-b003" for unit in scoped for frame in unit.get("source_answer_frames", [])
    )


def test_dependent_or_incomplete_parts_are_left_to_normal_extraction():
    ir = native_pages(
        (
            "Problem 1. Path construction (2 parts)",
            "Let the input be shared across the following steps.",
            "(a) Construct a path.",
            "Solution: Use a depth-first traversal.",
            "(b) Prove that the first construction terminates.",
            "Solution: The tree is finite.",
        ),
        (
            "Problem 2. True or false (3 parts)",
            "(a) T F A proposition.",
            "Solution: True.",
            "(b) T F Another proposition.",
            "Solution: False.",
        ),
    )
    assert objective_frames(ir["blocks"]) == []
    assert not any(u.get("source_answer_frames") for u in chunk_units(ir, [], "standard"))


def test_graded_parts_preserve_prerequisites_and_shared_premise_across_chunks():
    ir = native_pages(
        (
            "Problem 1. Path tracing [9 points] (3 parts)",
            "Use the given directed graph.",
            "(a) [3 points] Choose an order. Write it in parts (b)–(c).",
            "Solution:",
            "Start at the first vertex.",
        ),
        (
            "(b) [3 points] Trace two steps.",
            "Solution: The path reaches the leaf.",
            "(c) [3 points] Use part (b) to test the final condition.",
            "Solution: The final node has no successor.",
        ),
    )
    first, second, third = objective_frames(ir["blocks"])
    assert first["stem"] == ["p001-b003"]
    assert first["answer"] == ["p001-b004", "p001-b005"]
    assert first["instructions"] == second["instructions"] == third["instructions"] == ["p001-b001", "p001-b002"]
    assert not first.get("requires")
    assert second["requires"] == ["p001-b003"]
    assert third["requires"] == ["p001-b003", "p002-b001"]
    (unit,) = chunk_units(ir, [], "standard")
    rows, _, unused = assigned(unit, {"questions": []})
    assert not unused
    assert "source_dependency" not in rows[0]["flags"]
    assert rows[2]["source_dependency_ids"] == third["requires"]
    assert "source_dependency" in rows[2]["flags"]
    assert not any(u.get("source_answer_frames") for u in chunk_units(ir, [], "standard", first_page=2))


def test_boxed_parts_keep_formula_fragments_and_remove_only_a_matching_answer_summary():
    options = ("1. Fast", "2. Medium", "3. Slow")
    ir = native_pages(
        (
            "Problem 1. Recurrences [6 points] (2 parts)",
            "Assume that all states are cached.",
            "\x1a",
            "(a) F(n) = F(n - 1) + 1",
            "\x1b",
            *options,
            "Solution: Fast",
            "F(n - 1), (b) F(n) = max \x1a",
            "\x1b",
            *options,
            "Solution: Slow",
            "Solution: Fast",
            "Slow",
        )
    )
    bracket = ir["blocks"][2]["regions"][0]["polygon"]
    bracket[2][1] = bracket[3][1] = 0.23
    first, second = objective_frames(ir["blocks"])
    assert first["stem"][0] == "p001-b003" and first["answer"] == ["p001-b009"]
    assert second["stem"][0] == "p001-b010" and second["answer"] == ["p001-b015"]
    assert second["layout"] == ["p001-b016", "p001-b017"]
    assert second["display_title"].endswith("(b)")
    ir["blocks"][-1]["raw_text"] = "Medium"
    assert objective_frames(ir["blocks"]) == []


def test_new_premise_applies_to_later_parts_and_ordering_links_to_its_recurrence():
    ir = native_pages((
        "Problem 1. Paths [6 points] (3 parts)",
        "Assume there is a target node.",
        "(a) [2 points] Give a recurrence relation for reaching the target.",
        "Solution: Reduce the distance by traversing one edge.",
        "For the remaining parts, assume the edges are directed.",
        "(b) [2 points] Give an ordering of subproblems.",
        "Solution: The recurrence relation depends on smaller distances.",
        "(c) [2 points] Give the base cases of your recurrence relation.",
        "Solution: The distance is zero at the target.",
    ))
    answer_edges = ir["blocks"][3]["regions"][0]["polygon"]
    answer_edges[0][0] = answer_edges[3][0] = 0.16
    first, second, third = objective_frames(ir["blocks"])
    assert first["answer"] == ["p001-b004"] and first["instructions"] == ["p001-b001", "p001-b002"]
    assert first["layout"] == ["p001-b001", "p001-b002", "p001-b005"]
    assert second["instructions"] == third["instructions"] == ["p001-b001", "p001-b002", "p001-b005"]
    assert second["requires"] == third["requires"] == ["p001-b003"]
    answer_edges[0][0] = answer_edges[3][0] = 0.1
    assert objective_frames(ir["blocks"])[0]["answer"] == ["p001-b004", "p001-b005"]


def test_parenthesized_scores_preserve_shared_process_and_hold_ocr_for_review():
    ir = native_pages(
        (
            "Problem 1 (6 points). Sequences",
            "Choose a starting sequence.",
            "(a)(2 points)",
            "Count the possible starting sequences.",
            "Solution. There are n permutations.",
            "We now define the following process:",
            "Remove one element from the sequence each step.",
        ),
        (
            "Solutions to the Final Examination 2",
            "(b) (2 points) Explain why this process terminates.",
            "Solution. Each step reduces the length.",
        ),
        (
            "Solutions to the Final Examination 3",
            "(c) (2 points) Describe the state after the last step.",
            "Solution.The sequence is empty.",
        ),
    )
    for b in ir["blocks"][5:7]:
        for point in b["regions"][0]["polygon"]:
            point[1] += 0.05
    ir["blocks"][-1]["extraction_method"] = "rapidocr-cpu"
    first, second, third = objective_frames(ir["blocks"])
    assert first["stem"] == ["p001-b003", "p001-b004"]
    assert first["answer"] == ["p001-b005"]
    assert second["instructions"] == third["instructions"] == ["p001-b001", "p001-b002", "p001-b006", "p001-b007"]
    assert second["answer"] == ["p002-b003"] and third["answer"] == ["p003-b003"]
    assert "p002-b001" in first["layout"] and "p003-b001" in second["layout"]
    assert "source_symbol" in third["review_flags"]
    (unit,) = chunk_units(ir, [], "standard", align_questions=True)
    rows, _, _ = assigned(unit, {"questions": []})
    assert rows[2]["source_instruction_ids"] == third["instructions"]
    assert "source_symbol" in rows[2]["flags"]
    ir["blocks"][0]["raw_text"] = "Problem 1 (7 points). Sequences"
    assert objective_frames(ir["blocks"]) == []


def test_exam_identity_is_preserved_as_layout_even_when_a_model_tries_to_extract_it():
    ir = native_pages((
        "Problem 1. [2 points] Information (2 parts)",
        "(a) [1 point] Write your name and email address on the cover page.",
        "Solution:OK!",
        "(b)[1 point] Write your name at the top of each page.",
        "Solution:OK!",
        "Problem 2.[3 points] Explain what a primary key is.",
        "It uniquely identifies a row.",
    ))
    for block in ir["blocks"]:
        block["extraction_method"] = "rapidocr-cpu"
    blocks = [b["id"] for b in ir["blocks"]]
    unit, technical = chunk_units(ir, [], "standard")
    _, refs, _ = assigned(unit, {"questions": []})
    assert [r["id"] for r in refs] == blocks[:5]
    with pytest.raises(ValueError, match="layout_marker_as_question"):
        assigned(unit, {"questions": [{"question": blocks[0]}]})
    assert technical["exam_section_start"] and technical["primary_block_ids"][0] == blocks[5]
    ir["blocks"][3]["raw_text"] = "(b) [1 point] Define mutual information."
    assert not any("source_scan_layout_ids" in unit for unit in chunk_units(ir, [], "standard"))


def test_unverified_legacy_sections_get_separate_units_without_declaring_their_answers():
    ir = native_pages((
        "Problem 1 (2 points). Two explicit parts",
        "(a) (1 point) Give the base case.",
        "Solution. Start at zero.",
        "(b) (1 point) Give the induction step.",
        "Solution. Advance to the next integer.",
        "Problem 2 (3 points). Incomplete multipart",
        "(a) (1 point) Find the next prime.",
        "Solution. Five.",
        "Problem 3 (2 points). An unverified section",
        "What is a composite number?",
        "An integer expressible as a product of two smaller positive integers.",
    ))
    units = chunk_units(ir, [], "standard", align_questions=True)
    assert [unit["primary_block_ids"][0] for unit in units] == ["p001-b001", "p001-b006", "p001-b009"]
    assert len(units[0]["source_answer_frames"]) == 2
    assert all("source_answer_frames" not in unit for unit in units[1:])
    assert ranges(units, ir) == [[unit] for unit in units]


def test_scanned_linked_choices_preserve_each_target_stem_without_its_solution():
    ir = native_pages(
        (
            "Problem 1. [2 points] Information (2 parts)",
            "(a) [1 point] Write your name on the cover page.",
            "Solution: OK!",
            "(b) [1 point] Write your name at the top of each page.",
            "Solution: OK!",
        ),
        (
            "Problem 2.[2 points] Running times",
            "Indicate whether these are polynomial or pseudopolynomial. (1point each)",
            "(a)Problem 3: Queue Search",
            "Polynomial",
            "Pseudopolynomial",
            "Solution: Polynomial",
            "(b)Problem4: Range Fit",
            "Polynomial",
            "Pseudopolynomial",
            "Solution:Pseudopolynomial",
        ),
        ("Problem 3.[3 points] QueueSearch", "The maximum time is O(n).", "Solution: Use BFS."),
        ("Problem 4.[3 points] Range Fit", "The maximum time is O(B).", "Solution: Try each bound."),
    )
    for block in ir["blocks"]:
        block["extraction_method"] = "rapidocr-cpu"
    first, second = objective_frames(ir["blocks"])
    assert first["answer"] == ["p002-b006"] and second["answer"] == ["p002-b010"]
    assert first["instructions"] == ["p002-b001", "p002-b002", "p003-b001", "p003-b002"]
    assert second["instructions"] == ["p002-b001", "p002-b002", "p004-b001", "p004-b002"]
    declared = next(unit for unit in chunk_units(ir, [], "standard") if unit.get("source_answer_frames"))
    rows, _, _ = assigned(declared, {"questions": []})
    assert [r["source_instruction_ids"] for r in rows] == [first["instructions"], second["instructions"]]
    assert all("source_symbol" in row["flags"] for row in rows)
    assert not any(unit.get("source_answer_frames") for unit in chunk_units(ir, [], "standard", last_page=2))
    ir["blocks"][-3]["raw_text"] = "Problem 4.[3 points] Different problem"
    assert objective_frames(ir["blocks"]) == []


def test_scanned_standalone_solutions_keep_their_tail_before_identified_scratch_paper():
    ir = native_pages(
        (
            "Problem 1. [2 points] Information (2 parts)",
            "(a) [1 point] Write your name on the cover page.", "Solution: OK!",
            "(b) [1 point] Write your name at the top of each page.", "Solution: OK!",
        ),
        (
            "Please solve problems (3) and (4) using dynamic programming.",
            "Provide the recurrence and running time.",
            "Problem 2.[2 points] Running times",
            "Indicate the time complexity of each. (1 point each)",
            "(a)Problem 3: First Problem", "Polynomial", "Pseudopolynomial", "Solution: Polynomial",
            "(b)Problem 4: Second Problem", "Polynomial", "Pseudopolynomial", "Solution: Polynomial",
        ),
        (
            "Quiz solutions", "Name.", "Problem 3.[4 points] First Problem",
            "Give an algorithm in O(n) time.", "Solution: Scan the list.",
        ),
        (
            "Quiz solutions", "Name.", "Problem 4.[4 points] Second Problem",
            "Give an algorithm in O(n²) time.", "Solution:", "Use a table indexed by both endpoints.",
            "(See scratch S1 for common mistakes.)",
        ),
        ("Quiz solutions", "Name.", "SCRATCHPAPER1.DONOTREMOVEFROMTHEEXAM.", "Common mistakes for Problem 4."),
    )
    for block in ir["blocks"]:
        block["extraction_method"] = "rapidocr-cpu"
        if block["raw_text"] == "Name.":
            for point in block["regions"][0]["polygon"]:
                point[1] -= 0.025
    _, _, first, second = objective_frames(ir["blocks"])
    assert first["answer"] == ["p003-b005"]
    assert second["stem"] == ["p004-b003", "p004-b004"]
    assert second["answer"] == ["p004-b005", "p004-b006", "p004-b007"]
    assert first["instructions"] == second["instructions"] == ["p002-b001", "p002-b002"]
    assert all("source_symbol" in frame["review_flags"] for frame in (first, second))
    assert not any(u.get("source_answer_frames") for u in chunk_units(ir, [], "standard", first_page=3))
    ir["blocks"][-2]["raw_text"] = "Continuation of the previous solution."
    assert objective_frames(ir["blocks"])[-1] == first


def test_scored_nested_judgments_keep_source_rubric_but_show_verdict_only_in_answer():
    from app.import_audit import audit_input

    ir = native_pages(
        (
            "Problem 1 (3 points). Samples",
            "Draw a random sample with replacement.",
            "(a) (1 point) Explain the sampling rule.",
            "Solution. The choices are independent.",
            "(b) (2 points) Write T or F next to each statement.",
            "• T Two draws can pick the same sample.",
        ),
        (
            "Solution. Replacement permits repeats.",
            "−an • F Each sample is distinct",
            "after two draws.",
            "Solution. Repeated draws can pick the same sample.",
        ),
    )
    blocks = {b["id"]: b for b in ir["blocks"]}
    first, true, false = objective_frames(ir["blocks"])
    assert first["answer"] == ["p001-b004"]
    assert true["stem"] == ["p001-b006"] and true["answer"] == ["p002-b001"]
    assert false["stem"] == ["p002-b002", "p002-b003"] and false["answer"] == ["p002-b004"]
    assert true["instructions"] == false["instructions"] == ["p001-b001", "p001-b002", "p001-b005"]
    assert "review_flags" not in true and false["review_flags"] == ["source_symbol"]
    (unit,) = chunk_units(ir, [], "standard")
    (_, true_row, false_row), _, _ = assigned(unit, {"questions": []})
    true_row["title"] = true_row["display_title"]
    false_row["title"] = false_row["display_title"]
    raw = source_of(true_row, blocks)
    display = source_of(true_row, blocks, display=True)
    assert "• T Two draws" in raw["stem"] and "判断" not in raw["answer"]
    assert "Two draws" in display["title"] and "Two draws" not in display["stem"] and "• T" not in display["stem"]
    assert display["answer"].startswith("**判断：正确**\n\nSolution.")
    assert "−an Each sample" in source_of(false_row, blocks, display=True)["stem"]
    assert source_of(false_row, blocks, display=True)["answer"].startswith("**判断：错误**")
    position = {b["id"]: i for i, b in enumerate(ir["blocks"])}
    item, _ = audit_input(true_row, ir["blocks"], position, {})
    assert item["inline_verdict"] == "T"
    assert not any(unit.get("source_answer_frames") for unit in chunk_units(ir, [], "standard", first_page=2))
    ir["blocks"][4]["raw_text"] = "(b) (2 points) Consider the following paragraphs."
    assert objective_frames(ir["blocks"]) == []


def test_legacy_scored_parts_require_evidence_for_unlabelled_formula_answers():
    ir = native_pages((
        "Problem 1 (3 points). Functions",
        "Use one variable throughout the exercise.",
        "(a) (2 points) Give a function for each of the two types:",
        "A(x) = x^2",
        "B(x) = x^3",
        "(b) (1 point) Explain why the functions are distinct.",
        "Solution. Their degrees differ.",
        "Problem 2 (1 point). Degree",
        "State the degree of a nonzero constant polynomial.",
        "Solution. The degree is zero.",
    ))
    for block in ir["blocks"][3:5]:
        for point in block["regions"][0]["polygon"]:
            point[0] += 0.24 if point[0] < 0.2 else 0
    first, second, standalone = objective_frames(ir["blocks"])
    assert first["stem"] == ["p001-b003"] and first["answer"] == ["p001-b004", "p001-b005"]
    assert first["review_flags"] == ["source_symbol"]
    assert second["answer"] == ["p001-b007"]
    assert standalone["stem"] == ["p001-b008", "p001-b009"] and standalone["answer"] == ["p001-b010"]
    ir["blocks"][4]["raw_text"] = "A(x) = x^3"
    assert objective_frames(ir["blocks"]) == [standalone]


def test_repeated_native_proof_squares_are_rendered_without_erasing_other_unknown_glyphs(monkeypatch):
    from contextlib import closing
    from io import BytesIO

    import pypdfium2 as pdfium
    from reportlab.pdfgen.canvas import Canvas

    from app.document_ir import pdf_lines
    from app.markdown_checks import unresolved_source_glyph
    from app.ocr_worker import render_scale

    stream = BytesIO()
    doc = Canvas(stream, pagesize=(650, 650), invariant=True)
    for y, text, x, mark in (
        (560, "The first proof is complete.", 557, "■"),
        (510, "The + term still needs review.", 557, "■"),
        (460, "The mark is part of the explanation.", 557, "+"),
        (410, "The middle mark needs inspection.", 370, "■"),
        (360, "The remaining expression equals", 557, "■"),
    ):
        doc.drawString(41, y, text)
        doc.drawString(x, y, mark)
    doc.showPage()
    doc.drawString(41, 560, "The isolated mark needs inspection.")
    doc.drawString(557, 560, "■")
    doc.save()
    unicode_at = pdfium.raw.FPDFText_GetUnicode

    def unreadable(*args):
        char = unicode_at(*args)
        return ord("�") if char in (ord("■"), ord("+")) else char

    monkeypatch.setattr(pdfium.raw, "FPDFText_GetUnicode", unreadable)
    with closing(pdfium.PdfDocument(stream.getvalue())) as document:
        first, second = document[0], document[1]
        image = first.render(scale=render_scale(*first.get_size())).to_pil()
        lines = pdf_lines(first, image.size, image=image)
        image2 = second.render(scale=render_scale(*second.get_size())).to_pil()
        (isolated,) = pdf_lines(second, image2.size, image=image2)
    assert [bool(line.get("pdf_proof_end")) for line in lines] == [True, True, False, False, False]
    assert not isolated.get("pdf_proof_end")
    assert all(line["text"].endswith("�") for line in lines)
    assert lines[0]["pdf_text"].endswith("■")
    assert "The � term" in lines[1]["pdf_text"] and lines[1]["pdf_text"].endswith("■")
    blocks = [{**line, "raw_text": line["text"], "extraction_method": "native-pdf"} for line in lines]
    assert [unresolved_source_glyph(block) for block in blocks] == [False, True, True, True, True]


def test_pdf_pseudocode_uses_native_instruction_columns_and_preserves_raw_lines():
    ir = native_pages(("LOOKUP(key)", "1 if key in cache", "2 return entry", "3 else", "4 return missing"))
    blocks = {b["id"]: b for b in ir["blocks"]}
    ids = list(blocks)
    raw = "\n".join(b["raw_text"] for b in blocks.values())
    assert unverified_pdf_code(ids, blocks) and join_blocks(ids, blocks, display=True) == raw
    for bid, x in zip(ids[1:], (0.195, 0.233, 0.197, 0.231), strict=True):
        blocks[bid]["pdf_instruction_x"] = x
    display = join_blocks(ids, blocks, display=True)
    assert "1 if key in cache\n2     return entry\n3 else\n4     return missing" in display
    assert "\x60\x60\x60text" in display and join_blocks(ids, blocks) == raw and not unverified_pdf_code(ids, blocks)


def test_select_instruction_remains_prose_while_sql_is_still_checked():
    assert inspect("Select one from the options below.") == []
    assert inspect("Select the structure that minimizes time.") == []
    assert inspect("select id from choices where id > 1") == [("unfenced_code", 1)]
    assert inspect("SELECT COUNT(*) FROM choices;") == [("unfenced_code", 1)]


def test_numbered_choices_with_a_previous_part_dependency_remain_linked():
    options = ("1. Heap", "2. List", "3. Queue")
    ir = native_pages(
        (
            "Problem 1. Workloads (2 parts)",
            "Select a structure for each workload.",
            "(a) Choose a structure for the input.",
            *options,
            "Solution: Heap, based on the ordering.",
            "(b) Use the result of part (a) to pick the next structure.",
            *options,
            "Solution: Queue.",
        )
    )
    assert objective_frames(ir["blocks"]) == []


def test_a_later_scan_does_not_hide_the_completed_native_section():
    ir = booklet()
    ir["blocks"] = [block for block in ir["blocks"] if block["id"] != "p003-b001"]
    for block in ir["blocks"]:
        if block["page"] == 3:
            block["extraction_method"] = "rapidocr-cpu"
    frames = objective_frames(ir["blocks"])
    assert [f["stem"][0] for f in frames] == ["p001-b005", "p002-b003"]


def test_display_uses_ink_positions_for_an_unbroken_superscript():
    ir = native_pages(("The runtime is Θ(V", "2", ")."))
    blocks = {b["id"]: b for b in ir["blocks"]}
    coords = [
        [[0.1, 0.20], [0.50, 0.20], [0.50, 0.216], [0.1, 0.216]],
        [[0.502, 0.199], [0.51, 0.199], [0.51, 0.206], [0.502, 0.206]],
        [[0.512, 0.20], [0.53, 0.20], [0.53, 0.216], [0.512, 0.216]],
    ]
    for block, coords in zip(blocks.values(), coords, strict=True):
        block["regions"][0]["polygon"] = coords
    ids = list(blocks)
    assert join_blocks(ids, blocks) == "The runtime is Θ(V\n2\n)."
    assert join_blocks(ids, blocks, display=True) == "The runtime is Θ(V²)."
    row = dict(question_block_ids=ids, answer_block_ids=[], title="The runtime is Θ(V")
    assert source_of(row, blocks, display=True)["stem"] == "The runtime is Θ(V²)."
    assert question_title(ids, blocks) == "The runtime is Θ(V²)."
    row.update(source_title_ids=ids, title=question_title(ids, blocks))
    assert source_of(row, blocks, display=True)["stem"] == ""
    blocks[ids[1]]["regions"][0]["polygon"][1][0] = 0.45
    blocks[ids[1]]["regions"][0]["polygon"][0][0] = 0.44
    assert join_blocks(ids, blocks, display=True) == join_blocks(ids, blocks)


def test_pdf_math_fragments_are_held_only_with_source_layout_evidence():
    ir = native_pages(("The term is √", "3 plus a constant.", "A normal line."))
    blocks = {b["id"]: b for b in ir["blocks"]}
    first, second, third = blocks.values()
    first["regions"][0]["polygon"] = [[0.1, 0.20], [0.5, 0.20], [0.5, 0.22], [0.1, 0.22]]
    second["regions"][0]["polygon"] = [[0.502, 0.204], [0.7, 0.204], [0.7, 0.222], [0.502, 0.222]]
    ids = list(blocks)
    assert split_pdf_math(ids, blocks)
    assert not split_pdf_math([ids[0], ids[2]], blocks)
    second["extraction_method"] = "docx"
    assert not split_pdf_math(ids, blocks)
    third["raw_text"] = "\x1a"
    assert split_pdf_math(ids, blocks)
