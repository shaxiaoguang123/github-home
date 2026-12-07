"""Conservative source reconstruction. Never run source code or infer missing program text."""

import json
import os
import re
import shutil
import subprocess
from collections import ChainMap
from contextvars import ContextVar

from .config import ROOT

FENCE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
CODE = re.compile(
    r"^\s*(?:#include\s*[<\"]|(?:int|void|double|float|char|bool|auto|const)\s*\*?\s+\w+\s*[(=;]|(?:std::)?(?:cout|cin)\s*[<>]{2}|delete\s+\w+;|(?:async )?def\s+\w+\(|(?:from\s+[\w.]+\s+)?import\s+[\w.]+\s*$|print\(|(?:public |private )?(?:static )?class\s+\w+\s*[:{]|(?:let|const|var)\s+\w+\s*=|function\s+\w+\("
    r"|(?:INSERT INTO|CREATE TABLE)[ \t]+\w+"
    r"|SELECT[ \t]+(?:DISTINCT[ \t]+)?(?:\*|[-+]?\d|[\w.]+[(,;]|"
    r"[\w.]+[ \t]+FROM[ \t]+(?:[\"\x60\[]|[\w.]+[ \t]*(?:$|[,;]|(?:WHERE|JOIN|GROUP|ORDER|LIMIT|AS)\b))))",
    re.I,
)
COMPLEX = re.compile(r"[`~$|<>\\*\[\]]|^\s*(?:#|[-+] |\d+\. |    |\t)", re.M)
LITERAL_INTRO = re.compile(r"^(?![#>]|\.\.|[-*+]\s|\d+[.)]\s)(?!\s).*?(?<!:)::[ \t]*$")
RST_CODE = re.compile(r"^\.\. code-block::[ \t]+([A-Za-z0-9_+#.-]{1,32})[ \t]*$")
RST_OPTION = re.compile(r"^[ \t]+:[A-Za-z][\w-]*:")
MARKDOWN_DEFINITION = re.compile(r"^ {0,3}\[(?!\^)[^\]\r\n]+\]:", re.M)
MARKDOWN_REFERENCE_MARKER = "Markdown 链接定义"
PDF_CODE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{2,45}\([^=\n]*\)$")
PDF_CODE_ROW = re.compile(r"^(\d{1,3})(?:[ \t]+(\S.*))?$")
PDF_CODE_CONTROL = re.compile(r"^(?:if|else|for|while|repeat|until)\b", re.I)
PDF_CODE_ACTION = re.compile(r"^(?:return|store|initialize|assign|set|use|compute|visit|add|break)\b", re.I)
HARD = {
    "unsafe_link",
    "image_source",
    "raw_html",
    "render_error",
    "render_unavailable",
    "empty_render",
    "too_large",
}


def display_text(block):
    text = block.get("pdf_text", block["raw_text"])
    positions = set(block.get("scan_spaces", ()))
    return "".join((" " if i in positions else "") + ch for i, ch in enumerate(text)) if positions else text


def unresolved_source_glyph(block):
    raw = block["raw_text"]
    if (
        block.get("extraction_method") == "native-pdf" and block.get("pdf_proof_end")
        and raw.rstrip().endswith("�") and block.get("pdf_text", "").rstrip().endswith("■")
    ):
        raw = raw.rstrip()[:-1]
    return "�" in raw


def pdf_exponent(before, number, after):
    digits = number["raw_text"].strip()
    if (
        not re.fullmatch(r"[0-9]{1,3}", digits)
        or not re.search(r"[OΘΩ]\([^()\n]+$", before["raw_text"])
        or not after["raw_text"].lstrip().startswith(")")
        or number["order"] != before["order"] + 1
        or after["order"] != number["order"] + 1
        or any(b["page"] != number["page"] or b.get("extraction_method") != "native-pdf"
               or len(b.get("regions", [])) != 1 for b in (before, number, after))
    ):
        return ""
    from .pdf_examples import bounds

    (_, y, x, bottom), (left, top, _, lower), (_, next_y, _, _) = (
        bounds(b["regions"][0]["polygon"]) for b in (before, number, after)
    )
    height = bottom - y
    if (
        not height
        or not -0.18 * height <= left - x <= 0.6 * height
        or not 0 < lower - top < 0.8 * height
        or not y - height * 0.6 <= top <= y + height * 0.2
        or lower >= bottom - height * 0.25
        or abs(next_y - y) > height * 0.3
    ):
        return ""
    return digits.translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))


def split_pdf_math(ids, blocks):
    from .pdf_examples import bounds

    # shortcut: detect evidenced split math glyphs; arbitrary formulas need a verifiable source layout.
    for index, bid in enumerate(ids):
        block = blocks[bid]
        if block.get("extraction_method") != "native-pdf" or block.get("kind") != "paragraph":
            continue
        text = block["raw_text"].rstrip()
        if "\x1a" in text or "\x1b" in text:
            return True
        if not text.endswith("√") or index + 1 == len(ids):
            continue
        next_block = blocks[ids[index + 1]]
        if (
            next_block.get("extraction_method") != "native-pdf"
            or next_block.get("kind") != "paragraph"
            or next_block["page"] != block["page"]
            or next_block["order"] != block["order"] + 1
            or len(block.get("regions", [])) != 1
            or len(next_block.get("regions", [])) != 1
            or not re.match(r"^\s*[0-9A-Za-z(−±]", next_block["raw_text"])
        ):
            continue
        _, top, right, bottom = bounds(block["regions"][0]["polygon"])
        left, next_top, next_right, _ = bounds(next_block["regions"][0]["polygon"])
        height = bottom - top
        if height > 0 and abs(next_top - top) <= 0.5 * height and left <= right + height and next_right >= right:
            return True
    return False


def numbered_pdf_code(ids, blocks):
    # shortcut: verify numbered routines with native glyph positions; review other PDF code layouts.
    runs = {}
    for start, bid in enumerate(ids):
        header = blocks[bid]
        if header.get("extraction_method") != "native-pdf" or not PDF_CODE_NAME.fullmatch(header["raw_text"].strip()):
            continue
        rows = []
        for offset in range(start + 1, len(ids)):
            block = blocks[ids[offset]]
            if (
                block.get("extraction_method") != "native-pdf"
                or block["page"] != header["page"]
                or block["order"] != header["order"] + offset - start
                or not (row := PDF_CODE_ROW.fullmatch(display_text(block).strip()))
                or int(row[1]) != offset - start
            ):
                break
            rows.append((row[2] or "", block.get("pdf_instruction_x")))
        if (
            len(rows) < 4
            or not any(PDF_CODE_CONTROL.match(line) for line, _ in rows)
            or not any(PDF_CODE_ACTION.match(line) for line, _ in rows)
        ):
            continue
        length = len(rows) + 1
        positions = [x for line, x in rows if line]
        runs[start] = length, None
        if any(x is None for x in positions):
            continue
        tiers = []
        for x in sorted(positions):
            if not tiers or x - tiers[-1] > 0.008:
                tiers.append(x)
        step = min((b - a for a, b in zip(tiers, tiers[1:])), default=1)
        if step < 0.015 or any(abs((x - tiers[0]) - round((x - tiers[0]) / step) * step) > 0.008 for x in positions):
            continue
        width = len(str(len(rows)))
        listing = [display_text(header).strip()]
        for number, (line, x) in enumerate(rows, start=1):
            gap = " " * (1 + 4 * round((x - tiers[0]) / step)) if line else ""
            listing.append(f"{number:>{width}}{gap}{line}")
        runs[start] = length, wrap("\n".join(listing), "text")
    return runs


def unverified_pdf_code(ids, blocks):
    return any(listing is None for _, listing in numbered_pdf_code(ids, blocks).values())


def join_blocks(ids, blocks, display=False):
    parts = []
    prev = None
    skip = 0
    pdf_code = numbered_pdf_code(ids, blocks) if display else {}
    positions = {bid: i for i, bid in enumerate(ids)} if display else {}
    checked_wrappers = {}
    exponents = {
        i: value
        for i in range(1, len(ids) - 1)
        if display and (value := pdf_exponent(*(blocks[k] for k in ids[i - 1 : i + 2])))
    }
    for offset, bid in enumerate(ids):
        if offset < skip:
            continue
        b = blocks[bid]
        if prev and offset not in exponents and offset - 1 not in exponents:
            gap = 2 if (
                "image" in (b.get("kind"), prev.get("kind"))
                or (display and b.get("extraction_method") == "docx")
            ) else 1
            if (
                b.get("extraction_method") == "text"
                and prev.get("line")
                and b.get("line")
                and b["page"] == prev["page"]
            ):
                gap = max(1, b["line"] - prev["line"])
            parts.append("\n" * gap)
        if offset in exponents:
            parts.append(exponents[offset])
        elif offset in pdf_code and pdf_code[offset][1]:
            length, listing = pdf_code[offset]
            parts.append("\n" + listing + "\n")
            skip = offset + length
            prev = blocks[ids[skip - 1]]
            continue
        elif display and (span := b.get("markdown_wrapper") or b.get("mdx_tabs")):
            first, last = span
            key = (first, last)
            if key not in checked_wrappers:
                start, end = positions.get(first), positions.get(last)
                first_order, last_order = blocks[first]["order"], blocks[last]["order"]
                checked_wrappers[key] = (
                    start is not None and end is not None and end - start == last_order - first_order
                    and all(blocks[k]["order"] == i for i, k in enumerate(ids[start : end + 1], first_order))
                )
            replacement = b.get("wrapper_markdown", b.get("mdx_tab_markdown", ""))
            parts.append(replacement if checked_wrappers[key] else b["raw_text"])
        elif display and (listing := b.get("adoc_listing")):
            first, last = listing
            if bid == first and last:
                length = blocks[last]["order"] - b["order"] + 1
                group = ids[offset : offset + length]
                if (
                    len(group) == length
                    and group[-1] == last
                    and all(
                        blocks[k].get("adoc_listing") == listing and blocks[k]["order"] == b["order"] + i
                        for i, k in enumerate(group)
                    )
                ):
                    parts.append("\n" + wrap(join_blocks(group[1:-1], blocks), "text") + "\n")
                    skip = offset + length
                    prev = blocks[last]
                    continue
            if not prev or prev.get("adoc_listing") != listing:
                parts.append("[原文代码段不完整]\n")
            parts.append(b["raw_text"])
        elif display and b.get("table_start"):
            start, end = b["table_start"], b["table_end"]
            group = [f"p{b['page']:03}-b{i:03}" for i in range(start, end + 1)] if end - start < 100 else []
            aid = b.get("table_image")
            if (
                aid
                and group
                and ids[offset : offset + len(group)] == group
                and all(blocks[k].get("table_image") == aid for k in group)
            ):
                raw = "\n".join(blocks[k]["raw_text"] for k in group)
                parts.append(
                    f"\n![第 {b['page']} 页表格原图](/api/files/{aid}/download)\n\n"
                    + wrap(raw, "text")
                    + "\n"
                )
                skip = offset + len(group)
            else:
                if not prev or (prev["page"], prev.get("table_start")) != (b["page"], start):
                    parts.append("[表格原图或行不完整，请核对原页]\n")
                parts.append(b["raw_text"])
        else:
            parts.append(b.get("markdown", display_text(b)) if display else b["raw_text"])
        prev = b
    return "".join(parts)


def source_title(block):
    return block.get("adoc_title") or block.get("faq_title") or display_text(block).strip()


def question_title(ids, blocks):
    if any(pdf_exponent(*(blocks[i] for i in ids[j : j + 3])) for j in range(len(ids) - 2)):
        return " ".join(line.strip() for line in join_blocks(ids, blocks, display=True).splitlines() if line.strip())
    return " ".join(source_title(blocks[i]) for i in ids)


def annotate_references(text, blocks):
    if not MARKDOWN_DEFINITION.search(text):
        return
    result, = render([dict(value="\n".join(text.splitlines()), document_references=True)])
    by_line = {b["line"]: b for b in blocks}
    for first, last in result.get("layout", []):
        for line in range(first, last + 1):
            if b := by_line.get(line):
                b["markdown_reference_layout"] = True
    for start, end, first, last in result.get("uses", []):
        definitions = [by_line[n]["id"] for n in range(first, last + 1) if n in by_line]
        for line in range(start, end + 1):
            if line in by_line and definitions:
                by_line[line].setdefault("markdown_definition_ids", []).extend(definitions)


def definition_ids(ids, blocks):
    present = set(ids)
    return sorted(
        {definition for bid in ids for definition in blocks[bid].get("markdown_definition_ids", [])} - present,
        key=lambda bid: blocks[bid]["order"],
    )


def with_definitions(text, ids, blocks):
    return text + "\n\n" + "\n".join(blocks[bid]["raw_text"] for bid in ids) if ids else text


def source_of(row, blocks, display=False):
    ids = row["question_block_ids"]
    title_ids = row.get("source_title_ids") or (
        [ids[0]] if source_title(blocks[ids[0]]) == row["title"].strip() else []
    )
    full = question_title(title_ids, blocks)
    if (
        full != row["title"]
        or len(full) >= 500
        or CODE.search(full)
        or any(blocks[i].get("table_start") for i in title_ids)
        or any(blocks[i].get("markdown_definition_ids") for i in title_ids)
    ):
        title_ids = []
    stem = ids[len(title_ids) :] if ids[: len(title_ids)] == title_ids else ids
    split = len(title_ids)
    if stem is not ids and 0 < split < len(ids) - 1 and pdf_exponent(
        *(blocks[i] for i in ids[split - 1 : split + 2])
    ):
        stem = ids
    answer = row["answer_block_ids"]
    instructions = row.get("source_instruction_ids", [])
    if instructions and stem and stem is not ids:
        from .pdf_objective import OPTION

        if not OPTION.match(blocks[stem[0]]["raw_text"].strip()):
            stem = ids
    scan_spaces = sum(len(blocks[i].get("scan_spaces", ())) for i in ids + answer)
    stem_definitions = definition_ids(instructions + stem, blocks)
    answer_definitions = definition_ids(answer, blocks)
    verdict = ""
    if display and row.get("inline_verdict"):
        from .pdf_objective import VERDICT_BULLET, binary_statement

        head = blocks[ids[0]]
        if (match := VERDICT_BULLET.fullmatch(head["raw_text"].strip())) and match["verdict"] == row["inline_verdict"]:
            verdict = "正确" if match["verdict"] == "T" else "错误"
            statement = binary_statement(match)
            full_statement = " ".join([statement, *(blocks[bid]["raw_text"].strip() for bid in ids[1:])])
            if full_statement == row["title"] and not match["fragment"] and not split_pdf_math(ids, blocks):
                stem = []
            else:
                blocks = ChainMap({ids[0]: {**head, "markdown": statement}}, blocks)
    stem_text = "\n\n".join(
        text for text in (join_blocks(instructions, blocks, display), join_blocks(stem, blocks, display)) if text
    )
    answer_text = join_blocks(answer, blocks, display)
    if verdict:
        answer_text = f"**判断：{verdict}**\n\n{answer_text}"
    return dict(
        title=row["title"],
        stem=stem_text,
        answer=answer_text,
        **({"markdown_definition_blocks": {"stem": stem_definitions, "answer": answer_definitions}}
           if stem_definitions or answer_definitions else {}),
        **({"scan_spaces": scan_spaces} if scan_spaces else {}),
        table_crops=[
            dict(
                page=blocks[i]["page"],
                first=blocks[i]["table_start"],
                last=blocks[i]["table_end"],
                attachment=blocks[i]["table_image"],
            )
            for i in ids + answer
            if blocks[i].get("table_image") and i == f"p{blocks[i]['page']:03}-b{blocks[i]['table_start']:03}"
        ],
        question_blocks=ids,
        answer_blocks=answer,
        **({"inline_verdict": row["inline_verdict"]} if row.get("inline_verdict") else {}),
        **({"source_section_id": row["source_section_id"]} if row.get("source_section_id") else {}),
        asciidoc=bool(blocks[ids[0]].get("adoc_title") and not blocks[ids[0]].get("adoc_unverified")),
        declared_answer_boundary=bool(row.get("declared_answer_boundary")),
        answer_follows_stem=not answer
        or max(blocks[i]["order"] for i in ids) < min(blocks[i]["order"] for i in answer),
        pages=sorted({blocks[i]["page"] for i in ids + answer + instructions}),
    )


def language(text):
    if re.search(r"std::|\b(?:cout|cin)\s*[<>]{2}|#include\s*<iostream>|\bnew\s+\w+", text):
        return "cpp"
    if re.search(r"(?m)^\s*(?:def\s+\w+\(|from\s+\w+\s+import\b|print\()", text):
        return "python"
    if re.search(r"(?im)^\s*(?:SELECT .* FROM |INSERT INTO |CREATE TABLE )", text):
        return "sql"
    if re.search(r"(?m)^\s*(?:function\s+\w+\(|console\.log\()", text):
        return "javascript"
    return "text"


def wrap(text, lang):
    width = max([2] + [len(m) for m in re.findall(r"`+", text)]) + 1
    fence = "`" * width
    return fence + lang + "\n" + text + "\n" + fence


def wrap_literals(lines):
    """Preserve source bytes inside explicitly introduced, indented literal blocks."""
    parts = []
    copied = 0
    for i, line in enumerate(lines[:-2]):
        if i < copied or lines[i + 1].strip():
            continue
        directive = RST_CODE.fullmatch(line)
        if directive:
            if i and lines[i - 1].strip():
                continue
        elif not LITERAL_INTRO.fullmatch(line):
            continue
        start = i + 2
        while start < len(lines) and not lines[start].strip():
            start += 1
        if directive and (start == len(lines) or RST_OPTION.match(lines[start])):
            continue
        end = start
        while end < len(lines) and (not lines[end].strip() or lines[end].startswith(("  ", "\t"))):
            end += 1
        if end == start or (end < len(lines) and lines[end - 1].strip()):
            continue
        while not lines[end - 1].strip():
            end -= 1
        literal = "\n".join(lines[start:end])
        parts.extend(lines[copied:i if directive else start])
        parts.append(wrap(literal, directive[1] if directive else language(literal)))
        copied = end
    return "\n".join(parts + lines[copied:]) if parts else None


def local(text):
    """Wrap only a self-contained run with strong evidence and no following prose."""
    lines = text.split("\n")
    if any(FENCE.match(line) for line in lines):
        return text
    if literals := wrap_literals(lines):
        return literals
    # A standalone type expression such as ReadonlyArray<T> otherwise loses <T>
    # in the HTML sanitizer. Only quote complete, unambiguous generic type names.
    generic = re.compile(
        r"((?:答[：:]\s*|Answer:\s*)?)((?:ReadonlyArray|Array|Promise|Record|Map|Set|Partial|List|Optional|std::vector|std::shared_ptr)<[A-Za-z_]\w*(?:, *[A-Za-z_]\w*)*>)(.*)",
        re.I,
    )
    match = generic.fullmatch(text)
    if match and not re.search(r"[<>`\\$()]|://", match[3]):
        return match[1] + "`" + match[2] + "`" + match[3]
    start = next((i for i, line in enumerate(lines) if CODE.match(line)), None)
    if start is None:
        return text
    code = "\n".join(lines[start:])
    lang = language(code)
    if lang == "text" or len(lines) - start < 2:
        return text
    if any(
        line.strip()
        and not (
            CODE.match(line)
            or re.match(r"^\s*(?:[{}]|//|#|return\b|\w+(?:\[.*?\])?\s*=|\w+\(.*\)\s*;?$)", line)
        )
        for line in lines[start:]
    ):
        return text
    before = "\n".join(lines[:start])
    return (before + "\n\n" if before else "") + wrap(code, lang)


def inspect(text):
    errors = []
    if any(
        marker in text
        for marker in (
            "[内嵌图片，见原始 DOCX]",
            "[复杂表格，见原始 DOCX]",
            "[表格原图或行不完整，请核对原页]",
            "[原文代码段不完整]",
        )
    ):
        errors.append(("unsupported_layout", 1))
    opened = None
    math = None
    text_lines = text.split("\n")
    for n, line in enumerate(text_lines, 1):
        match = FENCE.match(line)
        if opened:
            if (
                match
                and match[1][0] == opened[0][0]
                and len(match[1]) >= len(opened[0])
                and not match[2].strip()
            ):
                if opened[2] in ("py", "python", "") and re.search(
                    r"(?m)^\s*(?:async )?def\s+\w+\(.*\):\s*\n[^\s#]", "\n".join(opened[3])
                ):
                    errors.append(("indent_evidence", opened[1]))
                opened = None
            else:
                opened[3].append(line)
        elif match:
            opened = (match[1], n, match[2].strip().lower(), [])
        elif CODE.match(line):
            errors.append(("unfenced_code", n))
        elif line.strip().startswith("|") and line.count("|") > 1:
            if n == 1 or not text_lines[n - 2].lstrip().startswith("|"):
                if n >= len(text_lines) or not re.fullmatch(r"\s*\|(?:\s*:?-+:?\s*\|)+\s*", text_lines[n]):
                    errors.append(("table_header", n))
        else:
            clean = re.sub(r"`[^`]*`|\\\$", "", line)
            if clean.count("$$") % 2:
                math = None if math else n
            if clean.replace("$$", "").count("$") % 2 and not re.search(r"\$\d", clean):
                errors.append(("math_boundary", n))
    if opened:
        errors.append(("open_fence", opened[1]))
    if math:
        errors.append(("math_boundary", math))
    return errors[:100]


def render(texts):
    if not texts:
        return []
    node = shutil.which("node")
    try:
        if not node:
            raise OSError
        proc = subprocess.run(
            [node, "--max-old-space-size=192", str(ROOT / "frontend/check-markdown.mjs")],
            input=json.dumps(texts, ensure_ascii=False),
            text=True,
            capture_output=True,
            timeout=12,
            check=True,
            env={"PATH": os.environ.get("PATH", ""), "NODE_ENV": "production"},
        )
        result = json.loads(proc.stdout)
        if len(result) != len(texts):
            raise ValueError
        return result
    except (OSError, ValueError, subprocess.SubprocessError):
        return [dict(value=t["value"], issues=[("render_unavailable", 1)]) for t in texts]


class RenderPending(Exception):
    def __init__(self, key):
        super().__init__("local render required")
        self.key = key


# Scoped to applying one saved response. Never share private text across jobs.
render_cache: ContextVar[dict | None] = ContextVar("render_cache", default=None)


def render_groups(key):
    targets, allowed = key
    results = []
    for start in range(0, len(targets), 32):
        results.extend(
            render(
                [
                    dict(value=text, allowed=allowed, normalize=normalize)
                    for text, normalize in targets[start : start + 32]
                ]
            )
        )
    return results


def check_many(drafts, allowed=()):
    return _check_many(drafts, allowed, normalize=False)[1]


def normalize_and_check(drafts, allowed=()):
    return _check_many([d.copy() for d in drafts], allowed, normalize=True)


def _check_many(drafts, allowed, *, normalize):
    issues = [[] for _ in drafts]
    targets = []
    for i, draft in enumerate(drafts):
        for field in ("stem", "answer"):
            text = draft[field]
            if len(text) > 500000:
                issues[i].append(dict(field=field, code="too_large", line=1))
                continue
            local_issues = inspect(text)
            issues[i].extend(dict(field=field, code=c, line=n) for c, n in local_issues)
            if COMPLEX.search(text):
                targets.append((i, field, text, normalize and not local_issues))
    if targets:
        key = (tuple((text, fix) for _, _, text, fix in targets), tuple(sorted(allowed)))
        cache = render_cache.get()
        if cache is not None and key not in cache:
            # A join can publish several groups of source questions from the same saved response.
            raise RenderPending(key)
        results = render_groups(key) if cache is None else cache[key]
        for (i, field, _, fix), result in zip(targets, results, strict=True):
            if fix:
                drafts[i][field] = result["value"]
            issues[i].extend(dict(field=field, code=c, line=n) for c, n in result["issues"])
    return drafts, issues
