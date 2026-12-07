"""Recognize author-delimited question and answer ranges in PDFs."""

import re
from collections import Counter
from decimal import Decimal

from .pdf_examples import bounds

INSTRUCTIONS_MARKER = "题目说明"
DEPENDENCY_MARKER = "前置小问"
SECTION = re.compile(r"^(?:problem|question|exercise)\s+\d+[.:)]\s+", re.I)
LEGACY_SECTION = re.compile(r"^(?:problem|question|exercise)\s+\d+\s+\((\d+(?:\.\d+)?)\s*points?\)\.\s+\S", re.I)
LEGACY_PART = re.compile(r"^\(([a-z])\)\s*\((\d+(?:\.\d+)?)\s*points?\)(?=\s|$)", re.I)
SCORED_SECTION = re.compile(r"^(?:problem|question)\s+(\d+)[.:]\s*\[(\d+(?:\.\d+)?)\s*points?\]\s*(\S.*)$", re.I)
LINKED_CHOICE = re.compile(r"^\(([a-z])\)\s*(?:problem|question)\s*(\d+)\s*:\s*(\S.*)$", re.I)
EACH_POINT = re.compile(r"\(1\s*point\s+each\)\.?$", re.I)
SCANNED_RUBRIC = re.compile(
    r"^(?:please\s+)?(?:solve|answer|complete)\s+(?:problems|questions)\s+"
    r"(?P<numbers>\(\d+\)(?:\s*,?\s*(?:and\s+)?\(\d+\))+)\s+using\s+\S", re.I
)
SCAN_SCRATCH_HEADING = re.compile(r"^scratchpaper\d+\.?donotremovefromthe(?:exam|quiz|test)\.?$", re.I)
PART_COUNT = re.compile(r"\((\d{1,2})\s+(?:parts|items|subquestions)\)\s*$", re.I)
PART = re.compile(r"^\(([a-z])\)\s+(?:(T\s+F|True\s+False)\s+)?\S", re.I)
POINTS = re.compile(r"\[(\d+(?:\.\d+)?)\s+points?\]", re.I)
GRADED_PART = re.compile(r"^\(([a-z])\)\s+\[\d+(?:\.\d+)?\s+points?\]\s+\S", re.I)
BOXED_PART = re.compile(r"\(([a-z])\)\s+(?=\w+\([^)\n]+\)\s*=)", re.I)
ANSWER = re.compile(r"^(?:solution|answer|答案|解答)\s*[:：]\s*(.*)$", re.I)
LEGACY_ANSWER = re.compile(r"^solution\s*[.:]\s*(.*)$", re.I)
TRUE_FALSE_RUBRIC = re.compile(
    r"\b(?:write|mark|indicate)\s+(?:T or F|true or false)\b.*\b(?:statements?|assertions?)\b", re.I
)
VERDICT_BULLET = re.compile(r"^(?:(?P<fragment>[-−][^\W_]{1,6})\s+)?[•●]\s+(?P<verdict>[TF])\s+(?P<statement>\S.*)$")
FUNCTION_REQUEST = re.compile(r"\b(?:write|give|find|derive)\b[^.!?]{0,70}\bfunction[s]?\b"
                              r"[^.!?]{0,90}\bfor each of the (two|three|four|five|six|[2-6])\b[^.!?]*:$", re.I)
FUNCTION_ASSIGNMENT = re.compile(r"\b([A-Za-z])\s*\([A-Za-z]\)\s*=")
LEGACY_RUNNING_TITLE = re.compile(r"^solutionsto(?:the)?(?:final|midterm)examination(\d*)$", re.I)
COPYRIGHT = re.compile(r"^copyright\s+(?:©|@|\(c\))?\s*\d{4}\b", re.I)
IDENTITY_HEADING = re.compile(r"^(?:problem|question)\s+1[.:]\s*\[(\d)\s*points?\]\s+information\s+\((\d) parts\)$", re.I)
IDENTITY_PART = re.compile(
    r"^\(([a-z])\)\s*\[1\s*point\]\s*write your name(?: and (?:school )?email address)?\s+"
    r"(?:on the cover page|at the top of (?:each|every) page)[.!]$", re.I
)
ACKNOWLEDGEMENT = re.compile(r"^(?:solution|answer)\s*:\s*ok[.!]?$", re.I)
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
PROCESS_REFERENCE = re.compile(r"\b(?:this|the) process\b", re.I)
EQUATION_REFERENCE = re.compile(r"\bequation\s*\((\d+)\)", re.I)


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


def legacy_layout(blocks):
    titles = []
    for i, block in enumerate(blocks):
        raw = block["raw_text"].strip()
        if row_top(block) >= 0.12 or not (title := LEGACY_RUNNING_TITLE.fullmatch(re.sub(r"\s+", "", raw))):
            continue
        page = block["page"]
        ids = [block["id"]]
        if not title[1]:
            if i + 1 == len(blocks) or (number := blocks[i + 1])["page"] != page:
                continue
            glyph = number["raw_text"].strip()
            unreadable = (
                glyph in {"?", "�"} and (number.get("confidence") or 1) < 0.30 and number.get("regions")
                and bounds(number["regions"][0]["polygon"])[0] >= 0.8
            )
            if (glyph != str(page) and not unreadable) or abs(row_top(number) - row_top(block)) > 0.02:
                continue
            ids.append(number["id"])
        elif title[1] != str(page):
            continue
        titles.append((page, ids))
    if len({page for page, _ in titles}) < 2:
        return set()
    markers = {bid for _, ids in titles for bid in ids}
    title_ids = {ids[0] for _, ids in titles}
    for i, header in enumerate(blocks):
        if header["id"] not in title_ids:
            continue
        # Native text order can put isolated, unreadable glyphs before the heading printed above them.
        for previous in reversed(blocks[max(0, i - 8):i]):
            if (
                previous["page"] != header["page"] or previous.get("extraction_method") != "native-pdf"
                or not re.fullmatch(r"(?:[�■]\s*){1,8}", previous["raw_text"].strip())
                or not previous.get("regions")
            ):
                break
            if row_top(previous) >= row_top(header) + 0.07:
                markers.add(previous["id"])
    return markers


def exam_identity_layout(blocks):
    for i, first in enumerate(blocks):
        if first["page"] > 2:
            break
        if first.get("extraction_method") not in {"rapidocr-cpu", "native-pdf"} or first.get("kind") != "paragraph":
            continue
        heading = IDENTITY_HEADING.fullmatch(first.get("raw_text", "").strip())
        if not heading or heading[1] != heading[2] or row_top(first) >= 0.25:
            continue
        count = int(heading[2])
        items = blocks[i + 1:i + 1 + 2 * count]
        if not 2 <= count <= 3 or len(items) != 2 * count or any(
            b["page"] != first["page"] or b.get("kind") != "paragraph"
            or b.get("extraction_method") not in {"rapidocr-cpu", "native-pdf"} for b in items
        ):
            continue
        if all(
            (match := IDENTITY_PART.fullmatch(question["raw_text"].strip()))
            and match[1].casefold() == chr(ord("a") + n)
            and ACKNOWLEDGEMENT.fullmatch(answer["raw_text"].strip())
            for n, (question, answer) in enumerate(zip(items[::2], items[1::2], strict=True))
        ):
            return {b["id"] for b in [first, *items]}
    return set()


def linked_choice_frames(blocks):
    if not exam_identity_layout(blocks):
        return []
    sections = {}
    for i, block in enumerate(blocks):
        if block["kind"] != "paragraph" or not (match := SCORED_SECTION.match(block["raw_text"].strip())):
            continue
        if match[1] in sections:
            return []
        sections[match[1]] = (i, Decimal(match[2]))
    frames = []
    entries = list(sections.values())
    ends = dict(zip((i for i, _ in entries), [*(i for i, _ in entries[1:]), len(blocks)], strict=True))
    for start, score in entries:
        end = ends[start]
        section = blocks[start:end]
        lines = [b["raw_text"].strip() for b in section]
        first = next((i for i, line in enumerate(lines) if LINKED_CHOICE.fullmatch(line)), 0)
        if not 2 <= first <= 7 or not RUBRIC.match(lines[1]) or not EACH_POINT.search(lines[first - 1]):
            continue
        local = []
        options = None
        for anchor in range(first, len(lines), 4):
            if len(lines) - anchor < 4 or not (choice := LINKED_CHOICE.fullmatch(lines[anchor])):
                break
            labels = [words(line) for line in lines[anchor + 1:anchor + 3]]
            answer = ANSWER.fullmatch(lines[anchor + 3])
            linked = sections.get(choice[2])
            if (
                not all(label and len(label.split()) <= 4 for label in labels)
                or len(set(labels)) != 2 or (options and options != labels)
                or not answer or words(answer[1]) not in labels or not linked or linked[0] < end
                or choice[1].casefold() != chr(ord("a") + len(local))
            ):
                break
            target = linked[0]
            target_title = SCORED_SECTION.match(blocks[target]["raw_text"].strip())
            if words(choice[3]).replace(" ", "") != words(target_title[3]).replace(" ", ""):
                break
            stop = next((i for i in range(target + 1, min(ends[target], target + 64)) if (
                ANSWER.fullmatch(blocks[i]["raw_text"].strip()) or blocks[i]["page"] != blocks[target]["page"]
            )), None)
            if stop is None or stop <= target + 1 or not ANSWER.fullmatch(blocks[stop]["raw_text"].strip()):
                break
            options = labels
            local.append(dict(
                stem=[block["id"] for block in section[anchor:anchor + 3]],
                answer=[section[anchor + 3]["id"]],
                layout=[],
                instructions=[block["id"] for block in [*section[:first], *blocks[target:stop]]],
                review_flags=["source_symbol"],
            ))
        cutoff = first + 4 * len(local)
        tail = section[cutoff:]
        if 2 <= len(local) == score and (not tail or (end < len(blocks) and all(
            b["page"] == blocks[end]["page"] > section[cutoff - 1]["page"] and row_top(b) < 0.12 for b in tail
        ))):
            frames.extend(attach_layout(section[:cutoff], local))
    if frames:
        frames.extend(scanned_standalone_frames(blocks, sections))
    return sorted(frames, key=lambda frame: frame["stem"][0])


def scanned_standalone_frames(blocks, sections):
    frames = []
    starts = sorted(i for i, _ in sections.values())
    for i, block in enumerate(blocks):
        rubric = SCANNED_RUBRIC.match(block["raw_text"].strip())
        if not rubric or block.get("extraction_method") != "rapidocr-cpu":
            continue
        stop = next((j for j in starts if j > i), len(blocks))
        guidance = blocks[i:stop]
        numbers = re.findall(r"\d+", rubric["numbers"])
        if (
            not 1 <= len(guidance) <= 6 or not 2 <= len(numbers) == len(set(numbers)) <= 12
            or any(b["page"] != block["page"] or b["kind"] != "paragraph" for b in guidance)
            or any(num not in sections or sections[num][0] < stop for num in numbers)
        ):
            continue
        for num in numbers:
            start = sections[num][0]
            page = blocks[start]["page"]
            finish = next((j for j in range(start + 1, len(blocks)) if blocks[j]["page"] != page), len(blocks))
            if row_top(blocks[start]) >= 0.25 or blocks[start].get("extraction_method") != "rapidocr-cpu" or any(
                start < j < finish for j in starts
            ):
                continue
            if finish < len(blocks):
                next_page = blocks[finish]["page"]
                following = next((b for b in blocks[finish:] if row_top(b) >= 0.13 or b["page"] != next_page), None)
                if next_page != page + 1 or not following or following["page"] != next_page or not (
                    SCORED_SECTION.match(following["raw_text"].strip())
                    or SCAN_SCRATCH_HEADING.fullmatch(re.sub(r"\s+", "", following["raw_text"]))
                ):
                    continue
            visible = blocks[start:finish]
            openings = [(k, match[1]) for k, b in enumerate(visible) if (match := ANSWER.fullmatch(b["raw_text"].strip()))]
            if len(openings) != 1:
                continue
            answer, first_line = openings[0]
            if answer < 2 or (not first_line and answer == len(visible) - 1) or any(
                PART.match(b["raw_text"].strip()) for b in visible[1:answer]
            ):
                continue
            frames.append(dict(
                stem=[b["id"] for b in visible[:answer]], answer=[b["id"] for b in visible[answer:]],
                layout=[], instructions=[b["id"] for b in guidance], review_flags=["source_symbol"],
            ))
    counts = Counter(frame["stem"][0] for frame in frames)
    return [frame for frame in frames if counts[frame["stem"][0]] == 1]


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


def process_premise(blocks, answer, end, next_stem):
    if not PROCESS_REFERENCE.search(next_stem):
        return end
    candidates = []
    for i in range(answer + 1, end):
        previous, current = blocks[i - 1:i + 1]
        if current["page"] != previous["page"] or not current.get("regions") or not previous.get("regions"):
            continue
        x, y, _, _ = bounds(current["regions"][0]["polygon"])
        margin, _, _, _ = bounds(blocks[0]["regions"][0]["polygon"])
        bottom = bounds(previous["regions"][0]["polygon"])[3]
        if abs(x - margin) <= 0.015 and y - bottom >= 0.04:
            candidates.append(i)
    text = " ".join(b["raw_text"].strip() for b in blocks[candidates[0]:end]) if len(candidates) == 1 else ""
    if re.search(r"\bthe following process\s*:", text, re.I):
        return candidates[0]
    return end


def binary_statement(match):
    return " ".join(text for text in (match["fragment"], match["statement"]) if text)


def uncertain_legacy_symbols(block):
    from .markdown_checks import unresolved_source_glyph

    return (block.get("extraction_method") != "native-pdf" or unresolved_source_glyph(block)
            or re.search(r"=\s*\.|=[ \t]+[<>]", block["raw_text"]))


def binary_group(blocks, start, end, instructions, section):
    lines = [b["raw_text"].strip() for b in blocks[start:end]]
    graded = LEGACY_PART.match(lines[0])
    bullets = [(i, match) for i, line in enumerate(lines) if (match := VERDICT_BULLET.fullmatch(line))]
    if not graded or not 2 <= len(bullets) <= 26 or Decimal(graded[2]) != len(bullets):
        return []
    first = bullets[0][0]
    rubric = " ".join(lines[:first]).replace("\u0002", "")
    if not 1 <= first <= 6 or not TRUE_FALSE_RUBRIC.search(rubric):
        return []
    group = blocks[start:end]
    if any(b["kind"] != "paragraph" or b.get("extraction_method") != "native-pdf" for b in group):
        return []
    shared = instructions + [b["id"] for b in group[:first]]
    prior = set(shared)
    uncertain_context = any(uncertain_legacy_symbols(block) for block in blocks[:start + first] if block["id"] in prior)
    frames = []
    for (i, mark), (end, _) in zip(bullets, [*bullets[1:], (len(group), None)], strict=True):
        openings = [j for j in range(i + 1, end) if LEGACY_ANSWER.fullmatch(lines[j])]
        if len(openings) != 1 or any(re.match(r"^[•●]", line) for line in lines[i + 1:end]):
            return []
        answer = openings[0]
        if not LEGACY_ANSWER.fullmatch(lines[answer])[1] and end == answer + 1:
            return []
        uncertain = uncertain_context or mark["fragment"] or any(uncertain_legacy_symbols(b) for b in group[i:end])
        frames.append(dict(
            stem=[b["id"] for b in group[i:answer]], answer=[b["id"] for b in group[answer:end]],
            layout=[], instructions=shared, section=section,
            display_title=" ".join([binary_statement(mark), *lines[i + 1:answer]]), inline_verdict=mark["verdict"],
            **({"review_flags": ["source_symbol"]} if uncertain else {}),
        ))
    return frames


def displayed_functions(blocks, start, end):
    prompt = blocks[start]["raw_text"].strip()
    count = FUNCTION_REQUEST.search(prompt) if blocks[start].get("regions") else None
    if not count or not 2 <= end - start <= 7:
        return False
    names = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
    expected = names[count[1].lower()] if not count[1].isdigit() else int(count[1])
    x, _, _, bottom = bounds(blocks[start]["regions"][0]["polygon"])
    symbols = []
    for block in blocks[start + 1:end]:
        if block["page"] != blocks[start]["page"] or block["kind"] != "paragraph" or not block.get("regions"):
            return False
        left, top, _, _ = bounds(block["regions"][0]["polygon"])
        line = block["raw_text"].strip()
        if left - x < 0.10 or top - bottom < 0.004 or not FUNCTION_ASSIGNMENT.match(line) or re.search(r"[A-Za-z]{4,}", line):
            return False
        symbols.extend(FUNCTION_ASSIGNMENT.findall(line))
    return len(symbols) == len(set(symbols)) == expected


def numbered_parts(blocks, header_ids):
    legacy = LEGACY_SECTION.match(blocks[0]["raw_text"].strip())
    if not legacy and any(b.get("extraction_method") != "native-pdf" for b in blocks):
        return []
    visible = [b for b in blocks if b["id"] not in header_ids and not (
        legacy and (not b["raw_text"].strip() or (row_top(b) >= 0.86 and COPYRIGHT.match(b["raw_text"].strip())))
    )]
    lines = [b["raw_text"].strip() for b in visible]
    count_match = PART_COUNT.search(lines[0])
    count = int(count_match[1]) if count_match else 1
    if not 1 <= count <= 26:
        return []
    graded = [(i, m[1].casefold()) for i, text in enumerate(lines) if (m := GRADED_PART.match(text))
              and visible[i]["kind"] != "code"]
    if legacy:
        parts = [(i, m) for i, text in enumerate(lines) if (m := LEGACY_PART.match(text))
                 and visible[i]["kind"] != "code"]
        if parts:
            if not 2 <= len(parts) <= 26 or sum(Decimal(m[2]) for _, m in parts) != Decimal(legacy[1]):
                return []
            graded = [(i, m[1].casefold()) for i, m in parts]
            count = len(graded)
        else:
            opening = next((i for i, line in enumerate(lines) if LEGACY_ANSWER.fullmatch(line)), 0)
            if opening < 2 or any(map(PART.match, lines[1:opening])) or any(re.fullmatch(r"[�\s]+", line) for line in lines):
                return []
    boxed = []
    if not graded and count > 1:
        boxed = boxed_starts(visible)
    starts = graded or boxed
    if not starts and count == 1 and (legacy or POINTS.search(lines[0])):
        first_answer = next((i for i, line in enumerate(lines) if (LEGACY_ANSWER if legacy else ANSWER).fullmatch(line)), len(lines))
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
    equations = {}
    answer_mark = LEGACY_ANSWER if legacy else ANSWER
    nested = []
    for n, ((start, label), (end, _)) in enumerate(zip(starts, [*starts[1:], (len(lines), "")], strict=True)):
        openings = [
            (i, m[1]) for i in range(start + 1, end)
            if visible[i]["kind"] != "code" and (m := answer_mark.fullmatch(lines[i]))
        ]
        formulas = not openings and legacy and bool(graded) and n + 1 < count and displayed_functions(visible, start, end)
        if not openings and not formulas:
            return []
        answer, first_line = (start + 1, lines[start + 1]) if formulas else openings[0]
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
            if legacy and n + 1 == count and not dependencies[n]:
                nested = binary_group(visible, start, end, shared + later_premise, visible[0]["id"])
                if nested:
                    break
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
            if legacy and last_answer == end and visible[0].get("regions"):
                next_prompt = " ".join(lines[end:next(
                    (i for i in range(end + 1, len(lines)) if answer_mark.fullmatch(lines[i])), len(lines)
                )])
                last_answer = process_premise(visible, answer, end, next_prompt)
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
        if legacy:
            source = stem_blocks + answer_blocks
            source += [b for b in visible[:start] if b["id"] in part_premise]
            if formulas or any(map(uncertain_legacy_symbols, source)):
                review.add("source_symbol")
            dependencies[n].update(equations[num] for num in EQUATION_REFERENCE.findall(prompt) if num in equations)
            for line in lines[start:answer]:
                if "=" in line and (number := re.search(r"\s+\((\d+)\)(?:\s|$)", line)):
                    equations.setdefault(number[1], n)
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
    for frame, parents in zip(frames, dependencies[:len(frames)], strict=True):
        if parents:
            frame["requires"] = [frames[i]["stem"][0] for i in sorted(parents)]
    return frames + nested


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
    linked_choices = linked_choice_frames(blocks)
    if not any(b.get("extraction_method") == "native-pdf" for b in blocks):
        return linked_choices
    sections = [
        i for i, b in enumerate(blocks) if b["kind"] != "code"
        and (SECTION.match(b["raw_text"].strip()) or LEGACY_SECTION.match(b["raw_text"].strip()))
    ]
    headers = running_headers(blocks) | publisher_credits(blocks) | legacy_layout(blocks)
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
    return sorted([*frames, *linked_choices], key=lambda frame: frame["stem"][0]) if linked_choices else frames
