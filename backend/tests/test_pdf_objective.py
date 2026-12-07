from app.markdown_checks import inspect, join_blocks, question_title, source_of, split_pdf_math
from app.parallel_import import smaller_unit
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
