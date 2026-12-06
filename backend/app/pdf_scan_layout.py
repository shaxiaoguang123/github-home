"""Keep corroborated scanning artifacts in the source without assigning them to questions."""

import re
from ctypes import c_uint
from itertools import groupby, islice

import pypdfium2.raw as pdfium
from PIL import ImageOps
from pypdfium2 import PdfiumError

from .pdf_examples import bounds


def has_scan_overlay(page, raster, size):
    width, height = size
    if not any(right - left >= 0.9 * width and bottom - top >= 0.9 * height
               for left, top, right, bottom in raster):
        return False
    seen = False
    objects = page.get_objects(filter=(pdfium.FPDF_PAGEOBJ_TEXT, pdfium.FPDF_PAGEOBJ_FORM), max_depth=8)
    try:
        for i, obj in enumerate(islice(objects, 4097)):
            if i == 4096 or (obj.type == pdfium.FPDF_PAGEOBJ_FORM and obj.level == 7):
                return False
            if obj.type != pdfium.FPDF_PAGEOBJ_TEXT:
                continue
            seen = True
            mode = pdfium.FPDFTextObj_GetTextRenderMode(obj.raw)
            if mode == pdfium.FPDF_TEXTRENDERMODE_INVISIBLE:
                continue
            rgba = [c_uint() for _ in range(4)]
            if (
                mode != pdfium.FPDF_TEXTRENDERMODE_FILL
                or not pdfium.FPDFPageObj_GetFillColor(obj.raw, *rgba)
                or rgba[-1].value
            ):
                return False
    except PdfiumError:
        return False
    return seen


def rect(block):
    if not block.get("box"):
        return None
    left, top, right, bottom = bounds(block["box"])
    return (left, top, right, bottom) if left < right and top < bottom else None


def compact(text):
    return re.sub(r"[\s\x00-\x1f]+", "", text).casefold()


def same_line(a, b):
    left, top, right, bottom = a
    return (
        min(right, b[2]) - max(left, b[0]) >= 0.7 * min(right - left, b[2] - b[0])
        and min(bottom, b[3]) - max(top, b[1]) >= 0.5 * min(bottom - top, b[3] - b[1])
    )


NUMBERED_LINE = re.compile(r"(\d[\d%]{0,3})[.)]\s*((?!\d)\S.*)")


def mark_duplicate_transcriptions(native, recognized, line, anchors):
    text = recognized["text"].strip()
    value = compact(text)
    if recognized["confidence"] < 0.90 or len(value) <= 1:
        return
    matching = [(i, box) for i, box in anchors if same_line(line, box)]
    for i, _ in matching:
        if compact(native[i]["text"]) == value:
            native[i].setdefault("scan_layout", "duplicate_transcription")
    target = NUMBERED_LINE.fullmatch(text)
    if not target or not target[1].isdigit() or len(compact(target[2])) < 12:
        return
    for (i, first), (j, second) in zip(matching, matching[1:]):
        if j != i + 1 or not line[0] <= first[0] < first[2] <= second[0] or second[2] > line[2] + 4:
            continue
        left, right = native[i], native[j]
        original = NUMBERED_LINE.fullmatch(left["text"].strip())
        if (
            original
            and len(original[1]) == len(target[1])
            and all(a == b or a == "%" for a, b in zip(original[1], target[1]))
            and compact(original[2] + right["text"]) == compact(target[2])
        ):
            # The two invisible fragments repeat one independently read, co-located line.
            left.setdefault("scan_layout", "duplicate_transcription")
            right.setdefault("scan_layout", "duplicate_transcription")


def mark_hidden_fragments(native, recognized):
    visible = [
        (compact(b["text"]), box)
        for b in recognized
        if b["confidence"] >= 0.85 and (box := rect(b))
    ]

    def fragment(item):
        return re.fullmatch(r"[.·A-Za-z]", item["text"].strip()) is not None

    for is_fragment, group in groupby(enumerate(native), key=lambda p: fragment(p[1])):
        if not is_fragment:
            continue
        run = list(group)
        start, end = run[0][0], run[-1][0]
        items = [b for _, b in run]
        if (
            not 0 < start < end < len(native) - 1
            or len(items) < 4
            or sum(b["text"].strip() not in (".", "·") for b in items) > 1
            or any(b.get("note_label") or b.get("note_refs") for b in items)
        ):
            continue
        located = [box for b in items if (box := rect(b))]
        if len(located) > len(items) - 2:
            continue
        previous, following = native[start - 1], native[end + 1]
        above, below = rect(previous), rect(following)
        if not above or not below or above[3] > below[1]:
            continue
        previous_text = compact(previous["text"])
        if not any(
            len(text) >= 12 and previous_text.endswith(text) and same_line(above, box)
            for text, box in visible
        ):
            continue
        following_text = compact(following["text"])
        line = next(
            (box for text, box in visible if len(text) >= 20 and text == following_text and same_line(below, box)),
            None,
        )
        if not line:
            continue
        left, top, right, bottom = line
        tolerance = (bottom - top) / 3
        # Small leftovers at the start of a corroborated line carry no independent reading.
        if all(
            left <= x0 < x1 <= right and y1 - y0 <= tolerance
            and top - tolerance <= (y0 + y1) / 2 <= bottom
            for x0, y0, x1, y1 in located
        ):
            for item in items:
                item["scan_layout"] = "transcription_noise"


def mark_overlaid_words(native, recognized, image):
    suspects = []
    previous = None
    for block in native:
        box = rect(block)
        if not box:
            continue
        if (
            previous and box[3] < previous[1]
            and not (block.get("note_refs") or block.get("note_label") or block.get("scan_layout"))
            and re.fullmatch(r"[A-Za-z]{2,4}", block["text"].strip())
        ):
            suspects.append((block, box))
        previous = box
    if not suspects:
        return

    source_lines = []
    for block in native:
        if block.get("scan_layout") or not (box := rect(block)):
            continue
        text = block["text"].strip()
        numbered = NUMBERED_LINE.fullmatch(text)
        number, body = numbered.groups() if numbered else ("", text.removeprefix("."))
        source_lines.append((number, compact(body), box))

    rows = []
    for block in recognized:
        if (
            block["confidence"] >= 0.9
            and (box := rect(block))
            and (numbered := NUMBERED_LINE.fullmatch(block["text"].strip()))
            and numbered[1].isdigit()
            and len(body := compact(numbered[2])) >= 12
            and any(
                n in ("", numbered[1]) and text == body and same_line(box, source_box)
                for n, text, source_box in source_lines
            )
        ):
            rows.append((int(numbered[1]), box))

    import numpy as np

    gray = np.asarray(ImageOps.autocontrast(image.convert("L"), cutoff=0.2))
    height, width = gray.shape
    for block, (left, top, right, bottom) in suspects:
        matches = sorted(
            ((n, b) for n, b in rows if b[0] <= left < right <= b[2]
             and min(bottom, b[3]) - max(top, b[1]) >= (b[3] - b[1]) / 2),
            key=lambda item: item[1][1],
        )
        if not 2 <= len(matches) <= 4 or any(
            n + 1 != m or b[3] > c[1] for (n, b), (m, c) in zip(matches, matches[1:])
        ):
            continue
        x0, y0 = max(0, round(left)), max(0, round(top))
        x1, y1 = min(width, round(right) + 1), min(height, round(bottom) + 1)
        ink = gray[y0:y1, x0:x1] < 160
        if not ink.any():
            continue
        for _, (_, first, _, last) in matches:
            ink[max(0, round(first) - y0 - 3):max(0, round(last) - y0 + 4)] = False
        if not ink.any():
            # The raster supports the independently read rows throughout this hidden glyph's box.
            block["scan_layout"] = "transcription_noise"


def wrap_gap_marks(rows, blocks, scan_pages, pending):
    def located(b):
        return b["page"] in scan_pages and b["kind"] == "paragraph" and len(b["regions"]) == 1

    wraps = []
    for draft in rows:
        ids = draft["question_block_ids"]
        if len(ids) != 2 or draft.get("certainty") != "high":
            continue
        # Two adjacent printed lines bound the mark to this stem without assigning its text.
        first, last = (blocks[bid] for bid in ids)
        head = NUMBERED_LINE.fullmatch(first["raw_text"].strip())
        if (
            first["page"] != last["page"]
            or first["order"] + 1 != last["order"]
            or not located(first)
            or not located(last)
            or not head
            or not head[1].isdigit()
            or head[2].endswith(("?", "？"))
            or not last["raw_text"].rstrip().endswith(("?", "？"))
        ):
            continue
        a, b = (bounds(line["regions"][0]["polygon"]) for line in (first, last))
        font_height = min(a[3] - a[1], b[3] - b[1])
        if b[0] < a[0] and 0 <= b[1] - a[3] <= font_height / 2:
            wraps.append((draft["id"], first["page"], max(a[0], b[2]), a[3], a[2], b[1], font_height))
    scoped = {}
    for block_id in pending:
        block = blocks[block_id]
        if not located(block) or block["raw_text"].strip() not in (".", ":", "·"):
            continue
        x0, y0, x1, y1 = bounds(block["regions"][0]["polygon"])
        owners = [
            draft for draft, page, left, top, right, bottom, height in wraps
            if block["page"] == page and left < x0 < x1 < right and top <= (y0 + y1) / 2 <= bottom
            and x1 - x0 <= height / 4 and y1 - y0 <= height / 3
        ]
        if len(owners) == 1:
            scoped.setdefault(owners[0], []).append(block_id)
    return scoped


FOLIO = re.compile(
    r"(?P<leading>\d{1,4})\s+(?:[A-Z][A-Z.'’\-]*\s+){2,}[A-Z][A-Z.'’\-]*"
    r"|(?:[A-Z][A-Z.'’\-]*\s+){3,}(?P<trailing>\d{1,4})"
)


def mark_scan_folios(pages, blocks):
    scans = {p["page"] for p in pages if p.get("scan_overlay")}
    evidence = {}
    for page, group in groupby(blocks, key=lambda b: b["page"]):
        if page not in scans:
            continue
        boxes = [
            (b, bounds(r["polygon"]))
            for b in group if not b.get("scan_layout") and b["kind"] == "paragraph" and len(b["regions"]) == 1
            for r in b["regions"]
        ]
        candidates = []
        for block, (left, top, right, bottom) in boxes:
            raw = " ".join(block["raw_text"].split())
            bare = re.fullmatch(r"\d{1,4}", raw)
            header = FOLIO.fullmatch(raw)
            if not (bare or header) or not (bottom <= 0.09 or top >= 0.92):
                continue
            number = int(raw if bare else header["leading"] or header["trailing"])
            if not number:
                continue
            if bare and (not 0.33 <= (left + right) / 2 <= 0.67 or right - left > 0.085):
                continue
            others = [box for other, box in boxes if other is not block]
            if bottom <= 0.09:
                if not others or min(other[1] for other in others) < bottom + 0.006:
                    continue
            elif not others or max(other[3] for other in others) > top - 0.006:
                continue
            candidates.append((block, number, bool(header), (top + bottom) / 2))
        if len(candidates) == 1:
            evidence[page] = candidates[0]
    for page, (block, number, header, y) in evidence.items():
        adjacent = evidence.get(page + 1)
        if adjacent and adjacent[1] == number + 1 and (header or adjacent[2] or abs(y - adjacent[3]) <= 0.025):
            block["scan_layout"] = adjacent[0]["scan_layout"] = "printed_folio"
