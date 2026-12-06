"""Identify explicit AsciiDoc question lists while retaining every source line."""

import re

from .markdown_checks import CODE, FENCE

ANCHOR = re.compile(r"\[\[([A-Za-z_][\w.-]*)\]\]")
TERM = re.compile(r"(\S(?:.*[^:])?)::[ \t]*$")
INDENT = re.compile(r"([ \t]+)(\S.*)")
INLINE_CODE = re.compile(r"(`[^`\n]+`)")
PLACEHOLDER = re.compile(r"<([A-Za-z_]\w*(?:/[A-Za-z_]\w*)*)>")


def adjacent(first, second):
    return (
        first["page"] == second["page"] and first["line"] is not None and second["line"] == first["line"] + 1
    )


def complete_description(blocks):
    for i, block in enumerate(blocks):
        listing = block.get("adoc_listing")
        if (listing and not listing[1]) or (block["raw_text"] == "----" and not listing):
            return False
        if i:
            prev = blocks[i - 1]
            attached = "+" in (prev["raw_text"], block["raw_text"])
            if not (adjacent(prev, block) or attached or (listing and listing == prev.get("adoc_listing"))):
                return False
    return bool(blocks and blocks[-1]["raw_text"] != "+")


def mark_inline_parameters(blocks):
    prose = [b for b in blocks if not b.get("adoc_listing") and "``" not in b["raw_text"]]
    names = {
        name
        for b in prose
        for command in INLINE_CODE.findall(b["raw_text"])
        for placeholder in PLACEHOLDER.findall(command)
        for name in placeholder.split("/")
    }
    if not names:
        return
    for block in prose:
        text = block.get("markdown", block["raw_text"])
        pieces = INLINE_CODE.split(text)
        for i in range(0, len(pieces), 2):
            pieces[i] = PLACEHOLDER.sub(lambda m: "`" + m[0] + "`" if m[1] in names else m[0], pieces[i])
        display = "".join(pieces)
        if text != display:
            block["markdown"] = display


def annotate(blocks):
    # shortcut: use paired, separately anchored description lists as dialect evidence.
    if any(b["extraction_method"] != "text" or FENCE.match(b["raw_text"]) for b in blocks):
        return
    raw = [b["raw_text"] for b in blocks]
    listings = []
    start = None
    for i, line in enumerate(raw):
        if start is not None:
            if line == "----" and blocks[i]["page"] == blocks[start]["page"]:
                listings.append((start, i))
                start = None
            continue
        if i and line == "----" and raw[i - 1] == "+" and adjacent(blocks[i - 1], blocks[i]):
            start = i
    if start is not None:
        listings.append((start, None))
    code = {i for first, last in listings for i in range(first, len(raw) if last is None else last + 1)}
    titles = []
    for i in range(len(raw) - 2):
        if (
            i not in code
            and (match := ANCHOR.fullmatch(raw[i]))
            and (term := TERM.fullmatch(raw[i + 1]))
            and (description := INDENT.fullmatch(raw[i + 2]))
            and adjacent(blocks[i], blocks[i + 1])
            and adjacent(blocks[i + 1], blocks[i + 2])
        ):
            titles.append((i, match[1], term[1].rstrip(), description))
    if len(titles) < 2 or len({t[1] for t in titles}) != len(titles):
        return

    for i, _, title, description in titles:
        blocks[i]["adoc_layout"] = True
        blocks[i + 1]["adoc_title"] = title
        if (
            i >= 2
            and i - 1 not in code
            and raw[i - 2][:1].isalpha()
            and len(raw[i - 2]) >= 3
            and raw[i - 1] == "-" * len(raw[i - 2])
            and adjacent(blocks[i - 2], blocks[i - 1])
            and blocks[i - 1]["page"] == blocks[i]["page"]
            and blocks[i]["line"] > blocks[i - 1]["line"] + 1
        ):
            blocks[i - 2].update(adoc_chapter=True, adoc_layout=True)
            blocks[i - 1]["adoc_layout"] = True
        if description[2][0].isalpha() and not CODE.match(description[2]):
            j = i + 2
            indent = description[1]
            while j < len(raw) and raw[j].startswith(indent) and adjacent(blocks[j - 1], blocks[j]):
                blocks[j]["markdown"] = raw[j][len(indent) :]
                j += 1

    for first, last in listings:
        end_id = blocks[last]["id"] if last is not None else None
        for block in blocks[first : last + 1 if last is not None else None]:
            block.update(kind="code", adoc_listing=[blocks[first]["id"], end_id])

    for (anchor, *_), end in zip(titles, [t[0] for t in titles[1:]] + [len(blocks)], strict=True):
        if end < len(blocks) and blocks[end - 2].get("adoc_chapter"):
            end -= 2
        description = blocks[anchor + 2 : end]
        if complete_description(description):
            mark_inline_parameters(description)
        else:
            blocks[anchor + 1]["adoc_unverified"] = True

    chapter = []
    for i, block in enumerate(blocks):
        if block.get("adoc_chapter"):
            chapter = [raw[i]]
        block["chapter_path"] = chapter
        if raw[i] == "+" and i not in code and titles[0][0] < i < len(raw) - 1:
            block["markdown"] = ""
