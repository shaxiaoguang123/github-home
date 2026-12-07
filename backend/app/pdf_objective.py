"""Recognize complete objective-question sections in the author's PDF text."""

import re
from collections import Counter

INSTRUCTIONS_MARKER = "题目说明"
SECTION = re.compile(r"^(?:problem|question|exercise)\s+\d+[.:)]\s+", re.I)
PART_COUNT = re.compile(r"\((\d{1,2})\s+(?:parts|items|subquestions)\)\s*$", re.I)
PART = re.compile(r"^\(([a-z])\)\s+(?:(T\s+F|True\s+False)\s+)?\S", re.I)
ANSWER = re.compile(r"^(?:solution|answer|答案|解答)\s*[:：]\s*(\S.*)$", re.I)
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
    r"\b(?:previous|preceding|earlier)\s+(?:part|question|answer|result)\b|"
    r"\b(?:from|in|of|using)\s+part\s*\(?[a-z]\b|上一[问题]|上[一各]部分",
    re.I,
)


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
    # Running titles can be inside a continued question. Keep their original
    # positions in its span so chunking can keep the complete pair together.
    ownership = {bid: frame for frame in frames for bid in frame["stem"] + frame["answer"]}
    current = frames[0]
    for block in blocks:
        bid = block["id"]
        if bid in ownership:
            current = ownership[bid]
        else:
            current["layout"].append(bid)
    return frames


def objective_frames(blocks):
    if not any(b.get("extraction_method") == "native-pdf" for b in blocks):
        return []
    sections = [
        i for i, b in enumerate(blocks) if b["kind"] != "code" and SECTION.match(b["raw_text"].strip())
    ]
    headers = running_headers(blocks)
    frames = []
    for start, end in zip(sections, [*sections[1:], len(blocks)] if sections else [], strict=True):
        found = objective_section(blocks[start:end], headers)
        if not found:
            continue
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
