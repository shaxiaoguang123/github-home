"""Find bounded worked examples in native PDF artwork."""

from ctypes import byref, c_float
from itertools import islice

import pypdfium2.raw as pdfium

from .question_extraction import NUMBERED_EXAMPLE


def bounds(points):
    x, y = zip(*points, strict=True)
    return min(x), min(y), max(x), max(y)


def contains(outer, inner):
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def overlaps(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def shape(obj):
    count = pdfium.FPDFPath_CountSegments(obj.raw)
    if count == 2:
        line = pdfium.FPDFPath_GetPathSegment(obj.raw, 1)
        return "line" if pdfium.FPDFPathSegment_GetType(line) == pdfium.FPDF_SEGMENT_LINETO else None
    if count != 5:
        return None

    points = []
    for index in range(count):
        seg = pdfium.FPDFPath_GetPathSegment(obj.raw, index)
        x, y = c_float(), c_float()
        if pdfium.FPDFPathSegment_GetType(seg) != (
            pdfium.FPDF_SEGMENT_MOVETO if index == 0 else pdfium.FPDF_SEGMENT_LINETO
        ) or not pdfium.FPDFPathSegment_GetPoint(seg, byref(x), byref(y)):
            return None
        points.append((x.value, y.value))
    if (
        points[0] == points[-1]
        and len(set(points)) == 4
        and len({x for x, _ in points}) == len({y for _, y in points}) == 2
        and pdfium.FPDFPathSegment_GetClose(seg)
    ):
        return "rectangle"
    return None


def worked_examples(page, size, lines, to_device):
    candidates = [i for i, line in enumerate(lines) if NUMBERED_EXAMPLE.fullmatch(line["text"].strip())]
    if not candidates:
        return
    width, height = size
    epsilon = max(width, height) * 0.004
    rectangles, rules, images = [], [], []
    objects = page.get_objects(
        filter=(pdfium.FPDF_PAGEOBJ_PATH, pdfium.FPDF_PAGEOBJ_IMAGE, pdfium.FPDF_PAGEOBJ_FORM),
        max_depth=1,
    )
    for index, obj in enumerate(islice(objects, 1001)):
        if index == 1000:
            return
        left, bottom, right, top = obj.get_pos()
        box = bounds([to_device(page, width, height, x, y) for x in (left, right) for y in (top, bottom)])
        if obj.type != pdfium.FPDF_PAGEOBJ_PATH:
            images.append(box)
        else:
            kind = shape(obj)
            matrix = obj.get_matrix()
            if (matrix.b or matrix.c) and (matrix.a or matrix.d):
                continue
            if kind == "rectangle":
                rectangles.append(box)
            if kind and box[3] - box[1] <= epsilon and box[2] - box[0] >= 0.04 * width:
                rules.append(box)

    boxes = [bounds(line["box"]) if line.get("box") else None for line in lines]
    # shortcut: only a closed panel with its aligned side strip and an unambiguous divider is supported.
    # Other layouts continue through the ordinary extraction and review flow.
    for start in candidates:
        title = boxes[start]
        if title is None:
            continue
        panels = [
            box
            for box in rectangles
            if 0 < box[0] < box[2] < width
            and 0 < box[1] < box[3] < height
            and box[2] - box[0] >= 0.25 * width
            and contains(box, title)
            and title[0] - box[0] <= 0.05 * width
            and title[1] - box[1] <= 0.025 * height
            and any(
                strip != box
                and 0 < strip[2] - strip[0] <= 0.01 * width
                and abs(box[0] - strip[2]) <= epsilon
                and abs(box[1] - strip[1]) <= epsilon
                and abs(box[3] - strip[3]) <= epsilon
                for strip in rectangles
            )
        ]
        if len(panels) != 1:
            continue
        panel = panels[0]
        if any(overlaps(panel, image) for image in images):
            continue
        hits = [i for i, box in enumerate(boxes) if box and overlaps(panel, box)]
        if (
            not hits
            or hits[0] != start
            or not 4 <= len(hits) <= 100
            or hits != list(range(start, hits[-1] + 1))
            or any(not contains(panel, boxes[i]) for i in hits)
            or any(i in candidates or lines[i].get("note_refs") for i in hits if i != start)
        ):
            continue
        dividers = [
            i
            for i in hits[2:]
            if lines[i - 1]["text"].rstrip().endswith(("?", "？"))
            and any(
                contains(panel, rule)
                and abs(rule[0] - title[0]) <= 0.025 * width
                and boxes[i - 1][3] < rule[1] <= rule[3] < boxes[i][1]
                for rule in rules
            )
        ]
        if len(dividers) == 1:
            lines[start]["worked_example"] = [dividers[0] + 1, hits[-1] + 1]
