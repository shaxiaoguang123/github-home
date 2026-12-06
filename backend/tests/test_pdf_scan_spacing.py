import io
from contextlib import closing

import pytest
from PIL import Image, ImageDraw
from pypdfium2 import PdfDocument
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app.document_ir import build_ir
from app.markdown_checks import join_blocks
from app.ocr_worker import process_job, recognize_image
from app.pdf_scan_spacing import verify_scan_spaces


def box(left, top, right, bottom):
    return [[left, top], [right, top], [right, bottom], [left, bottom]]


@pytest.mark.parametrize("condition", ["printed", "tight", "ambiguous", "unmatched", "inline_code"])
def test_scan_space_needs_matching_letters_and_visible_gap(condition):
    recognized = "A printed sentence ends with several words."
    split = recognized.index(" sentence")
    original = recognized[:split] + recognized[split + 1:]
    if condition == "unmatched":
        original = original.replace("printedsentence", "privatedocument")
    if condition == "inline_code":
        original = "`" + original + "`"
    x = 25
    image = Image.new("L", (620, 130), "white")
    pen = ImageDraw.Draw(image)
    glyphs = []
    for i, char in enumerate(recognized):
        glyphs.append(box(x, 30, x + 8, 63))
        if char != " ":
            pen.rectangle((x + 2, 35, x + 7, 58), fill="black")
        if condition != "tight" or i != split:
            x += 10
    bounds = box(25, 30, x, 63)
    row = dict(text=recognized, box=bounds, confidence=0.99, _glyphs=(glyphs, list(recognized), [0.99] * len(glyphs)))
    source = dict(text=original, box=bounds)
    native = [source, dict(source)] if condition == "ambiguous" else [source]
    verify_scan_spaces(native, [row], image)
    assert source["text"] == original
    assert source.get("scan_spaces", []) == ([split] if condition == "printed" else [])
    pages = [dict(number=1, method="native-pdf", scan_overlay=True, blocks=native)]
    doc = build_ir(1, "f" * 32, "a" * 64, pages, 1)
    block = doc["blocks"][0]
    blocks = {block["id"]: block}
    assert join_blocks([block["id"]], blocks) == original
    assert join_blocks([block["id"]], blocks, display=True) == (recognized if condition == "printed" else original)


def test_unavailable_scan_glyphs_fall_back_to_the_line_ocr(monkeypatch):
    calls = []

    def ocr(_, **settings):
        annotate = settings.get("return_word_box", False)
        calls.append(annotate)
        if annotate:
            raise ValueError("Glyph layout unavailable")
        return [[box(10, 10, 80, 30), "A source line.", 0.98]], []

    monkeypatch.setattr("app.ocr_worker.get_ocr", lambda: ocr)
    text, blocks, confidence = recognize_image(Image.new("L", (100, 50), "white"), with_glyphs=True)
    assert (text, confidence) == ("A source line.", 0.98)
    assert calls == [True, False]
    assert "_glyphs" not in blocks[0]


@pytest.mark.ocr
def test_printed_space_is_restored_via_actual_pdf_import(admin_client):
    size = (720, 360)
    printed = ("The printed sentence preserves the exact wording.", "const sample = 'several words in the code';")
    hidden = ("The printedsentence preserves the exact wording.", "const sample = 'severalwords in the code';")
    stream = io.BytesIO()
    visible = Canvas(stream, pagesize=size)
    for y, line in zip((250, 180), printed, strict=True):
        visible.setFont("Helvetica", 20)
        visible.drawString(65, y, line)
    visible.save()
    with closing(PdfDocument(stream.getvalue())) as document, closing(document[0]) as page:
        bitmap = page.render(scale=2).to_pil().convert("RGB")
    overlaid = io.BytesIO()
    scanner = Canvas(overlaid, pagesize=size)
    scanner.drawImage(ImageReader(bitmap), 0, 0, *size)
    for y, line in zip((250, 180), hidden, strict=True):
        layer = scanner.beginText(65, y)
        layer.setFont("Helvetica", 20)
        layer.setTextRenderMode(3)
        layer.textLine(line)
        scanner.drawText(layer)
    scanner.save()
    response = admin_client.post("/api/import", files={"file": ("printed.pdf", overlaid.getvalue(), "application/pdf")})
    response.raise_for_status()
    job = response.json()["id"]
    process_job(job)
    response = admin_client.get(f"/api/import/{job}/ir")
    response.raise_for_status()
    blocks = {b["id"]: b for b in response.json()["blocks"]}
    assert [b["raw_text"] for b in blocks.values()] == list(hidden)
    assert all("_glyphs" not in b for b in blocks.values())
    assert join_blocks(list(blocks), blocks, display=True) == printed[0] + "\n" + hidden[1]
