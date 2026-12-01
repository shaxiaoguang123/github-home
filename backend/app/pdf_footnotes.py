"""Read raised numeric PDF glyphs and link unique references within one immutable page."""

import re
from collections import defaultdict
from ctypes import byref, c_double

import pypdfium2.raw as pdfium


def raised_markers(textpage, raw, indices):
    def raised(digits, neighbour):
        ref = indices[neighbour]
        base_size = pdfium.FPDFText_GetFontSize(textpage, ref)

        def origin(index):
            x, y = c_double(), c_double()
            return y.value if pdfium.FPDFText_GetCharOrigin(textpage, index, byref(x), byref(y)) else None

        base_y = origin(ref)
        if base_y is None or base_size <= 0:
            return False
        for pos in range(*digits.span(1)):
            idx = indices[pos]
            y = origin(idx)
            if (
                y is None
                or not 0.45 <= pdfium.FPDFText_GetFontSize(textpage, idx) / base_size <= 0.85
                or not 0.18 <= (y - base_y) / base_size <= 0.85
            ):
                return False
        return True

    found = {}
    refs = [
        m[1] for m in re.finditer(r"(?<=[.!?。！？])([0-9]{1,3})(?=\s|$)", raw) if raised(m, m.start(1) - 1)
    ]
    if refs:
        found["note_refs"] = refs
    mark = re.match(r"^\s*([0-9]{1,3})\s*([^\W\d_])", raw)
    if mark and raised(mark, mark.start(2)):
        found["note_label"] = mark[1]
    return found


def page_footnotes(blocks):
    refs, labels = defaultdict(list), defaultdict(list)
    for index, b in enumerate(blocks):
        for m in b.get("note_refs", []):
            refs[b["page"], m].append(index)
        if "note_label" in b:
            labels[b["page"], b["note_label"]].append(index)

    def bounds(b):
        points = [p for region in b.get("regions", []) for p in region["polygon"]]
        return (min(p[1] for p in points), max(p[1] for p in points)) if points else None

    links = []
    for (page, marker), src in refs.items():
        target = labels.get((page, marker), [])
        if len(src) != 1 or len(target) != 1 or src[0] >= target[0]:
            continue
        ref, label = blocks[src[0]], blocks[target[0]]
        rb, lb = bounds(ref), bounds(label)
        if not rb or not lb or lb[0] < 0.65 or lb[0] <= rb[1]:
            continue
        ids = [label["id"]]
        previous = lb
        for b in blocks[target[0] + 1 : target[0] + 17]:
            bb = bounds(b)
            if (
                b["page"] != page
                or b.get("note_label")
                or b.get("kind") == "heading"
                or not bb
                or bb[0] < lb[0] - 0.012
                or not -0.025 <= bb[0] - previous[1] <= 0.018
                or bb[0] > 0.965
            ):
                break
            ids.append(b["id"])
            previous = bb
        links.append(
            {"marker": marker, "reference": ref["id"], "label": label["id"], "nearby_note_blocks": ids}
        )
    return links
