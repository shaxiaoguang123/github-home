"""Conservative source reconstruction. Never run source code or infer missing program text."""

import json
import os
import re
import shutil
import subprocess
from contextvars import ContextVar

from .config import ROOT

FENCE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
CODE = re.compile(
    r"^\s*(?:#include\s*[<\"]|(?:int|void|double|float|char|bool|auto|const)\s*\*?\s+\w+\s*[(=;]|(?:std::)?(?:cout|cin)\s*[<>]{2}|delete\s+\w+;|(?:async )?def\s+\w+\(|(?:from\s+[\w.]+\s+)?import\s+[\w.]+\s*$|print\(|(?:public |private )?(?:static )?class\s+\w+\s*[:{]|(?:let|const|var)\s+\w+\s*=|function\s+\w+\(|(?:SELECT|INSERT INTO|CREATE TABLE)\s+\w+\s+)",
    re.I,
)
COMPLEX = re.compile(r"[`~$|<>\\*\[\]]|^\s*(?:#|[-+] |\d+\. |    |\t)", re.M)
LITERAL_INTRO = re.compile(r"^(?![#>]|\.\.|[-*+]\s|\d+[.)]\s)(?!\s).*?(?<!:)::[ \t]*$")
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


def join_blocks(ids, blocks, display=False):
    parts = []
    prev = None
    skip = 0
    for offset, bid in enumerate(ids):
        if offset < skip:
            continue
        b = blocks[bid]
        if prev:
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
        if display and (listing := b.get("adoc_listing")):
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
    return block.get("adoc_title") or display_text(block).strip()


def source_of(row, blocks, display=False):
    ids = row["question_block_ids"]
    title_ids = row.get("source_title_ids") or (
        [ids[0]] if source_title(blocks[ids[0]]) == row["title"].strip() else []
    )
    full = " ".join(source_title(blocks[i]) for i in title_ids)
    if (
        full != row["title"]
        or len(full) >= 500
        or CODE.search(full)
        or any(blocks[i].get("table_start") for i in title_ids)
    ):
        title_ids = []
    stem = ids[len(title_ids) :] if ids[: len(title_ids)] == title_ids else ids
    answer = row["answer_block_ids"]
    scan_spaces = sum(len(blocks[i].get("scan_spaces", ())) for i in ids + answer)
    return dict(
        title=row["title"],
        stem=join_blocks(stem, blocks, display),
        answer=join_blocks(answer, blocks, display),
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
        asciidoc=bool(blocks[ids[0]].get("adoc_title") and not blocks[ids[0]].get("adoc_unverified")),
        declared_answer_boundary=bool(row.get("declared_answer_boundary")),
        answer_follows_stem=not answer
        or max(blocks[i]["order"] for i in ids) < min(blocks[i]["order"] for i in answer),
        pages=sorted({blocks[i]["page"] for i in ids + answer}),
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
        if i < copied or not LITERAL_INTRO.fullmatch(line) or lines[i + 1].strip():
            continue
        start = i + 2
        while start < len(lines) and not lines[start].strip():
            start += 1
        end = start
        while end < len(lines) and (not lines[end].strip() or lines[end].startswith(("  ", "\t"))):
            end += 1
        if end == start or (end < len(lines) and lines[end - 1].strip()):
            continue
        while not lines[end - 1].strip():
            end -= 1
        literal = "\n".join(lines[start:end])
        parts.extend(lines[copied:start])
        parts.append(wrap(literal, language(literal)))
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
            if len(cache) >= 4:
                raise RuntimeError("render inputs repeatedly changed")
            raise RenderPending(key)
        results = render_groups(key) if cache is None else cache[key]
        for (i, field, _, fix), result in zip(targets, results, strict=True):
            if fix:
                drafts[i][field] = result["value"]
            issues[i].extend(dict(field=field, code=c, line=n) for c, n in result["issues"])
    return drafts, issues
