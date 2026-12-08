"""Persistent CPU document extraction worker with per-document memory isolation.

Jobs live in SQLite. The web process only enqueues jobs. This process claims a
job atomically and checkpoints each page, so cancellation and a restart never
silently discard the source or already extracted pages.
"""

from __future__ import annotations

import argparse
import io
import logging
import math
import os
import signal
import subprocess
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, ImageOps
from sqlalchemy import select, update

from .config import DATA_DIR, MAX_PDF_PAGES, UPLOAD_DIR
from .db import SessionLocal
from .document_ir import (
    DOCX_MIME,
    pdf_lines,
    pdf_raster_regions,
    preview_path,
    read_docx,
    save_ir,
    save_preview,
)
from .models import Attachment, ImportJob
from .pdf_examples import bounds, contains
from .pdf_scan_layout import (
    has_scan_overlay,
    mark_duplicate_transcriptions,
    mark_hidden_fragments,
    mark_overlaid_words,
)
from .pdf_scan_spacing import printable_prose, verify_scan_spaces

log = logging.getLogger(__name__)
_ocr = None
_process: subprocess.Popen | None = None
_stopping = False
Image.MAX_IMAGE_PIXELS = 25_000_000
MAX_PREVIEW_BYTES = 128 * 1024 * 1024


def render_scale(width: float, height: float) -> float:
    if not all(math.isfinite(value) and value > 0 for value in (width, height)):
        raise ValueError("PDF 页面尺寸无效")
    return min(2.4, 2200 / max(width, height))


def configure_worker_logging():
    handler = RotatingFileHandler(
        DATA_DIR / "ocr-worker.log", maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)


def safe_source_path(attachment: Attachment) -> Path:
    path = (UPLOAD_DIR / attachment.storage_key).resolve()
    if not path.is_relative_to(UPLOAD_DIR.resolve()) or not path.is_file():
        raise ValueError("源文件不存在或路径无效")
    return path


def get_ocr():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR

        # Explicitly CPU-only; small thread pools keep the UI responsive on a laptop.
        _ocr = RapidOCR(
            intra_op_num_threads=2,
            inter_op_num_threads=1,
            det_use_cuda=False,
            cls_use_cuda=False,
            rec_use_cuda=False,
            text_score=0.0,
        )
    return _ocr


def recognize_image(image: Image.Image, *, with_glyphs=False, classify_lines=True) -> tuple[str, list[dict], float | None]:
    """Return actual OCR output, including low-confidence lines, never canned text."""
    import cv2
    import numpy as np

    image = ImageOps.exif_transpose(image).convert("RGB")
    if max(image.size) > 2400:
        image.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
    # Retain the preprocessed coordinate system in the displayed preview.
    image = ImageOps.autocontrast(image, cutoff=0.2)
    engine, pixels = get_ocr(), np.asarray(image)
    try:
        results, _elapsed = engine(pixels, use_cls=classify_lines, text_score=0.0, return_word_box=with_glyphs)
    except (cv2.error, ValueError, IndexError, ZeroDivisionError):
        if not with_glyphs:
            raise
        log.warning("Scan glyph positions unavailable, retrying line OCR")
        results, _elapsed = engine(pixels, use_cls=classify_lines, text_score=0.0)
    blocks = []
    for box, text, confidence, *glyphs in results or []:
        blocks.append(
            {
                "box": [[round(float(x), 2), round(float(y), 2)] for x, y in box],
                "text": str(text),
                "confidence": round(float(confidence), 5),
                **({"_glyphs": glyphs} if len(glyphs) == 3 else {}),
            }
        )
    text = "\n".join(block["text"] for block in blocks)
    confidence = sum(b["confidence"] for b in blocks) / len(blocks) if blocks else None
    return text, blocks, confidence


def orient_page(image: Image.Image) -> tuple[Image.Image, int]:
    """Use real line orientation predictions to rotate an upside-down page.

    Rotating individual line crops alone recognizes upside-down text but reverses
    document order. Correct the page first so question/answer ordering survives.
    """
    import numpy as np

    array = np.asarray(image)
    engine = get_ocr()
    boxes, _ = engine.text_det(array)
    if boxes is None or len(boxes) == 0:
        return image, 0
    crops = engine.get_crop_img_list(array, boxes[:10])
    _, labels, _ = engine.text_cls(crops)
    certain = [label for label, confidence in labels if float(confidence) >= 0.9]
    if certain and sum(label == "180" for label in certain) / len(certain) >= 0.7:
        return image.rotate(180), 180
    return image, 0


def reliable_text(text: str) -> bool:
    visible = [char for char in text if not char.isspace()]
    return (
        len(visible) >= 4
        and sum(c.isalnum() for c in visible) >= 4
        and text.count("\ufffd") < max(2, len(visible) * 0.02)
    )


def artwork_regions(image, raster, lines):
    import numpy as np

    boxes = [tuple(round(v) for v in bounds(b["box"])) for b in lines if b.get("box")]
    ink = np.asarray(image.convert("L")) < 180
    for x0, y0, x1, y1 in boxes:
        pad = max(3, (y1 - y0) // 8)
        ink[max(0, y0 - pad):max(0, y1 + pad), max(0, x0 - pad):max(0, x1 + pad)] = False
    seeds = [
        (y0, y1)
        for x0, y0, x1, y1 in raster
        if np.count_nonzero(ink[y0:y1, x0:x1]) >= max(30, (x1 - x0) * (y1 - y0) * 0.013)
    ]
    # Keep the vectors around a raster element, including grid lines and graph edges.
    rows = np.flatnonzero(np.count_nonzero(ink, axis=1) >= 3)
    gap = max(8, image.height // 120)
    for segment in np.split(rows, np.flatnonzero(np.diff(rows) > gap) + 1):
        if not len(segment):
            continue
        top, bottom = int(segment[0]), int(segment[-1] + 1)
        if bottom - top < 32:
            continue
        columns = np.flatnonzero(np.any(ink[top:bottom], axis=0))
        left, right = int(columns[0]), int(columns[-1] + 1)
        if right - left < 72:
            continue
        if not any(min(y1, bottom) - max(y0, top) >= min(12, (y1 - y0) / 3) for y0, y1 in seeds):
            panel = ink[top:bottom, left:right]
            # A blank vector grid has rules in both directions and no contained text.
            rules = [np.mean(panel, axis=axis) > 0.65 for axis in (0, 1)]
            if any(int(r[0]) + np.count_nonzero(r[1:] & ~r[:-1]) < 4 for r in rules) or any(
                contains((left, top, right, bottom), box) for box in boxes
            ):
                continue
        label_gap = max(16, image.width // 30)
        labels = [
            (x0, y0, x1, y1)
            for x0, y0, x1, y1 in boxes
            if left - label_gap < (x0 + x1) / 2 < right + label_gap
            and top - label_gap < (y0 + y1) / 2 < bottom + label_gap
        ]
        if labels:
            left = min(left, min(box[0] for box in labels))
            top = min(top, min(box[1] for box in labels))
            right = max(right, max(box[2] for box in labels))
            bottom = max(bottom, max(box[3] for box in labels))
        yield max(0, left - 12), max(0, top - 12), min(image.width, right + 12), min(image.height, bottom + 12)


def pdf_insertion_index(rect, anchors, width, native_count, *, figure=False):
    left, top, right, bottom = rect
    if figure:
        side = [(i, r) for i, r in anchors if top <= (r[1] + r[3]) / 2 <= bottom]
        right_column = [i for i, r in side if 0 <= r[0] - right <= width // 9]
        left_column = [i for i, r in side if 0 <= left - r[2] <= width // 9]
        if len(right_column) >= 3:
            return min(right_column)
        if len(left_column) >= 3:
            return max(left_column) + 1
    aligned = [(i, r) for i, r in anchors if min(r[2], right) > max(r[0], left)]
    if aligned:
        earlier = [(i, r) for i, r in aligned if (r[1] + r[3]) / 2 < top]
        if earlier:
            return max(earlier, key=lambda pair: pair[1][3])[0] + 1
        return min(aligned, key=lambda pair: pair[1][1])[0]
    if anchors:
        index, anchor = min(anchors, key=lambda pair: abs(pair[1][0] + pair[1][2] - left - right))
        return index + (anchor[0] + anchor[2] < left + right)
    return native_count


def supplement_pdf_page(page, image, native, job_id, attempt, number):
    raster = list(pdf_raster_regions(page, image.size))
    scan_overlay = has_scan_overlay(page, raster, image.size)
    recognized = []
    if raster:
        mask = Image.new("RGB", image.size, "white")
        for box in raster:
            mask.paste(image.crop(box), box)
        if scan_overlay and any(printable_prose(block) for block in native):
            _, recognized, _ = recognize_image(mask, with_glyphs=True)
        else:
            _, recognized, _ = recognize_image(mask)
    if scan_overlay:
        mark_hidden_fragments(native, recognized)
        mark_overlaid_words(native, recognized, image)
        verify_scan_spaces(native, recognized, image)
        for line in recognized:
            line.pop("_glyphs", None)
    artwork = []
    text = native + [b for b in recognized if b["confidence"] >= 0.75]
    for index, box in enumerate(artwork_regions(image, raster, text), 1):
        aid = keep_page_image(job_id, attempt, f"figure-{number}-{index}.png", image.crop(box))
        if aid:
            artwork.append((box, aid))
    figures = [
        {
            "box": [[left, top], [right, top], [right, bottom], [left, bottom]],
            "text": f"![第 {number} 页图像 {index}](/api/files/{aid}/download)",
            "kind": "image",
            "method": "native-pdf",
        }
        for index, ((left, top, right, bottom), aid) in enumerate(artwork, 1)
    ]
    anchors = [(i, bounds(block["box"])) for i, block in enumerate(native) if block["box"]]
    additions = {}
    confidences = []
    for block in sorted(recognized + figures, key=lambda b: (b["box"][0][1], b["box"][0][0])):
        left, top, right, bottom = bounds(block["box"])
        if "confidence" in block:
            if any(
                min(r[2], right) - max(r[0], left) >= 0.75 * (right - left)
                and min(r[3], bottom) - max(r[1], top) >= 0.6 * min(r[3] - r[1], bottom - top)
                for _, r in anchors
            ) or (
                block["confidence"] < 0.75
                and any(
                    contains((x0 - 2, y0 - 2, x1 + 2, y1 + 2), (left, top, right, bottom))
                    for (x0, y0, x1, y1), _ in artwork
                )
            ):
                continue
            if scan_overlay:
                mark_duplicate_transcriptions(native, block, (left, top, right, bottom), anchors)
            block["method"] = "rapidocr-cpu"
            confidences.append(block["confidence"])
        position = pdf_insertion_index(
            (left, top, right, bottom), anchors, image.width, len(native), figure=block.get("kind") == "image"
        )
        additions.setdefault(position, []).append(block)
    if not additions:
        return native, None, scan_overlay

    merged = []
    positions = []
    for i, block in enumerate(native):
        merged.extend(additions.get(i, ()))
        block["method"] = "native-pdf"
        merged.append(block)
        positions.append(len(merged))
    merged.extend(additions.get(len(native), ()))
    for i, block in enumerate(native):
        if frame := block.get("worked_example"):
            start, end = frame
            if positions[end - 1] - positions[i] == end - 1 - i:
                block["worked_example"] = [positions[start - 1], positions[end - 1]]
            else:
                del block["worked_example"]
    return merged, sum(confidences) / len(confidences) if confidences else None, scan_overlay


def retained_page_images(previous, size, rotation):
    width, height = size
    if (previous.get("width"), previous.get("height")) != size:
        return []
    images = [b for b in previous.get("blocks", []) if b.get("kind") == "image"]
    if rotation == previous.get("rotation", 0):
        return images
    return [{**b, "box": [[width - x, height - y] for x, y in b["box"]]} for b in images]


def _checkpoint(
    job_id: int,
    pages: list[dict],
    progress: int,
    *,
    attempt: int,
    elapsed_seconds: float | None = None,
    done: bool = False,
    document_version: str | None = None,
) -> bool:
    with SessionLocal() as db:
        if _stopping:
            db.execute(
                update(ImportJob)
                .where(ImportJob.id == job_id, ImportJob.attempt == attempt, ImportJob.status == "processing")
                .values(status="queued")
            )
            db.commit()
            return False
        from .import_monitor import event, held
        from .scheduling import lock

        lock(db)
        job = db.get(ImportJob, job_id)
        if not job or job.attempt != attempt or job.status != "processing":
            return False
        pause = held(db, job) and not done
        failed_pages = [p["number"] for p in pages if p.get("method") == "failed"]
        values = {
            "options": {**job.options, "saved_pages": len(pages), "failed_pages": failed_pages},
            "pages": pages,
            "raw_text": "\n\n".join(page["text"] for page in pages),
            "corrected_text": "\n\n".join(page.get("corrected_text", page["text"]) for page in pages),
            "progress": progress,
        }
        if document_version:
            job = db.get(ImportJob, job_id)
            if job is None:
                return False
            values["options"].update(document_version=document_version, force_pages=[])
        if elapsed_seconds is not None:
            values["options"].update(elapsed_seconds=elapsed_seconds, engine="RapidOCR/ONNX Runtime CPU")
        if done:
            values["status"] = "failed" if failed_pages and len(failed_pages) == len(pages) else "ready"
            values["error"] = (
                "" if any(p["text"].strip() for p in pages) else "未识别到文字，可手动校对或选择页面重试。"
            )
            if failed_pages:
                values["error"] = f"{len(failed_pages)} 页识别失败。请重试失败页。"
                if len(failed_pages) < len(pages):
                    values["error"] = f"{len(failed_pages)} 页识别失败，其余页已保留。请重试失败页。"
        if pause:
            values["status"] = "queued"
        changed = db.execute(
            update(ImportJob)
            .where(ImportJob.id == job_id, ImportJob.attempt == attempt, ImportJob.status == "processing")
            .values(**values)
        )
        if changed.rowcount and done and not failed_pages and values["options"].get("automatic_request"):
            from .ingestion import AUTOMATIC_AUTH_EXPIRED, AUTOMATIC_START_FAILED, Analyze, queue_extraction
            from .intake import validate

            options = dict(values["options"])
            request = options.pop("automatic_request")
            job = db.get(ImportJob, job_id)
            job.options = options
            try:
                validate(db, values["options"])
            except HTTPException:
                job.error = AUTOMATIC_AUTH_EXPIRED
            else:
                try:
                    with db.begin_nested():
                        queue_extraction(
                            db,
                            job_id,
                            Analyze(
                                automatic=True,
                                parallel=request.get("parallel", False),
                                format_ai=request.get("format_ai", False),
                                table_model=request.get("table_model"),
                                table_profile=request.get("table_profile"),
                                audit_model=request.get("reviewer"),
                                audit_profile=request.get("reviewer_profile"),
                                semantic_duplicates=request.get("semantic_duplicates", False),
                                model_id=request["model"],
                                token_limit=request.get("budget"),
                                generate_missing=bool(request["answer"]),
                                answer_model=request["answer"],
                            ),
                        )
                except (ValueError, HTTPException):
                    job.error = AUTOMATIC_START_FAILED
        if changed.rowcount:
            if not done and failed_pages and pages[-1]["number"] in failed_pages:
                event(db, job_id, "ocr.page_failed", page=pages[-1]["number"])
            else:
                event(db, job_id, "ocr.done" if done else "ocr.page", pages=len(pages), failed=len(failed_pages))
            if done and values["options"].get("ocr_replay"):
                from .ocr_replay import after_recognition

                after_recognition(db, job)
        db.commit()
        return bool(changed.rowcount) and not pause


def _cancelled(job_id: int, attempt: int) -> bool:
    with SessionLocal() as db:
        job = db.get(ImportJob, job_id)
        return not job or job.status != "processing" or job.attempt != attempt or _stopping


def keep_page_image(job_id, attempt, name, image):
    from .files import store_bytes
    from .scheduling import lock

    buf = io.BytesIO()
    image.save(buf, format="PNG")
    if buf.tell() > 4 * 1024 * 1024:
        return None
    with SessionLocal.begin() as db:
        lock(db)
        job = db.get(ImportJob, job_id)
        if not job or job.attempt != attempt or job.status != "processing":
            return None
        embedded = set(job.options.get("embedded_images", []))
        if len(embedded) >= 500:
            return None
        attachment = store_bytes(db, name, buf.getvalue())
        if attachment.mime_type != "image/png":
            return None
        embedded.add(attachment.id)
        job.options = {**job.options, "embedded_images": sorted(embedded)}
        return attachment.id


def keep_table_images(job_id, attempt, number, image, blocks):
    from .document_ir import numeric_tables

    for table_number, (indexes, box) in enumerate(numeric_tables(blocks)):
        for i in indexes:
            blocks[i].update(table_start=indexes[0] + 1, table_end=indexes[-1] + 1)
        left, top, right, bottom = box
        # Include antialiasing at glyph edges. Add the larger display margin
        # synthetically so no neighbouring source text enters the crop.
        left, top = max(0, left - 2), max(0, top - 2)
        right, bottom = min(image.width, right + 2), min(image.height, bottom + 2)
        if (
            table_number >= 100
            or len(indexes) > 100
            or box[0] < 0
            or box[1] < 0
            or box[2] > image.width
            or box[3] > image.height
        ):
            continue
        # Do not include neighbouring text or silently attach a partial table.
        if any(
            i not in indexes
            and b.get("kind") != "image"
            and b.get("box")
            and b["box"][0][0] < right
            and b["box"][2][0] > left
            and b["box"][0][1] < bottom
            and b["box"][2][1] > top
            for i, b in enumerate(blocks)
        ):
            continue
        crop = image.crop((left, top, right, bottom))
        crop = ImageOps.expand(crop, border=max(12, crop.width // 24), fill="white")
        if aid := keep_page_image(job_id, attempt, f"table-{number}-{indexes[0] + 1}.png", crop):
            for i in indexes:
                blocks[i]["table_image"] = aid


def read_page(source, pdf, renderer, number, job_id, attempt, *, forced=False, previous=None):
    from cv2 import error as CvError
    from pypdf.errors import PdfReadError
    from pypdfium2 import PdfiumError
    from pypdfium2 import raw as pdfium

    image = None
    blocks = []
    confidence = None
    geometry = {}
    rotation = 0
    source_error = None
    failure = ""
    classify_lines = True
    try:
        if pdf is None:
            with Image.open(source) as opened:
                opened.load()
                image = ImageOps.exif_transpose(opened).convert("RGB")
            image.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
        else:
            index = number - 1
            try:
                native_text = (pdf.pages[index].extract_text() or "").strip()
            except (PdfReadError, ValueError) as exc:
                source_error = exc
                native_text = ""
            page = renderer[index]
            try:
                width, height = page.get_size()
                scale = render_scale(width, height)
                image = page.render(scale=scale).to_pil().convert("RGB")
                geometry = {
                    "media_box": page.get_mediabox(),
                    "crop_box": page.get_cropbox(),
                    "pdf_rotation_deg": page.get_rotation(),
                    "render_scale": scale,
                }
                if not forced and reliable_text(native_text):
                    blocks = pdf_lines(page, image.size, image=image)
                    if reliable_text("\n".join(b["text"] for b in blocks)):
                        blocks, confidence, scan_overlay = supplement_pdf_page(
                            page, image, blocks, job_id, attempt, number
                        )
                        if scan_overlay:
                            geometry["scan_overlay"] = True
                    else:
                        blocks = []
                if not blocks and not forced and sum(c.isalpha() for c in native_text) >= 40:
                    try:
                        # Rotating individual formula lines damages upright born-digital pages.
                        images = page.get_objects(filter=(pdfium.FPDF_PAGEOBJ_IMAGE, pdfium.FPDF_PAGEOBJ_FORM))
                        classify_lines = next(images, None) is not None
                    except PdfiumError:
                        pass
            finally:
                page.close()

        if blocks:
            method = "hybrid-pdf" if confidence is not None else "native-pdf"
            if method == "native-pdf" and any(b.get("kind") == "image" for b in blocks):
                method = "native-pdf-artwork"
        else:
            extrema = image.getextrema()
            if source_error is not None and extrema == ((255, 255),) * 3:
                raise source_error
            if all(low == high for low, high in extrema):
                text, method = "", "blank-page"
            else:
                image, rotation = orient_page(image)
                text, blocks, confidence = recognize_image(image, classify_lines=classify_lines)
                method = "rapidocr-cpu"
            if source_error is not None and not reliable_text(text):
                raise source_error
            if forced:
                retained = retained_page_images(previous or {}, image.size, rotation)
                if retained:
                    blocks = sorted(blocks + retained, key=lambda b: (bounds(b["box"])[1], bounds(b["box"])[0]))
    except (PdfReadError, PdfiumError, CvError, ValueError, IndexError, ZeroDivisionError) as exc:
        if pdf is None:
            raise
        failure = type(exc).__name__
        log.warning("Import job %s page %s could not be recognized: %s", job_id, number, failure)
        method, blocks, confidence = "failed", [], None
    text = "\n".join(b["text"] for b in blocks)
    return {
        "number": number,
        "text": text,
        "corrected_text": text,
        "method": method,
        "confidence": confidence,
        "blocks": blocks,
        **geometry,
        "rotation": rotation,
        "preview_url": None,
        **({"recognition_error": failure} if failure else {}),
        "low_confidence": any(b.get("confidence", 1) < 0.75 for b in blocks),
    }, image


def process_job(job_id: int, attempt: int | None = None) -> None:
    """A direct invocation claims its own queued attempt, just like the worker."""
    if attempt is None:
        claim = claim_next(job_id)
        if claim is None:
            return
        _, attempt = claim
    started = time.perf_counter()
    try:
        with SessionLocal() as db:
            job = db.get(ImportJob, job_id)
            if not job or job.status != "processing" or job.attempt != attempt:
                return
            attachment = db.get(Attachment, job.attachment_id)
            if not attachment:
                raise ValueError("源附件不存在")
            source = safe_source_path(attachment)
            file_hash, attachment_id = attachment.sha256, attachment.id
            mime = attachment.mime_type
            options = dict(job.options or {})
            saved_pages = job.pages[: options.get("saved_pages", 0)]
            previous_job = job
            if (
                options.get("force_pages")
                and options.get("retry_source_id")
                and not options.get("document_version")
            ):
                previous_job = db.get(ImportJob, options["retry_source_id"])
                if not previous_job or previous_job.attachment_id != attachment.id:
                    raise ValueError("原识别任务不可用")
            previous_id = previous_job.id
            previous = {int(page["number"]): page for page in previous_job.pages or []}
        output_dir = UPLOAD_DIR / f"import-{job_id}"
        output_dir.mkdir(exist_ok=True)
        force_pages = set(options.get("force_pages", []))
        pages: list[dict] = []
        preview_bytes = 0
        if mime in ("text/plain", "text/markdown", DOCX_MIME):
            if mime == DOCX_MIME:
                from .files import store_bytes
                from .scheduling import lock

                with SessionLocal.begin() as db:
                    lock(db)
                    current = db.get(ImportJob, job_id)
                    if not current or current.attempt != attempt or current.status != "processing":
                        return
                    embedded = set(current.options.get("embedded_images", []))

                    def store_image(name, raw):
                        a = store_bytes(db, name, raw)
                        if not a.mime_type.startswith("image/"):
                            return None
                        embedded.add(a.id)
                        return a.id

                    blocks = read_docx(source, store_image)
                    current.options = {**current.options, "embedded_images": sorted(embedded)}
                text = "\n".join(b["text"] for b in blocks)
            else:
                text = source.read_text(encoding="utf-8-sig")
                blocks = [
                    {"text": line, "line": i} for i, line in enumerate(text.splitlines(), 1) if line.strip()
                ]
            if len(text) > 2_000_000 or len(blocks) > 50_000:
                raise ValueError("文本过长，请拆分后导入")
            pages = [
                {
                    "number": 1,
                    "text": text,
                    "corrected_text": text,
                    "method": "docx" if mime == DOCX_MIME else "text",
                    "confidence": None,
                    "blocks": blocks,
                    "preview_url": None,
                }
            ]
            version = save_ir(job_id, file_hash, pages, attachment_id)
            _checkpoint(
                job_id,
                pages,
                100,
                attempt=attempt,
                done=True,
                document_version=version,
                elapsed_seconds=round(time.perf_counter() - started, 3),
            )
            return

        pdf = None
        pdf_renderer = None
        if mime == "application/pdf":
            import pypdfium2 as pdfium
            from pypdf import PdfReader

            pdf = PdfReader(str(source), strict=False)
            if pdf.is_encrypted:
                raise ValueError("不支持加密 PDF，请先移除密码")
            total = len(pdf.pages)
            if not 0 < total <= MAX_PDF_PAGES:
                raise ValueError(f"PDF 页数必须为 1–{MAX_PDF_PAGES}")
            pdf_renderer = pdfium.PdfDocument(str(source))
        else:
            total = 1

        try:
            for index in range(total):
                number = index + 1
                if _cancelled(job_id, attempt):
                    return
                if index < len(saved_pages):
                    saved = dict(saved_pages[index])
                    if saved.get("preview_sha256"):
                        import hashlib

                        raw = preview_path(job_id, saved).read_bytes()
                        if hashlib.sha256(raw).hexdigest() != saved["preview_sha256"]:
                            raise ValueError("已保存页图校验失败")
                        preview_bytes += len(raw)
                    pages.append(saved)
                    continue
                # Selected-page retry leaves the other page results untouched.
                if force_pages and number not in force_pages and number in previous:
                    saved = dict(previous[number])
                    prior_preview = preview_path(previous_id, saved)
                    if prior_preview.exists():
                        preview_bytes += prior_preview.stat().st_size
                        if preview_bytes > MAX_PREVIEW_BYTES:
                            raise ValueError("文档预览超过 128 MB，请拆分文档后导入")
                        if previous_id != job_id or not saved.get("preview_sha256"):
                            copied = save_preview(output_dir, prior_preview.read_bytes())
                            if saved.get("preview_sha256") and saved["preview_sha256"] != copied:
                                raise ValueError("原页面预览已变化，请完整重新识别")
                            saved["preview_sha256"] = copied
                            saved["preview_url"] = f"/api/import/{job_id}/pages/{number}"
                    elif saved.get("preview_sha256"):
                        raise ValueError("原页面预览缺失，请完整重新识别")
                    pages.append(saved)
                    if not _checkpoint(job_id, pages, int(number / total * 99), attempt=attempt):
                        return
                    continue

                result, image = read_page(
                    source, pdf, pdf_renderer, number, job_id, attempt,
                    forced=number in force_pages, previous=previous.get(number),
                )
                if image is not None:
                    preview = io.BytesIO()
                    image.save(preview, format="PNG")
                    preview_bytes += preview.tell()
                    if preview_bytes > MAX_PREVIEW_BYTES:
                        raise ValueError("文档预览超过 128 MB，请拆分文档后导入")
                    result.update(
                        preview_sha256=save_preview(output_dir, preview.getvalue()),
                        width=image.width, height=image.height, preview_url=f"/api/import/{job_id}/pages/{number}",
                    )
                    if result["method"].startswith(("native-pdf", "hybrid-pdf")):
                        keep_table_images(job_id, attempt, number, image, result["blocks"])
                pages.append(result)
                if not _checkpoint(job_id, pages, int(number / total * 99), attempt=attempt):
                    return
        finally:
            if pdf_renderer is not None:
                pdf_renderer.close()
        version = save_ir(job_id, file_hash, pages, attachment_id)
        if not _checkpoint(
            job_id,
            pages,
            100,
            attempt=attempt,
            done=True,
            document_version=version,
            elapsed_seconds=round(time.perf_counter() - started, 3),
        ):
            return
    except Exception as exc:  # noqa: BLE001 - isolate one failed document; persist the failure below
        # Error types/messages may be reported, but source text and absolute paths are not logged.
        with SessionLocal() as db:
            db.execute(
                update(ImportJob)
                .where(ImportJob.id == job_id, ImportJob.attempt == attempt, ImportJob.status == "processing")
                .values(
                    status="failed",
                    error=f"文档处理失败 ({type(exc).__name__})。请检查文件、页数或 OCR 模型后重试。",
                )
            )
            db.commit()
        log.warning("Import job %s failed: %s", job_id, type(exc).__name__)


def claim_next(job_id: int | None = None) -> tuple[int, int] | None:
    with SessionLocal() as db:
        from sqlalchemy.orm import load_only

        from .import_monitor import held
        from .scheduling import lock

        query = (
            select(ImportJob)
            .where(ImportJob.status == "queued")
            .options(load_only(ImportJob.options))
            .order_by(ImportJob.id)
        )
        if job_id is not None:
            query = query.where(ImportJob.id == job_id)
        if not db.scalar(select(ImportJob.id).where(ImportJob.status == "queued").limit(1)):
            return None
        lock(db)
        job_id = next((j.id for j in db.scalars(query) if not held(db, j)), None)
        if job_id is None:
            return None
        generation = db.scalar(
            update(ImportJob)
            .where(ImportJob.id == job_id, ImportJob.status == "queued")
            .values(status="processing", progress=1, error="", attempt=ImportJob.attempt + 1)
            .returning(ImportJob.attempt)
        )
        db.commit()
        return (job_id, generation) if generation is not None else None


def run_worker(*, once: bool = False, parent_pid: int | None = None) -> None:
    from filelock import FileLock, Timeout

    lock = FileLock(DATA_DIR / ".ocr-worker.lock")
    active: subprocess.Popen | None = None
    parent_pid = parent_pid if parent_pid is not None else os.getppid()

    def stop(_signum, _frame):
        global _stopping
        _stopping = True
        if active and active.poll() is None:
            try:
                active.terminate()
            except ProcessLookupError:
                pass

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while not _stopping and (parent_pid == 1 or os.getppid() == parent_pid):
        try:
            lock.acquire(timeout=0.35)
            break
        except Timeout:
            continue
    else:
        return
    try:
        if _stopping or (parent_pid != 1 and os.getppid() != parent_pid):
            return
        with SessionLocal() as db:
            db.execute(update(ImportJob).where(ImportJob.status == "processing").values(status="queued"))
            db.commit()
        while not _stopping:
            if parent_pid != 1 and os.getppid() != parent_pid:
                stop(None, None)
                break
            claim = claim_next()
            if claim is not None:
                job_id, attempt = claim
                try:
                    active = subprocess.Popen(
                        [sys.executable, "-m", "app.ocr_worker", "--job-id", str(job_id), "--attempt", str(attempt)]
                    )
                    if _stopping and active.poll() is None:
                        active.terminate()
                    stopping_waits = 0
                    while True:
                        try:
                            failure = active.wait(timeout=1)
                            break
                        except subprocess.TimeoutExpired:
                            if parent_pid != 1 and os.getppid() != parent_pid:
                                stop(None, None)
                            if _stopping:
                                stopping_waits += 1
                                if stopping_waits >= 3 and active.poll() is None:
                                    try:
                                        active.kill()
                                    except ProcessLookupError:
                                        pass
                    active = None
                except OSError:
                    failure = -1
                if failure:
                    with SessionLocal() as db:
                        db.execute(
                            update(ImportJob)
                            .where(
                                ImportJob.id == job_id,
                                ImportJob.attempt == attempt,
                                ImportJob.status == "processing",
                            )
                            .values(
                                status="queued" if _stopping else "failed",
                                error="" if _stopping else "文档处理进程异常退出，请重试。",
                            )
                        )
                        db.commit()
                    log.warning("Import job %s worker exited with code %s", job_id, failure)
            elif once:
                break
            else:
                time.sleep(0.35)
    finally:
        lock.release()


def start_worker() -> None:
    global _process
    if os.getenv("OCR_WORKER_ENABLED", "1") == "0" or (_process and _process.poll() is None):
        return
    _process = subprocess.Popen(
        [sys.executable, "-m", "app.ocr_worker", "--parent-pid", str(os.getpid())],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name == "posix",
    )


def stop_worker() -> None:
    global _process
    if _process and _process.poll() is None:
        _process.terminate()
        try:
            _process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(_process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                _process.kill()
            _process.wait(timeout=2)
    _process = None


if __name__ == "__main__":
    configure_worker_logging()
    parser = argparse.ArgumentParser(description="Process persistent document imports using CPU OCR")
    parser.add_argument("--once", action="store_true", help="Drain the existing queue and exit")
    parser.add_argument("--job-id", type=int)
    parser.add_argument("--attempt", type=int)
    parser.add_argument("--parent-pid", type=int)
    args = parser.parse_args()
    if (args.job_id is None) != (args.attempt is None):
        parser.error("--job-id and --attempt must be used together")
    if args.job_id is not None:
        process_job(args.job_id, args.attempt)
    else:
        run_worker(once=args.once, parent_pid=args.parent_pid)
