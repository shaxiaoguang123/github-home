"""Versioned document source and coordinates in the displayed preview's space."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
import zipfile
from ctypes import byref, c_int
from importlib.metadata import version as package_version
from itertools import islice

import pypdfium2.raw as pdfium
from defusedxml.ElementTree import fromstring
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pypdfium2 import PdfiumError, PdfMatrix
from sqlalchemy.orm import Session

from .auth import require_admin
from .config import UPLOAD_DIR
from .db import get_db
from .markdown_checks import FENCE, annotate_references, language, wrap
from .models import ImportJob
from .pdf_examples import bounds, worked_examples
from .pdf_footnotes import page_footnotes, raised_markers
from .pdf_scan_layout import mark_scan_folios

router = APIRouter(prefix="/api/import", tags=["document"], dependencies=[Depends(require_admin)])
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SPACE = "preview_normalized_v1"


def read_docx(source, store_image=None):
    """Read only the main document part. External links, objects and macros never execute."""
    images = {}
    with zipfile.ZipFile(source) as archive:
        if len(archive.infolist()) > 5000 or archive.namelist().count("word/document.xml") != 1:
            raise ValueError("DOCX 目录无效")
        part = archive.getinfo("word/document.xml")
        if part.file_size > 8_000_000 or part.flag_bits & 1:
            raise ValueError("DOCX 正文过大或已加密")
        root = fromstring(archive.read(part), forbid_dtd=True)
        rels = "word/_rels/document.xml.rels"
        if store_image and rels in archive.namelist() and archive.getinfo(rels).file_size <= 1_000_000:
            total = 0
            for rel in fromstring(archive.read(rels), forbid_dtd=True):
                target = rel.get("Target", "")
                if rel.get("TargetMode") == "External" or not re.fullmatch(
                    r"media/[A-Za-z0-9_.-]+\.(?:png|jpe?g|webp)", target, re.I
                ):
                    continue
                path = "word/" + target
                if path not in archive.namelist():
                    continue
                total += archive.getinfo(path).file_size
                if total > 50 * 1024 * 1024 or len(images) >= 500:
                    break
                images[rel.get("Id")] = store_image(target.split("/")[-1], archive.read(path))
    if root.tag != W + "document":
        raise ValueError("DOCX 正文无效")

    def paragraph(node):
        parts = []
        for item in node.iter():
            if item.tag == W + "t":
                parts.append(item.text or "")
            elif item.tag in (W + "br", W + "cr"):
                parts.append("\n")
            elif item.tag == W + "tab":
                parts.append("\t")
            elif item.tag in (W + "drawing", W + "pict"):
                ids = [
                    images.get(
                        n.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
                    )
                    for n in item.iter()
                    if n.tag.endswith("}blip")
                ]
                for aid in ids or [None]:
                    parts.append(
                        f"![文档图片](/api/files/{aid}/download)" if aid else "[内嵌图片，见原始 DOCX]"
                    )
        return "".join(parts)

    blocks = []
    for index, node in enumerate(root.findall(f"{W}body/*"), 1):
        display = None
        heading_level = None
        if node.tag == W + "p":
            style = node.find(f"{W}pPr/{W}pStyle")
            style_id = style.get(W + "val", "") if style is not None else ""
            raw = paragraph(node)
            if match := re.fullmatch(r"Heading([1-9])", style_id):
                kind = "heading"
                heading_level = int(match[1])
            elif style_id in ("HTMLPreformatted", "SourceCode"):
                kind = "code"
                display = wrap(raw, language(raw))
            else:
                kind = "heading" if style_id.startswith("Heading") else "paragraph"
        elif node.tag == W + "tbl":
            kind = "table"
            cells = [[paragraph(cell) for cell in row.findall(W + "tc")] for row in node.findall(W + "tr")]
            raw = "\n".join("\t".join(row) for row in cells)
            if (
                store_image
                and cells
                and cells[0]
                and len({len(row) for row in cells}) == 1
                and node.find(".//" + W + "vMerge") is None
                and node.find(".//" + W + "gridSpan") is None
                and all("\n" not in cell for row in cells for cell in row)
            ):
                lines = ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in cells]
                lines.insert(1, "| " + " | ".join(["---"] * len(cells[0])) + " |")
                display = "\n".join(lines)
            elif store_image:
                display = "[复杂表格，见原始 DOCX]\n" + raw
        else:
            continue
        if raw:
            blocks.append(
                {
                    "text": raw,
                    "kind": kind,
                    "paragraph": index,
                    **({"heading_level": heading_level} if heading_level else {}),
                    **({"markdown": display} if display else {}),
                }
            )
    return blocks


def to_device(page, width, height, x, y):
    dx, dy = c_int(), c_int()
    # Same uncropped target bitmap and additional rotation=0 as PdfPage.render.
    if not pdfium.FPDF_PageToDevice(page, 0, 0, width, height, 0, x, y, byref(dx), byref(dy)):
        raise ValueError("PDF 坐标转换失败")
    return [dx.value, dy.value]


def pdf_raster_regions(page, image_size):
    width, height = image_size
    transforms = {0: PdfMatrix()}
    objects = page.get_objects(
        filter=(pdfium.FPDF_PAGEOBJ_IMAGE, pdfium.FPDF_PAGEOBJ_FORM), max_depth=8
    )
    for obj in islice(objects, 512):
        transform = transforms[obj.level]
        if obj.type == pdfium.FPDF_PAGEOBJ_FORM:
            transforms[obj.level + 1] = obj.get_matrix().multiply(transform)
            continue
        left, bottom, right, top = obj.get_pos()
        points = [transform.on_point(x, y) for x in (left, right) for y in (bottom, top)]
        if not all(math.isfinite(v) for point in points for v in point):
            continue
        x0, y0, x1, y1 = bounds([to_device(page, width, height, *point) for point in points])
        box = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
        # shortcut: small artwork uses the existing full-page OCR action if it contains text.
        if box[2] - box[0] >= 72 and box[3] - box[1] >= 32:
            yield box


def proof_end_square(page, image, textpage, previous, glyph):
    def location(index):
        x0, y0, x1, y1 = textpage.get_charbox(index)
        return bounds([to_device(page, *image.size, x, y) for x in (x0, x1) for y in (y0, y1)])

    left, top, right, bottom = location(glyph)
    width, height = right - left, bottom - top
    if not 0.8 * image.width <= left < right <= 0.96 * image.width or not 8 <= width <= 64:
        return None
    if not 0.8 * width <= height <= 1.25 * width:
        return None
    _, text_top, text_right, text_bottom = location(previous)
    if left - text_right < 2 * width or min(bottom, text_bottom) <= max(top, text_top):
        return None
    margin = max(2, width // 5)
    patch = image.crop((left - margin, top - margin, right + margin, bottom + margin)).convert("L")
    ink = patch.point(lambda value: 255 if value < 96 else 0)
    if not (box := ink.getbbox()):
        return None
    expected = (margin, margin, margin + width, margin + height)
    if any(abs(actual - target) > max(2, margin - 1) for actual, target in zip(box, expected, strict=True)):
        return None
    shape = ink.crop(box)
    if shape.histogram()[255] < 0.94 * shape.width * shape.height:
        return None
    return right, width, top


def pdf_lines(page, image_size, *, image=None):
    """Build each line and its ink bounds from the same PDFium character indices."""
    width, height = image_size
    lines = []
    textpage = page.get_textpage()
    chars, rects, indices = [], [], []
    hyphens = set()
    proof_marks = []

    def flush():
        raw = "".join(chars)
        if raw.strip():
            item = {"text": raw, "box": [], **raised_markers(textpage, raw, indices)}
            if hyphens:
                item["pdf_text"] = "".join("-" if i in hyphens else char for i, char in enumerate(chars))
            if rects:
                # Wide gaps between glyphs survive even when PDF text extraction collapses spaces.
                em = pdfium.FPDFText_GetFontSize(textpage, indices[len(raw) - len(raw.lstrip())])
                item["column_gaps"] = sum(b[0] - a[2] > max(5, 1.15 * em) for a, b in zip(rects, rects[1:]))
                left = min(r[0] for r in rects)
                bottom = min(r[1] for r in rects)
                right = max(r[2] for r in rects)
                top = max(r[3] for r in rects)
                item["box"] = [
                    to_device(page, width, height, x, y)
                    for x, y in ((left, top), (right, top), (right, bottom), (left, bottom))
                ]
                if numbered := re.match(r"^\s*\d{1,3}[ \t]+(\S)", raw):
                    x, _, _, y = textpage.get_charbox(indices[numbered.start(1)])
                    instruction_x = to_device(page, width, height, x, y)[0] / width
                    if math.isfinite(instruction_x) and 0 <= instruction_x <= 1:
                        item["pdf_instruction_x"] = round(instruction_x, 7)
                if image is not None and raw.rstrip().endswith("�"):
                    terminal = len(raw.rstrip()) - 1
                    prefix = raw[:terminal].rstrip()
                    if prefix.endswith((".", "?", "!", "。", "？", "！")) and (
                        square := proof_end_square(page, image, textpage, indices[len(prefix) - 1], indices[terminal])
                    ):
                        proof_marks.append((item, terminal, square))
            lines.append(item)
        chars.clear()
        rects.clear()
        indices.clear()
        hyphens.clear()

    try:
        count = textpage.count_chars()
        if count > 500_000:
            raise ValueError("单页文字过多")
        for i in range(count):
            code = pdfium.FPDFText_GetUnicode(textpage, i)
            if code in (10, 13):
                flush()
                continue
            if not code:
                continue
            char = chr(code) if code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF else "�"
            if code == 2 and pdfium.FPDFText_IsHyphen(textpage, i) == 1:
                hyphens.add(len(chars))
            chars.append(char)
            indices.append(i)
            if char.strip():
                rect = textpage.get_charbox(i)
                if all(math.isfinite(v) for v in rect) and rect[2] > rect[0] and rect[3] > rect[1]:
                    rects.append(rect)
        flush()
    finally:
        textpage.close()
    columns = {}
    for _, _, (right, width, top) in proof_marks:
        first, last = columns.get((right, width), (top, top))
        columns[right, width] = min(first, top), max(last, top)
    for item, offset, (right, width, top) in proof_marks:
        repeats = (
            columns[x, size]
            for x in range(right - 2, right + 3)
            for size in range(width - 2, width + 3)
            if (x, size) in columns
        )
        if any(first <= top - width or last >= top + width for first, last in repeats):
            visible = item.get("pdf_text", item["text"])
            item.update(pdf_text=visible[:offset] + "■" + visible[offset + 1:], pdf_proof_end=True)
    try:
        worked_examples(page, image_size, lines, to_device)
    except (PdfiumError, ValueError, OverflowError):
        # Layout hints are optional. Keep the page's original text even if its artwork is malformed.
        pass
    return lines


def normalized_polygon(box, width, height):
    if len(box) < 3 or not width or not height or not all(math.isfinite(v) for p in box for v in p):
        return []
    clipped = [[round(min(1, max(0, x / width)), 7), round(min(1, max(0, y / height)), 7)] for x, y in box]
    if abs(sum(x * clipped[i - 1][1] - y * clipped[i - 1][0] for i, (x, y) in enumerate(clipped))) < 1e-10:
        return []
    return clipped


def preview_path(job_id, page):
    digest = page.get("preview_sha256", "")
    directory = UPLOAD_DIR / f"import-{job_id}"
    if re.fullmatch("[0-9a-f]{64}", digest):
        return directory / f"{digest}.png"
    return directory / f"page-{int(page['number'])}.png"


def save_preview(directory, png):
    digest = hashlib.sha256(png).hexdigest()
    path = directory / f"{digest}.png"
    if not path.exists():
        temp = path.with_suffix(".part")
        temp.write_bytes(png)
        temp.replace(path)
    return digest


def build_ir(job_id, version, file_hash, pages, attachment_id):
    meta, blocks, chapter, examples = [], [], [], []
    code_fence = None
    for page in pages:
        n = page["number"]
        width, height = page.get("width"), page.get("height")
        digest = page.get("preview_sha256")
        preview_id = f"{version}-p{n:03}" if digest else None
        meta.append(
            {
                "page": n,
                "width_px": width,
                "height_px": height,
                "rotation_deg": (page.get("rotation", 0) + page.get("pdf_rotation_deg", 0)) % 360,
                "preview_id": preview_id,
                "preview_sha256": digest,
                "coordinate_space": SPACE,
                "preview_url": f"/api/import/{job_id}/ir/{version}/pages/{n}" if digest else None,
                **({"recognition_failed": True} if page["method"] == "failed" else {}),
                **{
                    k: page[k]
                    for k in ("media_box", "crop_box", "pdf_rotation_deg", "render_scale", "scan_overlay")
                    if k in page
                },
            }
        )
        entries = page.get("blocks") or [
            {"text": s, "line": i} for i, s in enumerate(page["text"].splitlines(), 1) if s.strip()
        ]
        for i, item in enumerate(entries, 1):
            method = item.get("method", page["method"])
            if method == "native-pdf" and item.get("worked_example"):
                start, end = item["worked_example"]
                examples.append(
                    {
                        "stem": [f"p{n:03}-b{j:03}" for j in range(i, start)],
                        "answer": [f"p{n:03}-b{j:03}" for j in range(start, end + 1)],
                    }
                )
            raw = item["text"]
            heading = re.match(r"^(#{1,6})\s+(.*)|^\d+(?:\.\d+){2,}[、.\s]+(.+)", raw)
            kind = item.get("kind", "paragraph")
            docx_code = page["method"] == "docx" and kind == "code"
            fence = FENCE.fullmatch(raw) if not docx_code else None
            if kind != "image" and (docx_code or fence or code_fence):
                kind = "code"
                if fence:
                    marker, suffix = fence.groups()
                    if code_fence is None:
                        code_fence = marker
                    elif marker[0] == code_fence[0] and len(marker) >= len(code_fence) and not suffix.strip():
                        code_fence = None
            elif heading or kind == "heading":
                kind = "heading"
                level = item.get("heading_level", len(heading[1]) if heading and heading[1] else 1)
                chapter = chapter[: level - 1] + [raw]
            elif raw.startswith(("#include", "#if", "#define", "std::", "struct ", "    ")):
                kind = "code"
            elif raw.lstrip().startswith("|") and raw.count("|") >= 2:
                kind = "table"
            poly = normalized_polygon(item.get("box", []), width, height) if digest else []
            blocks.append(
                {
                    "id": f"p{n:03}-b{i:03}",
                    "order": len(blocks) + 1,
                    "page": n,
                    "kind": kind,
                    **{
                        k: item[k]
                        for k in (
                            "note_refs",
                            "note_label",
                            "heading_level",
                            "markdown",
                            "table_image",
                            "table_start",
                            "table_end",
                            "scan_layout",
                            "pdf_instruction_x",
                            "pdf_proof_end",
                        )
                        if k in item
                    },
                    **(
                        {"scan_spaces": item["scan_spaces"]}
                        if page.get("scan_overlay") and kind == "paragraph" and not item.get("table_start")
                        and item.get("scan_spaces")
                        else {}
                    ),
                    **(
                        {"pdf_text": item["pdf_text"]}
                        if kind == "paragraph" and "pdf_text" in item
                        else {}
                    ),
                    **({"confidence": item["confidence"]} if "confidence" in item else {}),
                    "raw_text": raw,
                    "chapter_path": list(chapter),
                    "regions": [{"page": n, "preview_id": preview_id, "polygon": poly}] if poly else [],
                    "geometry_status": "located" if poly else "unavailable",
                    "line": item.get("line"),
                    "paragraph": item.get("paragraph"),
                    "attachment_ids": [attachment_id],
                    "extraction_method": method,
                }
            )
    from .asciidoc import annotate

    if any(p.get("scan_overlay") for p in meta):
        mark_scan_folios(meta, blocks)
    annotate(blocks)
    if len(pages) == 1 and pages[0]["method"] == "text":
        from .markdown_wrappers import annotate_details, annotate_tabs
        from .question_extraction import annotate_faq_headings

        faq_frames = annotate_faq_headings(blocks)
        annotate_tabs(blocks)
        annotate_details(blocks, faq_frames)
        annotate_references(pages[0].get("text", ""), blocks)
    return {
        "schema_version": 1,
        "document_id": job_id,
        "document_version": version,
        "file_sha256": file_hash,
        "attachment_id": attachment_id,
        "parser": {
            "name": "margin_document_ir",
            "version": "2",
            "pdfium": package_version("pypdfium2"),
            "ocr": package_version("rapidocr-onnxruntime"),
        },
        "footnotes": page_footnotes(blocks),
        "worked_examples": examples,
        "pages": meta,
        "blocks": blocks,
    }


def save_ir(job_id, file_hash, pages, attachment_id):
    version = uuid.uuid4().hex
    document = build_ir(job_id, version, file_hash, pages, attachment_id)
    folder = UPLOAD_DIR / f"import-{job_id}"
    temp = folder / f"{version}.part"
    temp.write_text(json.dumps(document, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(folder / f"{version}.json")
    return version


def read_ir(db: Session, job_id: int, version: str | None = None) -> dict:
    job = db.get(ImportJob, job_id)
    if not job:
        raise HTTPException(404, "文档不存在")
    version = version or job.options.get("document_version")
    if not version:
        raise HTTPException(409, "此文档还没有定位版本，请先重新解析")
    if not re.fullmatch("[a-f0-9]{32}", version):
        raise HTTPException(404, "文档版本不存在")
    path = UPLOAD_DIR / f"import-{job_id}" / f"{version}.json"
    if not path.is_file():
        raise HTTPException(404, "文档版本不存在")
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/{job_id}/ir")
def document(job_id: int, version: str | None = None, db: Session = Depends(get_db)):
    return read_ir(db, job_id, version)


@router.get("/{job_id}/ir/{version}/pages/{number}")
def version_page(job_id: int, version: str, number: int, db: Session = Depends(get_db)):
    snapshot = read_ir(db, job_id, version)
    page = next((p for p in snapshot["pages"] if p["page"] == number), None)
    if not page or not page["preview_sha256"]:
        raise HTTPException(404, "页面预览不存在")
    path = preview_path(job_id, {"number": number, **page})
    if not path.is_file():
        raise HTTPException(404, "页面预览不存在")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, no-store"})


def fork_source(db, original, *, key):
    """Reuse verified immutable OCR evidence. Never inherit auto-write permission."""
    from .imports import _new_import

    ir = read_ir(db, original.id)
    child = _new_import(
        db,
        original.attachment_id,
        retry_source_id=original.id,
        analysis_copy=key,
        embedded_images=original.options.get("embedded_images", []),
    )
    folder = UPLOAD_DIR / f"import-{child.id}"
    folder.mkdir(exist_ok=True)
    version = uuid.uuid4().hex
    pages = {p["number"]: dict(p) for p in original.pages}
    for p in ir["pages"]:
        number = p["page"]
        page = pages[number]
        digest = p.get("preview_sha256")
        if not digest:
            continue
        path = preview_path(original.id, page)
        if not path.is_file():
            raise HTTPException(409, "原页图片缺失，请重新识别")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest or save_preview(folder, data) != digest:
            raise HTTPException(409, "原页图片校验失败")
        p["preview_id"] = f"{version}-p{number:03}"
        p["preview_url"] = f"/api/import/{child.id}/ir/{version}/pages/{number}"
        page["preview_url"] = f"/api/import/{child.id}/pages/{number}"
    for b in ir["blocks"]:
        for region in b["regions"]:
            region["preview_id"] = f"{version}-p{region['page']:03}"
    ir.update(document_id=child.id, document_version=version)
    tmp = folder / f"{version}.part"
    tmp.write_text(json.dumps(ir, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / f"{version}.json")
    child.options = {
        **child.options,
        "document_version": version,
        "failed_pages": original.options.get("failed_pages", []),
    }
    child.pages = list(pages.values())
    child.raw_text = original.raw_text
    child.corrected_text = original.corrected_text
    child.status = "ready"
    child.progress = 100
    db.flush()
    return child


def numeric_tables(lines):
    """Detect bounded runs of aligned numeric rows, without guessing cell values."""
    group = []

    def table():
        if (
            len(group) < 3
            or sum(len(re.findall(r"\d+(?:[.,]\d+)*|X{3,}", lines[i]["text"])) >= 2 for i in group) < 2
        ):
            return None
        boxes = [lines[i]["box"] for i in group]
        left = min(b[0][0] for b in boxes)
        right = max(b[2][0] for b in boxes)
        top = min(b[0][1] for b in boxes)
        bottom = max(b[2][1] for b in boxes)
        if right <= left or bottom <= top:
            return None
        return list(group), (left, top, right, bottom)

    for i, line in enumerate([*lines, {}]):
        box = line.get("box")
        eligible = bool(
            box
            and line.get("column_gaps", 0) >= 2
            and not re.match(r"^\s*(?:[（(][a-zA-Z][）)]|\d+[.、]\s|\d+\.\d+\s+[A-Za-z])", line["text"])
            and box[2][0] > box[0][0]
            and box[2][1] > box[0][1]
        )
        adjacent = False
        if eligible and group:
            prev = lines[group[-1]]["box"]
            gap = box[0][1] - prev[2][1]
            adjacent = -2 <= gap <= max(4, prev[2][1] - prev[0][1]) * 1.5 and min(
                prev[2][0], box[2][0]
            ) > max(prev[0][0], box[0][0])
        if group and not adjacent:
            found = table()
            if found:
                yield found
            group = []
        if eligible:
            group.append(i)
