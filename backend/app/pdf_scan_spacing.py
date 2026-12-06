"""Recover printed spaces from the scan while retaining the original transcription."""

import re
from difflib import SequenceMatcher
from itertools import groupby
from statistics import median

from PIL import ImageOps

from .markdown_checks import CODE
from .pdf_examples import bounds
from .pdf_scan_layout import rect, same_line

PROSE = re.compile(r"""[A-Za-z0-9 .,!?:;'"‘’“”–—-]+""")
QUOTES = str.maketrans("‘’“”", "''\"\"")


def printable_prose(block):
    text = block.get("pdf_text", block["text"])
    if (
        22 <= len(text) <= 360
        and not text.startswith("    ")
        and PROSE.fullmatch(text)
        and len(re.findall(r"[A-Za-z]{4,}", text)) >= 2
        and not CODE.search(text)
        and not any(block.get(k) for k in ("scan_layout", "note_label", "note_refs", "table_start"))
    ):
        return text
    return ""


def signature(text):
    positions = [i for i, ch in enumerate(text) if ch != " "]
    return "".join(text[i] for i in positions).translate(QUOTES), positions


def ink_gap(ink, previous, following):
    left, right = bounds(previous), bounds(following)
    x0, x1 = (round((b[0] + b[2]) / 2) for b in (left, right))
    y0, y1 = round(max(left[1], right[1])), round(min(left[3], right[3]))
    if x1 <= x0 or y1 <= y0:
        return 0
    dark = ink[y0:y1, x0:x1 + 1].any(axis=0)
    if not len(dark) or not (dark[0] and dark[-1]):
        return 0
    return max((sum(1 for _ in run) for filled, run in groupby(dark) if not filled), default=0)


def printed_spaces(block, ink):
    boxes, characters, scores = block["_glyphs"]
    text = block["text"]
    if not (len(text) == len(boxes) == len(characters) == len(scores)) or "".join(characters) != text:
        return []
    within_word = [
        ink_gap(ink, boxes[i - 1], boxes[i])
        for i in range(1, len(text))
        if text[i - 1].isalpha() and text[i].isalpha()
    ]
    if len(within_word) < 6:
        return []
    height = rect(block)[3] - rect(block)[1]
    minimum = max(4, height * 0.14, median(within_word) * 2.5)
    return [
        i for i in range(1, len(text) - 1)
        if text[i] == " " and (text[i - 1].isalpha() or text[i - 1] == ",") and text[i + 1].isalpha()
        and scores[i - 1] >= 0.96 and scores[i] >= 0.80 and scores[i + 1] >= 0.96
        and ink_gap(ink, boxes[i - 1], boxes[i + 1]) >= minimum
    ]


def verify_scan_spaces(native, recognized, image):
    sources = []
    for block in native:
        if (text := printable_prose(block)) and (box := rect(block)):
            key, positions = signature(text)
            sources.append((block, box, key, positions, set(block.get("scan_spaces", ()))))
    if not sources or not any(b.get("_glyphs") for b in recognized):
        return

    import numpy as np

    ink = np.asarray(ImageOps.autocontrast(image.convert("L"), cutoff=0.2)) < 160
    for row in recognized:
        text = row["text"]
        box = rect(row)
        if not (box and row.get("_glyphs") and row["confidence"] >= 0.92 and 22 <= len(text) <= 360):
            continue
        spaces = printed_spaces(row, ink)
        if not spaces:
            continue
        key, positions = signature(text)
        offsets = {position: i for i, position in enumerate(positions)}
        owners = []
        for _, source_box, source_key, source_positions, insertions in sources:
            if not same_line(box, source_box):
                continue
            start, at, size = SequenceMatcher(None, source_key, key, autojunk=False).find_longest_match()
            if size < max(18, len(key) * 0.7):
                continue
            literal = key[at:at + size]
            if source_key.find(literal) != source_key.rfind(literal) or key.find(literal) != key.rfind(literal):
                continue
            owners.append((start, at, size, source_positions, insertions))
        if len(owners) != 1:
            continue
        start, at, size, source_positions, insertions = owners[0]
        for space in spaces:
            index = offsets[space + 1] - at
            if 0 < index < size:
                before, after = source_positions[start + index - 1:start + index + 1]
                if after == before + 1:
                    insertions.add(after)
    for block, _, _, _, insertions in sources:
        if insertions:
            block["scan_spaces"] = sorted(insertions)
