"""Package the author-annotated SQLite FAQ as a native Word fixture."""

import argparse
import hashlib
import re
from html import unescape
from pathlib import Path
from zipfile import ZipFile

from public_faq_fixture import text_digest

HEAD = re.compile(r'<a name="(q\d+)"></a>\s*<p><b>(.*?)</b></p>', re.S)
PART = re.compile(r"<pre>(.*?)</pre>|</?(?:p|blockquote|li|ol)\b[^>]*>", re.S)


def visible(html):
    return unescape(re.sub(r"<[^>]*>", "", html))


def convert(source, output):
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE

    raw = source.read_bytes()
    body = raw.decode("utf-8").split('<p align="center"><small>', 1)[0]
    questions = list(HEAD.finditer(body))
    if [q[1] for q in questions] != [f"q{i}" for i in range(1, 30) if i != 16]:
        raise ValueError("Expected the 28 published SQLite FAQ anchors in order")

    document = Document()
    document.core_properties.title = "SQLite Frequently Asked Questions"
    code = document.styles.add_style("HTML Preformatted", WD_STYLE_TYPE.PARAGRAPH)
    code.font.name = "Courier New"
    document.add_paragraph("SQLite Frequently Asked Questions", "Title")
    cases = []
    for i, heading in enumerate(questions):
        document.add_heading(" ".join(visible(heading[2]).split()), level=1)
        stem = len(document.paragraphs)
        tail = questions[i + 1].start() if i + 1 < len(questions) else len(body)
        answer = body[heading.end() : tail]
        cursor = 0
        for part in PART.finditer(answer):
            if prose := " ".join(visible(answer[cursor : part.start()]).split()):
                document.add_paragraph(prose)
            if part[1] is not None:
                document.add_paragraph(visible(part[1]).removeprefix("\n"), code)
            cursor = part.end()
        if prose := " ".join(visible(answer[cursor:]).split()):
            document.add_paragraph(prose)
        end = len(document.paragraphs)
        if end <= stem:
            raise ValueError(f"No author answer for {heading[1]}")
        cases.append(dict(id=heading[1], stem=[stem, stem], answer=[stem + 1, end]))

    document.save(output)
    with ZipFile(output) as archive:
        word_xml = archive.read("word/document.xml")
    return {
        "url": "https://www.sqlite.org/faq.html",
        "source": "https://www.sqlite.org/faq.html",
        "license": "https://www.sqlite.org/copyright.html",
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "import_sha256": hashlib.sha256(word_xml).hexdigest(),
        "word_text_sha256": text_digest(enumerate((p.text for p in document.paragraphs), 1)),
        "first": 1,
        "last": len(document.paragraphs),
        "category": "SQLite",
        "filename": "sqlite-faq.docx",
        "excluded_lines": [1],
        "cases": cases,
    }


if __name__ == "__main__":
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(convert(args.source, args.output), indent=2))
