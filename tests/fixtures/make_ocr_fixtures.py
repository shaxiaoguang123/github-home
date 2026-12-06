"""Create original, reproducible OCR acceptance materials (no third-party documents)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def generate(destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    fonts = [
        Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'),
        Path('/System/Library/Fonts/PingFang.ttc'),
        Path('/System/Library/Fonts/Hiragino Sans GB.ttc'),
        Path('C:/Windows/Fonts/msyh.ttc'),
        Path('/mnt/c/Windows/Fonts/msyh.ttc'),
    ]
    font_path = next((path for path in fonts if path.exists()), None)
    if font_path is None:
        raise RuntimeError('Install fonts-noto-cjk to generate the Chinese OCR fixtures')
    font = ImageFont.truetype(str(font_path), 48)
    lines = [
        '1. 什么是 RAII？',
        '答：资源获取即初始化。',
        '2. TCP 如何保证可靠传输？',
        '答：使用序号、确认和重传。',
        '3. C++ 智能指针用于什么？',
        '答：管理对象生命周期。',
    ]
    mixed = Image.new('RGB', (1500, 850), 'white')
    draw = ImageDraw.Draw(mixed)
    for index, text in enumerate(lines):
        draw.text((80, 65 + index * 115), text, fill='#111111', font=font)
    mixed.save(destination / 'mixed-questions.png')
    mixed.save(destination / 'mixed-questions.webp', quality=85)
    chinese = Image.new('RGB', (1400, 400), 'white')
    draw = ImageDraw.Draw(chinese)
    draw.text((70, 70), '什么是操作系统中的虚拟内存？', fill='black', font=font)
    draw.text((70, 200), '虚拟内存为进程提供独立的地址空间。', fill='black', font=font)
    chinese.save(destination / 'chinese.png')
    blurred = ImageEnhance.Contrast(mixed.filter(ImageFilter.GaussianBlur(1.8))).enhance(0.6)
    blurred.save(destination / 'low-quality.jpg', quality=38)
    rotated = mixed.rotate(180)
    rotated.save(destination / 'rotated.png')
    cross = canvas.Canvas(str(destination / 'review-spread.pdf'), pagesize=(440, 260), invariant=1)
    cross.setFont('Helvetica', 15)
    cross.drawString(24, 206, 'How can a study note be recovered')
    cross.showPage()
    cross.setFont('Helvetica', 15)
    for index, line in enumerate(['after closing the editor?', 'Answer: Restore the saved draft.', 'Which key opens search?']):
        cross.drawString(24, 214 - 52 * index, line)
    cross.save()
    native = canvas.Canvas(str(destination / 'native.pdf'), pagesize=(650, 600), invariant=1)
    native.setFont('Helvetica', 18)
    for i, text in enumerate(['1. What is RAII?', 'Answer: Resource Acquisition Is Initialization.', '2. How does TCP provide reliability?', 'Answer: Sequence numbers, acknowledgements and retransmission.']):
        native.drawString(40, 530 - i * 70, text)
    native.save()
    # The object graph is readable, but this deliberately truncated content
    # stream fails during text extraction. It exercises real worker failure,
    # retry, and manual recovery without a fake error endpoint.
    damaged = PdfWriter()
    damaged.add_page(PdfReader(destination / 'native.pdf').pages[0])
    truncated = DecodedStreamObject()
    truncated.set_data(b'BT /F1 12 Tf 10 10 Td (deliberately truncated original')
    damaged.pages[0][NameObject('/Contents')] = damaged._add_object(truncated)
    with (destination / 'damaged-content.pdf').open('wb') as output:
        damaged.write(output)
    scanned = canvas.Canvas(str(destination / 'scan.pdf'), pagesize=(750, 425), invariant=1)
    scanned.drawImage(ImageReader(mixed), 0, 0, 750, 425)
    scanned.save()
    multi = canvas.Canvas(str(destination / 'multi-page.pdf'), pagesize=(750, 425), invariant=1)
    multi.setFont('Helvetica', 18)
    multi.drawString(40, 350, '1. Explain a mutex.')
    multi.drawString(40, 290, 'Answer: A mutex provides mutual exclusion.')
    multi.showPage()
    multi.drawImage(ImageReader(mixed), 0, 0, 750, 425)
    multi.save()
    partial = PdfWriter()
    for name in ("native.pdf", "damaged-content.pdf", "multi-page.pdf"):
        partial.add_page(PdfReader(destination / name).pages[0])
    with (destination / 'failed-middle.pdf').open('wb') as output:
        partial.write(output)
    hybrid = canvas.Canvas(str(destination / 'hybrid-page.pdf'), pagesize=(650, 600), invariant=1)
    hybrid.setFont('Helvetica', 24)
    hybrid.drawString(80, 536, 'Q: What keeps a critical section exclusive?')
    excerpt = Image.new('RGB', (1100, 480), 'white')
    draw = ImageDraw.Draw(excerpt)
    raster_font = ImageFont.truetype(str(font_path), 40)
    hybrid_lines = [
        'Answer: A mutex allows one holder.',
        'Q: How do TCP peers signal received data?',
        'Answer: The receiver sends acknowledgments.',
        'Q: How is an interrupted download resumed?',
    ]
    for i, line in enumerate(hybrid_lines):
        draw.text((80, 70 + i * 104), line, font=raster_font, fill='black', anchor='ls')
    hybrid.beginForm('excerpt', 0, 0, 550, 240)
    hybrid.drawImage(ImageReader(excerpt), 0, 0, 550, 240)
    hybrid.endForm()
    hybrid.saveState()
    hybrid.translate(40, 250)
    hybrid.doForm('excerpt')
    hybrid.restoreState()
    # Only the last screenshot line has a pre-existing searchable layer.
    search_layer = hybrid.beginText(80, 299)
    search_layer.setFont('Helvetica', 20)
    search_layer.setTextRenderMode(3)
    search_layer.textLine(hybrid_lines[-1])
    hybrid.drawText(search_layer)
    hybrid.showPage()
    continuation = Image.new('RGB', (1300, 1200), 'white')
    ImageDraw.Draw(continuation).text(
        (160, 140), 'Answer: Resume with an HTTP range request.', font=raster_font, fill='black'
    )
    hybrid.drawImage(ImageReader(continuation), 0, 0, 650, 600)
    hybrid.save()
    illustrated = canvas.Canvas(str(destination / 'illustrated-answer.pdf'), pagesize=(650, 650), invariant=1)
    illustrated.setFont('Helvetica', 18)
    illustrated.drawString(48, 574, 'Which two silhouettes match the encoded grids?')
    illustrated.drawString(48, 535, 'Decode both grids before checking the pictorial answer.')
    for line in range(8):
        illustrated.line(112, 320 + 18 * line, 238, 320 + 18 * line)
        illustrated.line(112 + 18 * line, 320, 112 + 18 * line, 446)
    for i, values in enumerate(('2, 3, 2', '1, 5, 1', '0, 7', '2, 3, 2')):
        illustrated.drawString(286, 430 - 25 * i, values)
    illustrated.showPage()
    illustrated.setFont('Helvetica', 14)
    illustrated.drawString(48, 35, 'Illustrated practice sheet')
    illustrated.setFont('Helvetica', 18)
    illustrated.drawString(48, 574, 'Answer to the encoded grids')
    for i, y in enumerate((385, 182)):
        for line in range(8):
            illustrated.line(112, y + 18 * line, 238, y + 18 * line)
            illustrated.line(112 + 18 * line, y, 112 + 18 * line, y + 126)
        mark = Image.new('RGB', (160, 160), 'white')
        draw = ImageDraw.Draw(mark)
        if i == 0:
            draw.ellipse((12, 12, 148, 148), fill='black')
        else:
            draw.polygon([(12, 138), (80, 18), (148, 138)], fill='black')
        illustrated.drawImage(ImageReader(mark), 366, y + 19, 86, 86)
    illustrated.save()
    (destination / 'corrupt.pdf').write_bytes(b'%PDF-1.7\nThis is deliberately not a PDF object graph.\n')
    (destination / 'numbered.md').write_text('# Synthetic import fixture\n\n1. 什么是 RAII？\n答：资源获取即初始化。\n\n2. TCP 如何保证可靠传输？\n答：使用序号、确认和重传。\n', encoding='utf-8')
    return destination


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=Path(__file__).with_name('generated'))
    generate(parser.parse_args().output)
