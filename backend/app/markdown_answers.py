"""Recover source-authored questions with explicit Markdown answer structure."""

import re

from .markdown_checks import FENCE

HEADING = re.compile(r"^(#{1,6})[ \t]+")
NUMBERED = re.compile(
    r"^(#{1,6})[ \t]+"
    r"""(?:<a (?:name|id)=(?:[\w.-]+|"[\w.-]+"|'[\w.-]+')></a>\s*)?"""
    r"(\d{1,5})[.)、．]\s*(.*?)\s*$",
    re.I,
)
SUMMARY = re.compile(
    r"^<summary>\s*(?:<(?P<bold>b|strong)>\s*)?"
    r"(?:(?:参考)?答案|解答|(?:correct )?answer|solution)"
    r"\s*(?(bold)</(?P=bold)>\s*)</summary>$",
    re.I,
)


ANSWER_KEY = re.compile(
    r"^(#{1,5})[ \t]+(?:answer key|solutions?|(?:参考)?答案(?:汇总|索引)?|解答(?:汇总)?)\s*[:：]?\s*$",
    re.I,
)


def structure_lines(blocks):
    if not blocks or any(b.get("extraction_method") != "text" for b in blocks):
        return []
    visible = []
    fence = None
    for block in blocks:
        raw = block["raw_text"]
        part = ""
        if match := FENCE.fullmatch(raw):
            marker, suffix = match.groups()
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not suffix.strip():
                fence = None
        elif fence is None and block["kind"] != "code":
            part = raw.strip()
        visible.append(part)
    return visible


def answer_details(blocks):
    """Keep the labelled boundary and omit only paired presentation tags."""
    visible = structure_lines(blocks)
    starts = [i for i, line in enumerate(visible) if (heading := NUMBERED.fullmatch(line)) and heading[3]]
    if not starts:
        return []
    frames = []
    for start, end in zip(starts, [*starts[1:], len(blocks)], strict=True):
        region = visible[start + 1 : end]
        starts_details = [
            i for i, part in enumerate(region, start + 1) if part.lower().startswith("<details")
        ]
        ends_details = [i for i, part in enumerate(region, start + 1) if part.lower() == "</details>"]
        if len(starts_details) != 1 or len(ends_details) != 1:
            continue
        opener, closer = starts_details[0], ends_details[0]
        if closer <= opener + 1:
            continue
        heading_depth = len(HEADING.match(visible[start])[1])
        if any(
            (m := HEADING.match(part)) and len(m[1]) <= heading_depth for part in visible[start + 1 : opener]
        ):
            continue
        opening = visible[opener]
        if not opening.lower().startswith("<details>"):
            continue
        label = opening[9:].strip()
        body = opener + 1
        layout = [opener, closer]
        if not label:
            label = visible[body]
            layout.append(body)
            body += 1
        if body >= closer or not SUMMARY.fullmatch(label):
            continue
        stop = closer
        if visible[body].lower() == "<p>" and visible[stop - 1].lower() == "</p>":
            layout.extend([body, stop - 1])
            body += 1
            stop -= 1
        if stop <= body:
            continue
        if closer + 1 < end and visible[closer + 1] == "---":
            layout.append(closer + 1)
        frames.append(
            dict(
                stem=[b["id"] for b in blocks[start:opener]],
                answer=[b["id"] for b in blocks[body:stop]],
                layout=[blocks[i]["id"] for i in layout],
            )
        )
    return frames


def numbered_answer_key(blocks):
    """Match disjoint question and answer sections by their stated number and title."""
    if not any(ANSWER_KEY.fullmatch(b["raw_text"].strip()) for b in blocks):
        return []
    visible = structure_lines(blocks)
    keys = [(i, len(m[1])) for i, line in enumerate(visible) if (m := ANSWER_KEY.fullmatch(line))]
    if len(keys) != 1:
        return []
    key, depth = keys[0]
    end = next(
        (i for i in range(key + 1, len(visible)) if (m := HEADING.match(visible[i])) and len(m[1]) <= depth),
        len(visible),
    )

    def numbered(start, stop):
        headings = []
        for i in range(start, stop):
            m = NUMBERED.fullmatch(visible[i])
            if m and len(m[1]) == depth + 1:
                headings.append((i, int(m[2]), " ".join(m[3].casefold().split())))
        return headings

    questions = numbered(0, key)
    answers = numbered(key + 1, end)
    q_numbers = {n for _, n, _ in questions}
    a_numbers = {n for _, n, _ in answers}
    if (
        not questions
        or len(q_numbers) != len(questions)
        or len(a_numbers) != len(answers)
        or q_numbers != a_numbers
    ):
        return []
    indexed = {
        n: (i, stop, title)
        for (i, n, title), (stop, _, _) in zip(answers, [*answers[1:], (end, 0, "")], strict=True)
    }
    frames = []
    for (i, n, title), (stop, _, _) in zip(questions, [*questions[1:], (key, 0, "")], strict=True):
        answer, answer_stop, answer_title = indexed[n]
        if not title or (answer_title and answer_title != title) or answer_stop <= answer + 1:
            return []
        frames.append(
            dict(
                stem=[b["id"] for b in blocks[i:stop]],
                answer=[b["id"] for b in blocks[answer + 1 : answer_stop]],
                layout=[blocks[answer]["id"]],
            )
        )
    frames[0]["layout"].append(blocks[key]["id"])
    if questions[0][0] == 1 and HEADING.match(visible[0]) and not NUMBERED.fullmatch(visible[0]):
        frames[0]["layout"].append(blocks[0]["id"])
    return frames
