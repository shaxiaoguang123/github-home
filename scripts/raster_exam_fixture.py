"""Reproduce the paired public image-only exam input without changing the original."""

import argparse
import hashlib
import io
import json
from pathlib import Path

from pypdf import PdfReader
from pypdfium2 import PdfDocument
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifest = Path(__file__).resolve().parents[1] / "docs/testing/MIT_QUIZ3_RASTER_COLD.json"
    frozen = json.loads(manifest.read_text())
    source = args.source.read_bytes()
    if hashlib.sha256(source).hexdigest() != frozen["original_sha256"]:
        raise ValueError("The source does not match the pinned Quiz 3 solutions")
    document = PdfDocument(source)
    buffer = io.BytesIO()
    canvas = Canvas(buffer, invariant=1)
    canvas.setTitle("MIT 6.006 Spring 2020 Quiz 3 Solutions, raster rendition")
    canvas.setAuthor("Erik Demaine, Jason Ku, Justin Solomon / MIT OpenCourseWare")
    canvas.setSubject("CC BY-NC-SA 4.0, " + frozen["license"])
    for page in document:
        width, height = page.get_size()
        image = page.render(scale=2.5).to_pil().convert("L")
        jpeg = io.BytesIO()
        image.save(jpeg, format="JPEG", quality=90)
        jpeg.seek(0)
        canvas.setPageSize((width, height))
        canvas.drawImage(ImageReader(jpeg), 0, 0, width, height)
        canvas.showPage()
    canvas.save()
    generated = buffer.getvalue()
    pages = PdfReader(io.BytesIO(generated)).pages
    if len(pages) != len(frozen["pages_pdf_1based"]) or any(p.extract_text().strip() or not p.images for p in pages):
        raise ValueError("Raster output is incomplete or has a text layer")
    if hashlib.sha256(generated).hexdigest() != frozen["source_sha256"]:
        raise ValueError("Raster output differs from the frozen fixture. Use the locked PDF dependencies.")
    with args.output.open("xb") as output:
        output.write(generated)


if __name__ == "__main__":
    main()
