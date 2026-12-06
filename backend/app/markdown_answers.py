"""Recover source-authored questions with collapsible Markdown answers."""

import re

from .markdown_checks import FENCE

HEADING = re.compile(r"^(#{1,6})[ \t]+")
NUMBERED = re.compile(
    r"^(?:#{1,6})[ \t]+"
    r"""(?:<a (?:name|id)=(?:[\w.-]+|"[\w.-]+"|'[\w.-]+')></a>\s*)?"""
    r"\d{1,5}[.)、．]\s*\S",
    re.I,
)
SUMMARY = re.compile(
    r"^<summary>\s*(?:<(?P<bold>b|strong)>\s*)?"
    r"(?:(?:参考)?答案|解答|(?:correct )?answer|solution)"
    r"\s*(?(bold)</(?P=bold)>\s*)</summary>$",
    re.I,
)


def answer_details(blocks):
    """Keep the labelled boundary and omit only paired presentation tags."""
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
    starts = [i for i, line in enumerate(visible) if NUMBERED.match(line)]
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
