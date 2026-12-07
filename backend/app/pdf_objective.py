"""Recognize author-delimited question and answer ranges in native PDFs."""

import re
from collections import Counter
from decimal import Decimal

from .pdf_examples import bounds

INSTRUCTIONS_MARKER = "题目说明"
DEPENDENCY_MARKER = "前置小问"
SECTION = re.compile(r"^(?:problem|question|exercise)\s+\d+[.:)]\s+", re.I)
PART_COUNT = re.compile(r"\((\d{1,2})\s+(?:parts|items|subquestions)\)\s*$", re.I)
PART = re.compile(r"^\(([a-z])\)\s+(?:(T\s+F|True\s+False)\s+)?\S", re.I)
POINTS = re.compile(r"\[(\d+(?:\.\d+)?)\s+points?\]", re.I)
GRADED_PART = re.compile(r"^\(([a-z])\)\s+\[\d+(?:\.\d+)?\s+points?\]\s+\S", re.I)
BOXED_PART = re.compile(r"\(([a-z])\)\s+(?=\w+\([^)\n]+\)\s*=)", re.I)
ANSWER = re.compile(r"^(?:solution|answer|答案|解答)\s*[:：]\s*(.*)$", re.I)
OPTION = re.compile(r"^(\d{1,2})[.)]\s+(\S.*)$")
RUBRIC = re.compile(r"^(?:circle|choose|select|mark|indicate|for each)\b", re.I)
RUNNING_TITLE = re.compile(r"^(.+\b(?:exam|quiz|test)\s+(?:solutions?|answers?)(?:\s+name)?)\s+(\d+)$", re.I)
COVER_TITLE = re.compile(
    r"^(?:(?:final|midterm|practice)\s+)?(?:exam|quiz|test)\s+(?:solutions?|answers?)$", re.I
)
COVER_METADATA = re.compile(
    r"^(?:professors?|instructors?)\b|\b(?:spring|summer|fall|autumn|winter)\s+\d{4}$|"
    r"\b[A-Za-z]+\s+\d{1,2},\s+\d{4}$",
    re.I,
)
DEPENDENT = re.compile(
    r"\b(?:previous|preceding|earlier)\s+(?:parts?|questions?|answers?|results?)\b|"
    r"\b(?:from|in|of|using)\s+part\s*\(?[a-z]\b|上一[问题]|上[一各]部分",
    re.I,
)
PART_REFERENCE = re.compile(
    r"\bparts?\s+\(?([a-z])(?!\w)\)?(?:\s*([–—-]|through\b|to\b|and\b)\s*\(?([a-z])(?!\w)\)?)?",
    re.I,
)
FORWARD_REFERENCE = re.compile(
    r"\b(?:write|give|use|reuse|carry)\b[^.!?]{0,80}\b(?:in|for)\s+parts?\b", re.I
)
PRIOR_RESULT = re.compile(
    r"\byour\s+(?:recurrence relation|answers? to (?:the )?questions? above)\b", re.I
)
NEXT_PARTS = re.compile(
    r"\bfor the (?:following|remaining) (?:parts|subquestions)\b"
    r"|\b(?:solve|answer|complete)\b[^.!?]{0,80}\b(?:parts|subquestions)\s+below\b", re.I
)
RECURRENCE = re.compile(r"\b(?:give|derive|define|write|find|compute)\s+(?:an?|the)\s+recurrence\b", re.I)
USES_RECURRENCE = re.compile(r"\byour recurrence(?: relation)?\b", re.I)
ORDERING = re.compile(r"\b(?:order|ordering)\s+(?:of\s+)?(?:the\s+)?subproblems\b", re.I)
FIGURE_CAPTION = re.compile(r"^\s*(?:fig(?:ure)?\.?\s*\d+[.:]|图\s*\d+[.：:])", re.I)


def row_top(block):
    return min((point[1] for region in block.get("regions", ()) for point in region["polygon"]), default=1)


def running_headers(blocks):
    candidates = []
    seen = set()
    for block in blocks:
        page = block["page"]
        if page in seen:
            continue
        seen.add(page)
        if (
            block.get("extraction_method") == "native-pdf"
            and row_top(block) < 0.17
            and (match := RUNNING_TITLE.fullmatch(block["raw_text"].strip()))
        ):
            candidates.append((block["id"], (match[1].casefold(), int(match[2]) - page)))
    counts = Counter(key for _, key in candidates)
    return {bid for bid, key in candidates if counts[key] >= 2}


def words(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def choice_list(lines):
    options = []
    for line in reversed(lines):
        match = OPTION.fullmatch(line)
        if not match:
            break
        options.append((int(match[1]), words(match[2])))
    options.reverse()
    if not 3 <= len(options) <= 12 or [i for i, _ in options] != list(range(1, len(options) + 1)):
        return []
    return [text for _, text in options]


def objective_section(blocks, header_ids):
    if any(b.get("extraction_method") != "native-pdf" for b in blocks) or not (
        count := PART_COUNT.search(blocks[0]["raw_text"])
    ):
        return []
    visible = [b for b in blocks if b["id"] not in header_ids]
    lines = [b["raw_text"].strip() for b in visible]
    starts = [
        (i, m) for i, text in enumerate(lines) if (m := PART.match(text)) and visible[i]["kind"] != "code"
    ]
    if not 2 <= len(starts) <= 26 or len(starts) != int(count[1]):
        return []
    if [m[1].casefold() for _, m in starts] != [chr(97 + i) for i in range(len(starts))]:
        return []
    binary = all(m[2] for _, m in starts)
    rubric = lines[1 : starts[0][0]]
    if rubric and (
        len(rubric) > 6
        or sum(map(len, rubric)) > 750
        or not RUBRIC.match(rubric[0])
        or DEPENDENT.search(" ".join(rubric))
    ):
        return []

    frames = []
    expected_options = None
    shared = [b["id"] for b in visible[1 : starts[0][0]]]
    for (start, _), (end, _) in zip(starts, [*starts[1:], (len(visible), None)], strict=True):
        openings = [
            (i, m[1])
            for i in range(start + 1, end)
            if visible[i]["kind"] != "code" and (m := ANSWER.fullmatch(lines[i]))
        ]
        if len(openings) != 1:
            return []
        answer, first_line = openings[0]
        if DEPENDENT.search(" ".join(lines[start:answer])):
            return []
        title_end = answer
        if binary:
            if not re.match(r"^(?:true|false)\b", first_line, re.I):
                return []
        else:
            options = choice_list(lines[start + 1 : answer])
            if (
                not options
                or (expected_options is not None and options != expected_options)
                or not any((words(first_line) + " ").startswith(option + " ") for option in options if option)
            ):
                return []
            expected_options = options
            title_end -= len(options)
        lead = visible[start:title_end]
        frames.append(
            dict(
                stem=[b["id"] for b in visible[start:answer]],
                answer=[b["id"] for b in visible[answer:end]],
                layout=[],
                instructions=shared,
                title=[b["id"] for b in lead] if all(b["kind"] == "paragraph" for b in lead)
                and len(" ".join(lines[start:title_end])) < 500 else [],
            )
        )
    return frames


def attach_layout(blocks, frames):
    # Preserve the original ordering across running headers and shared prefaces.
    ownership = {bid: frame for frame in frames for bid in frame["stem"] + frame["answer"]}
    current = frames[0]
    for block in blocks:
        bid = block["id"]
        if bid in ownership:
            current = ownership[bid]
        else:
            current["layout"].append(bid)
    return frames


def boxed_starts(blocks):
    starts = []
    for i, b in enumerate(blocks):
        text = b["raw_text"].strip()
        match = BOXED_PART.search(text)
        if not match or b["kind"] == "code":
            continue
        start = i
        if "\x1a" not in text:
            previous = next((j for j in range(i - 1, max(0, i - 5), -1)
                             if blocks[j]["page"] == b["page"] and blocks[j]["raw_text"].strip() == "\x1a"), None)
            if previous is None:
                continue
            regions = blocks[previous].get("regions", [])
            if not regions or not row_top(blocks[previous]) <= row_top(b) <= bounds(regions[0]["polygon"])[3]:
                continue
            start = previous
        starts.append((start, match[1].casefold()))
    return starts


def nearby_code_overlay(block, previous, answer):
    if (
        not block["raw_text"].strip().isdecimal()
        or len(block["raw_text"].strip()) > 2
        or not answer
        or len(block.get("regions", [])) != 1
    ):
        return False
    left, top, right, bottom = bounds(block["regions"][0]["polygon"])
    if previous["page"] != block["page"] or row_top(previous) <= bottom:
        return False
    for line in answer:
        if (
            line["page"] != block["page"]
            or len(line.get("regions", [])) != 1
            or not re.match(r"^\s*\d+\s+(?:else\s+)?if\b.*=", line["raw_text"], re.I)
        ):
            continue
        x1, y1, x2, y2 = bounds(line["regions"][0]["polygon"])
        if x1 + 0.025 < left < right < x2 and y1 <= top < bottom <= y2:
            return True
    return False


def part_references(text):
    refs = set()
    for first, separator, last in PART_REFERENCE.findall(text):
        lo = ord(first.casefold()) - ord("a")
        hi = ord(last.casefold()) - ord("a") if last else lo
        refs.update((lo, hi) if separator.casefold() == "and" else range(min(lo, hi), max(lo, hi) + 1))
    return refs


def following_premise(blocks, answer, end):
    def left(block):
        regions = block.get("regions", [])
        return bounds(regions[0]["polygon"])[0] if regions else None

    margin, inset = left(blocks[0]), left(blocks[answer])
    if margin is None or inset is None or inset - margin < 0.025:
        return end
    start = end
    while start > answer + 1:
        block = blocks[start - 1]
        x = left(block)
        if block["kind"] != "paragraph" or x is None or abs(x - margin) > 0.012:
            break
        start -= 1
    text = " ".join(b["raw_text"].strip() for b in blocks[start:end])
    return start if NEXT_PARTS.search(text) else end


def numbered_parts(blocks, header_ids):
    if any(b.get("extraction_method") != "native-pdf" for b in blocks):
        return []
    visible = [b for b in blocks if b["id"] not in header_ids]
    lines = [b["raw_text"].strip() for b in visible]
    count_match = PART_COUNT.search(lines[0])
    count = int(count_match[1]) if count_match else 1
    if not 1 <= count <= 26:
        return []
    graded = [(i, m[1].casefold()) for i, text in enumerate(lines) if (m := GRADED_PART.match(text))
              and visible[i]["kind"] != "code"]
    boxed = []
    if not graded and count > 1:
        boxed = boxed_starts(visible)
    starts = graded or boxed
    if not starts and count == 1 and POINTS.search(lines[0]):
        first_answer = next((i for i, line in enumerate(lines) if ANSWER.fullmatch(line)), len(lines))
        if not any(map(PART.match, lines[1:first_answer])):
            starts = [(0, "a")]
    if (
        [label for _, label in starts] != [chr(ord("a") + i) for i in range(count)]
        or [i for i, _ in starts] != sorted({i for i, _ in starts})
    ):
        return []
    shared = [b["id"] for b in visible[:starts[0][0]]]
    if not shared and count > 1:
        return []
    if graded and (score := POINTS.search(lines[0])):
        if sum(Decimal(POINTS.search(lines[i])[1]) for i, _ in graded) != Decimal(score[1]):
            return []
    frames = []
    previous_choices = []
    options = None
    later_premise = []
    recurrence = None
    dependencies = [set() for _ in starts]
    for n, ((start, label), (end, _)) in enumerate(zip(starts, [*starts[1:], (len(lines), "")], strict=True)):
        openings = [
            (i, m[1]) for i in range(start + 1, end)
            if visible[i]["kind"] != "code" and (m := ANSWER.fullmatch(lines[i]))
        ]
        if not openings:
            return []
        answer, first_line = openings[0]
        if boxed:
            current_options = choice_list(lines[start:answer])
            if (
                not current_options
                or not any("\x1b" in line for line in lines[start:answer])
                or (options is not None and options != current_options)
            ):
                return []
            options = current_options
            chosen = {re.sub(r"\W", "", label.casefold())
                      for label in re.split(r"\s+(?:or|and)\s+|[,;/]", first_line, flags=re.I)}
            if not chosen <= {re.sub(r"\W", "", option) for option in options}:
                return []
            previous_choices.append(chosen)
        if len(openings) > 1:
            if not boxed or n + 1 != count or len(openings) != 2:
                return []
            summary, first_choice = openings[1]
            if summary != answer + 1 or end - summary != count:
                return []
            if any(re.sub(r"\W", "", text.casefold()) not in chosen for text, chosen in zip(
                [first_choice, *lines[summary + 1:end]], previous_choices, strict=True
            )):
                return []
            end = summary
        if not first_line and end == answer + 1:
            return []

        part_premise = shared + later_premise
        if graded and n + 1 < count:
            last_answer = following_premise(visible, answer, end)
            later_premise.extend(b["id"] for b in visible[last_answer:end])
            end = last_answer
            if not first_line and end == answer + 1:
                return []
        stem_blocks, answer_blocks = visible[start:answer], []
        review = set()
        for i in range(answer, end):
            block = visible[i]
            if nearby_code_overlay(block, visible[i - 1], answer_blocks):
                review.add("source_symbol")
            else:
                answer_blocks.append(block)
        if any(FIGURE_CAPTION.match(line) for line in lines[start:answer]) and not any(
            block["kind"] == "image" for block in stem_blocks
        ):
            review.add("unresolved_image")
        prompt = " ".join(lines[start:answer])
        response = " ".join(lines[answer:end])
        refs = part_references(prompt + " " + response)
        dependencies[n].update(i for i in refs if i < n)
        if RECURRENCE.search(prompt):
            recurrence = n
        elif recurrence is not None and (
            USES_RECURRENCE.search(prompt) or (ORDERING.search(prompt) and re.search(r"\brecurrence\b", response, re.I))
        ):
            dependencies[n].add(recurrence)
        elif not refs and (DEPENDENT.search(prompt) or PRIOR_RESULT.search(prompt)):
            dependencies[n].update(range(n))
            review.add("source_dependency")
        if FORWARD_REFERENCE.search(prompt):
            for i in part_references(prompt):
                if n < i < count:
                    dependencies[i].add(n)
        frames.append(dict(
            stem=[b["id"] for b in stem_blocks],
            answer=[b["id"] for b in answer_blocks],
            layout=[],
            instructions=part_premise,
            section=visible[0]["id"],
            **({"display_title": f"{lines[0]} ({label})"} if boxed else {}),
            **({"review_flags": sorted(review)} if review else {}),
        ))
    for frame, parents in zip(frames, dependencies, strict=True):
        if parents:
            frame["requires"] = [frames[i]["stem"][0] for i in sorted(parents)]
    return frames


def publisher_credits(blocks):
    page = [b for b in blocks if b["page"] == blocks[-1]["page"]]
    if (
        3 <= len(page) <= 8
        and all(row_top(b) <= 0.36 and b["kind"] == "paragraph" and b.get("extraction_method") == "native-pdf"
                for b in page)
        and page[1]["raw_text"].strip().startswith(("https://", "http://"))
        and re.match(r"^For information about citing\b.*\bTerms of Use\b.*https?://", page[-1]["raw_text"], re.I | re.S)
        and not any(SECTION.match(b["raw_text"].strip()) or "?" in b["raw_text"] for b in page)
    ):
        return {b["id"] for b in page}
    return set()


def objective_frames(blocks):
    if not any(b.get("extraction_method") == "native-pdf" for b in blocks):
        return []
    sections = [
        i for i, b in enumerate(blocks) if b["kind"] != "code" and SECTION.match(b["raw_text"].strip())
    ]
    headers = running_headers(blocks) | publisher_credits(blocks)
    frames = []
    for start, end in zip(sections, [*sections[1:], len(blocks)] if sections else [], strict=True):
        section = blocks[start:end]
        found = objective_section(section, headers) or numbered_parts(section, headers)
        if not found:
            continue
        attach_layout(section, found)
        prefix = blocks[:start]
        if (
            start == sections[0]
            and headers
            and 1 <= len(prefix) <= 4
            and COVER_TITLE.fullmatch(prefix[-1]["raw_text"].strip())
            and all(COVER_METADATA.search(b["raw_text"].strip()) for b in prefix[:-1])
            and all(
                b["page"] == blocks[start]["page"]
                and row_top(b) < 0.25
                and b["kind"] == "paragraph"
                and b.get("extraction_method") == "native-pdf"
                and not re.search(r"[?？=<>$]", b["raw_text"])
                for b in prefix
            )
        ):
            found[0]["layout"][:0] = [b["id"] for b in prefix]
        frames.extend(found)
    return frames
