"""Project static Docusaurus tabs into Markdown without evaluating the source."""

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
                    wrapper.update(mdx_tabs=span, mdx_tab_markdown=markdown)
                start = None
                continue
        if start is not None and (child is None or (not fence and line.startswith(("<Tab", "</Tab")))):
            start = None
