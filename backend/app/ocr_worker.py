"""Persistent, single-process CPU document extraction worker.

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

from PIL import Image, ImageOps
from sqlalchemy import select, update

from .config import DATA_DIR, MAX_PDF_PAGES, UPLOAD_DIR
from .db import SessionLocal
from .models import Attachment, ImportJob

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
    handler = RotatingFileHandler(DATA_DIR / "ocr-worker.log", maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8")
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


def recognize_image(image: Image.Image) -> tuple[str, list[dict], float | None]:
    """Return actual OCR output, including low-confidence lines, never canned text."""
    import numpy as np

    image = ImageOps.exif_transpose(image).convert("RGB")
    if max(image.size) > 2400:
        image.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
    # Retain the preprocessed coordinate system in the displayed preview.
    image = ImageOps.autocontrast(image, cutoff=0.2)
    results, _elapsed = get_ocr()(np.asarray(image), use_cls=True, text_score=0.0)
    blocks = []
    for box, text, confidence in results or []:
        blocks.append(
            {
                "box": [[round(float(x), 2), round(float(y), 2)] for x, y in box],
                "text": str(text),
                "confidence": round(float(confidence), 5),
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


def _checkpoint(job_id: int, pages: list[dict], progress: int, *, done: bool = False) -> bool:
    with SessionLocal() as db:
        if _stopping:
            db.execute(
                update(ImportJob)
                .where(ImportJob.id == job_id, ImportJob.status == "processing")
                .values(status="queued")
            )
            db.commit()
            return False
        values = {
            "pages": pages,
            "raw_text": "\n\n".join(page["text"] for page in pages),
            "corrected_text": "\n\n".join(page.get("corrected_text", page["text"]) for page in pages),
            "progress": progress,
        }
        if done:
            values["status"] = "ready"
            values["error"] = (
                "" if any(p["text"].strip() for p in pages) else "未识别到文字，可手动校对或选择页面重试。"
            )
        changed = db.execute(
            update(ImportJob)
            .where(ImportJob.id == job_id, ImportJob.status.in_(["processing", "queued"]))
            .values(**values)
        )
        db.commit()
        return bool(changed.rowcount)


def _cancelled(job_id: int) -> bool:
    with SessionLocal() as db:
        job = db.get(ImportJob, job_id)
        return not job or job.status == "cancelled" or _stopping


def process_job(job_id: int) -> None:
    """Process one already claimed job; exposed for real integration tests."""
    started = time.perf_counter()
    try:
        with SessionLocal() as db:
            job = db.get(ImportJob, job_id)
            if not job or job.status == "cancelled":
                return
            attachment = db.get(Attachment, job.attachment_id)
            if not attachment:
                raise ValueError("源附件不存在")
            source = safe_source_path(attachment)
            mime = attachment.mime_type
            options = dict(job.options or {})
            previous = {int(page["number"]): page for page in job.pages or []}
            claimed = db.execute(
                update(ImportJob)
                .where(ImportJob.id == job_id, ImportJob.status.in_(["queued", "processing"]))
                .values(status="processing", error="", progress=1)
            )
            db.commit()
            if not claimed.rowcount:
                return

        output_dir = UPLOAD_DIR / f"import-{job_id}"
        output_dir.mkdir(exist_ok=True)
        force_pages = set(options.get("force_pages", []))
        pages: list[dict] = []
        preview_bytes = 0
        if mime in ("text/plain", "text/markdown"):
            text = source.read_text(encoding="utf-8-sig")
            pages = [
                {
                    "number": 1,
                    "text": text,
                    "corrected_text": text,
                    "method": "text",
                    "confidence": None,
                    "blocks": [],
                    "preview_url": None,
                }
            ]
            _checkpoint(job_id, pages, 100, done=True)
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
                if _cancelled(job_id):
                    return
                # Selected-page retry leaves the other page results untouched.
                if force_pages and number not in force_pages and number in previous:
                    pages.append(previous[number])
                    prior_preview = output_dir / f"page-{number}.png"
                    if prior_preview.exists():
                        preview_bytes += prior_preview.stat().st_size
                    if not _checkpoint(job_id, pages, int(number / total * 99)):
                        return
                    continue

                native_text = ""
                if pdf is not None:
                    native_text = (pdf.pages[index].extract_text() or "").strip()
                    page = pdf_renderer[index]
                    width, height = page.get_size()
                    scale = render_scale(width, height)
                    image = page.render(scale=scale).to_pil().convert("RGB")
                    page.close()
                else:
                    with Image.open(source) as opened:
                        opened.load()
                        image = ImageOps.exif_transpose(opened).convert("RGB")
                    image.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                rotation = 0
                if number in force_pages or not reliable_text(native_text):
                    image, rotation = orient_page(image)
                preview = io.BytesIO()
                image.save(preview, format="PNG", optimize=True)
                preview_bytes += preview.tell()
                if preview_bytes > MAX_PREVIEW_BYTES:
                    raise ValueError("文档预览超过 128 MB，请拆分文档后导入")
                (output_dir / f"page-{number}.png").write_bytes(preview.getvalue())
                if number not in force_pages and reliable_text(native_text):
                    text, blocks, confidence, method = native_text, [], None, "native-pdf"
                else:
                    text, blocks, confidence = recognize_image(image)
                    method = "rapidocr-cpu"
                result = {
                    "number": number,
                    "text": text,
                    "corrected_text": text,
                    "method": method,
                    "confidence": confidence,
                    "blocks": blocks,
                    "width": image.width,
                    "height": image.height,
                    "rotation": rotation,
                    "preview_url": f"/api/import/{job_id}/pages/{number}",
                    "low_confidence": any(b["confidence"] < 0.75 for b in blocks),
                }
                pages.append(result)
                if not _checkpoint(job_id, pages, int(number / total * 99)):
                    return
        finally:
            if pdf_renderer is not None:
                pdf_renderer.close()
        _checkpoint(job_id, pages, 100, done=True)
        with SessionLocal() as db:
            job = db.get(ImportJob, job_id)
            if job:
                job.options = {
                    **job.options,
                    "elapsed_seconds": round(time.perf_counter() - started, 3),
                    "engine": "RapidOCR/ONNX Runtime CPU",
                    "force_pages": [],
                }
                db.commit()
    except Exception as exc:  # noqa: BLE001 - isolate one failed document; persist the failure below
        # Error types/messages may be reported, but source text and absolute paths are not logged.
        with SessionLocal() as db:
            job = db.get(ImportJob, job_id)
            if job and job.status != "cancelled":
                job.status = "failed"
                job.error = f"文档处理失败 ({type(exc).__name__})。请检查文件、页数或 OCR 模型后重试。"
                db.commit()
        log.warning("Import job %s failed: %s", job_id, type(exc).__name__)


def claim_next() -> int | None:
    with SessionLocal() as db:
        job_id = db.scalar(
            select(ImportJob.id).where(ImportJob.status == "queued").order_by(ImportJob.id).limit(1)
        )
        if job_id is None:
            return None
        changed = db.execute(
            update(ImportJob)
            .where(ImportJob.id == job_id, ImportJob.status == "queued")
            .values(status="processing", progress=1)
        )
        db.commit()
        return job_id if changed.rowcount else None


def run_worker(*, once: bool = False) -> None:
    # WSL/Linux and macOS are the supported native environments. flock prevents
    # the reloader and a manually started worker from processing in parallel.
    import fcntl

    lock = open(DATA_DIR / ".ocr-worker.lock", "a+")  # noqa: SIM115 - held for the process, released in finally
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return

    def stop(_signum, _frame):
        global _stopping
        _stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with SessionLocal() as db:
        db.execute(update(ImportJob).where(ImportJob.status == "processing").values(status="queued"))
        db.commit()
    try:
        while not _stopping:
            job_id = claim_next()
            if job_id is not None:
                process_job(job_id)
            elif once:
                break
            else:
                time.sleep(0.35)
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def start_worker() -> None:
    global _process
    if os.getenv("OCR_WORKER_ENABLED", "1") == "0" or (_process and _process.poll() is None):
        return
    _process = subprocess.Popen(
        [sys.executable, "-m", "app.ocr_worker"],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def stop_worker() -> None:
    global _process
    if _process and _process.poll() is None:
        _process.terminate()
        try:
            _process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _process.kill()
            _process.wait(timeout=2)
    _process = None


if __name__ == "__main__":
    configure_worker_logging()
    parser = argparse.ArgumentParser(description="Process persistent document imports using CPU OCR")
    parser.add_argument("--once", action="store_true", help="Drain the existing queue and exit")
    run_worker(once=parser.parse_args().once)
