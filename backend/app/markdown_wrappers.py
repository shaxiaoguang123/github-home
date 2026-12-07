"""Project allowlisted static document wrappers into Markdown."""

import re

from .markdown_checks import FENCE
from .question_extraction import DOC_WIDGET_IMPORT, markdown_faq_preamble

TABS = re.compile(r'<Tabs(?: groupId="[\w-]+")?>')
ITEM = re.compile(r'<TabItem value="([\w .+()/\-]{1,60})">')


def annotate_tabs(blocks):
    first = markdown_faq_preamble(blocks)
    if not first or {
        match[1] for block in blocks[:first] if (match := DOC_WIDGET_IMPORT.fullmatch(block["raw_text"]))
    } != {"Tabs", "TabItem"}:
        return
    fence = None
    start = None
    edits = []
    items = 0
    child = None
    for i, block in enumerate(blocks[first:], first):
        line = block["raw_text"].strip()
        if marker := FENCE.fullmatch(block["raw_text"]):
            if not fence:
                fence = marker[1]
            elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
        elif not fence:
            if TABS.fullmatch(line):
                if start is None:
                    start, edits, items, child = i, [(block, "")], 0, None
                else:
                    start = None
                continue
            if start is None:
                continue
            if child is None and (item := ITEM.fullmatch(line)) and item[1].strip():
                child = i
                edits.append((block, f"\n**{item[1].strip()}**\n"))
                continue
            if line == "</TabItem>" and child is not None and i > child + 1:
                child = None
                items += 1
                edits.append((block, ""))
                continue
            if line == "</Tabs>" and child is None and items >= 2:
                span = [blocks[start]["id"], block["id"]]
                for wrapper, markdown in [*edits, (block, "")]:
                    wrapper.update(markdown_wrapper=span, wrapper_markdown=markdown)
                start = None
                continue
        if start is not None and (child is None or (not fence and line.startswith(("<Tab", "</Tab")))):
            start = None


SUMMARY = re.compile(r"<summary>([^<>{}\r\n]{1,160})</summary>")


def annotate_details(blocks, frames):
    """Project plain summaries inside positively detected FAQ answers."""
    if not frames:
        return
    by_id = {b["id"]: b for b in blocks}
    for frame in frames:
        answer = [by_id[bid] for bid in frame["answer"]]
        fence = None
        start = None
        depth = 0
        for i, block in enumerate(answer):
            line = block["raw_text"]
            if marker := FENCE.fullmatch(line):
                if not fence:
                    fence = marker[1]
                elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                    fence = None
                continue
            if fence:
                continue
            if line.lstrip().startswith("<details"):
                if depth == 0 and line == "<details>" and i + 1 < len(answer):
                    start = i if SUMMARY.fullmatch(answer[i + 1]["raw_text"]) else None
                else:
                    start = None
                depth += 1
            elif depth and line == "</details>":
                depth -= 1
                if start is not None and depth == 0 and i > start + 2:
                    opening, summary = answer[start : start + 2]
                    label = SUMMARY.fullmatch(summary["raw_text"])[1].strip()
                    if label:
                        span = [opening["id"], block["id"]]
                        for item, markdown in ((opening, ""), (summary, f"\n**{label}**\n"), (block, "")):
                            item.update(markdown_wrapper=span, wrapper_markdown=markdown)
                if depth == 0:
                    start = None
            elif line.lstrip().startswith(("<summary", "</summary", "</details")) and (start is None or i != start + 1):
                start = None
