"""Compare normalized source geometry with pixels actually rendered by PDFium."""

import hashlib
import io
import zipfile
from contextlib import closing

import pypdfium2 as pdfium
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject
from reportlab.pdfgen import canvas

from app.document_ir import normalized_polygon, pdf_lines, read_ir, version_page
from app.ocr_worker import process_job, render_scale


def fixture_pdf(rotation, size, crop):
    stream = io.BytesIO()
    c = canvas.Canvas(stream, pagesize=size)
    c.setFont("Helvetica", 18)
    c.drawString(85, 170, "HELLO")
    c.showPage()
    c.setFont("Helvetica", 15)
    c.drawString(65, 180, "WORLD")
    c.save()
    out = io.BytesIO()
    writer = PdfWriter()
    for p in PdfReader(stream).pages:
        if crop:
            p.cropbox = RectangleObject([30, 42, size[0] - 15, size[1] - 11])
        writer.add_page(p.rotate(rotation))
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize(("has_raster", "forced", "expected"), [
    (False, False, False),
    (True, False, True),
    (False, True, True),
])
def test_pdf_fallback_preserves_line_orientation_only_for_plain_native_pages(
    tmp_path, monkeypatch, has_raster, forced, expected,
):
    from reportlab.lib.utils import ImageReader

    from app import ocr_worker

    stream = io.BytesIO()
    c = canvas.Canvas(stream, pagesize=(480, 600))
    c.drawString(32, 540, "A document with enough native alphabetic text to establish a printed source.")
    if has_raster:
        c.drawImage(ImageReader(Image.new("RGB", (120, 120), "black")), 30, 210)
    c.save()
    raw = stream.getvalue()
    path = tmp_path / "page.pdf"
    path.write_bytes(raw)
    observed = []

    def recognize_image(_, *, classify_lines):
        observed.append(classify_lines)
        return "OCR result", [dict(text="OCR result", confidence=0.97)], 0.97

    monkeypatch.setattr(ocr_worker, "orient_page", lambda image: (image, 0))
    monkeypatch.setattr(ocr_worker, "reliable_text", lambda _: False)
    monkeypatch.setattr(ocr_worker, "recognize_image", recognize_image)
    with closing(pdfium.PdfDocument(raw)) as rendered:
        page, _ = ocr_worker.read_page(path, PdfReader(path), rendered, 1, 1, 1, forced=forced)
    assert page["method"] == "rapidocr-cpu" and observed == [expected]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize(("size", "crop"), [((320, 520), False), ((550, 300), True)])
def test_native_ink_is_inside_reported_region(rotation, size, crop):
    with closing(pdfium.PdfDocument(fixture_pdf(rotation, size, crop))) as doc:
        for n, expected in enumerate(["HELLO", "WORLD"]):
            page = doc[n]
            image = page.render(scale=render_scale(*page.get_size())).to_pil().convert("L")
            ink = image.point(lambda v: 255 if v < 128 else 0).getbbox()
            assert ink is not None
            lines = pdf_lines(page, image.size)
            assert [b["text"] for b in lines] == [expected]
            poly = normalized_polygon(lines[0]["box"], *image.size)
            x, y = zip(*poly)
            found = (min(x) * image.width, min(y) * image.height, max(x) * image.width, max(y) * image.height)
            assert max(abs(a - b) for a, b in zip(ink, found)) <= 2
            assert all(0 <= v <= 1 for p in poly for v in p)


@pytest.mark.parametrize("edited", [False, True])
def test_immutable_snapshots_and_cross_page_locations(admin_client, db, edited):
    raw = fixture_pdf(90, (520, 410), True)
    j = admin_client.post("/api/import", files={"file": ("original.pdf", raw, "application/pdf")}).json()[
        "id"
    ]
    process_job(j)
    old = read_ir(db, j)
    assert old["file_sha256"] == hashlib.sha256(raw).hexdigest()
    assert [(b["id"], b["page"]) for b in old["blocks"]] == [("p001-b001", 1), ("p002-b001", 2)]
    assert old["pages"][0]["pdf_rotation_deg"] == 90
    urls = [p["preview_url"] for p in old["pages"]]
    paths = [version_page(j, old["document_version"], n, db).path for n in (1, 2)]
    previews = [p.read_bytes() for p in paths]
    assert all(Image.open(io.BytesIO(blob)).format == "PNG" for blob in previews)
    if edited:
        admin_client.patch(f"/api/import/{j}", json={"corrected_text": "edited"}).raise_for_status()
    retry = admin_client.post(f"/api/import/{j}/retry", json={})
    retry.raise_for_status()
    target = retry.json()["id"]
    assert (target != j) == edited
    process_job(target)
    db.expire_all()
    new = read_ir(db, target)
    if edited:
        assert admin_client.get(f"/api/import/{j}").json()["corrected_text"] == "edited"
    assert new["document_version"] != old["document_version"]
    assert read_ir(db, j, old["document_version"]) == old
    assert [p.read_bytes() for p in paths] == previews
    for url, page in zip(urls, old["pages"]):
        assert url.endswith("/pages/" + str(page["page"]))
        assert page["preview_id"].startswith(old["document_version"])


def make_docx(xml):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return stream.getvalue()


def test_docx_paragraphs_table_and_unsafe_xml(admin_client, db):
    xml = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
    <w:p><w:r><w:t>1、什么是 RAII？</w:t></w:r></w:p>
    <w:p><w:r><w:tab/><w:t>  answer &lt;T&gt;</w:t></w:r></w:p>
    <w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    </w:body></w:document>"""
    result = admin_client.post("/api/import", files={"file": ("original.docx", make_docx(xml))})
    result.raise_for_status()
    j = result.json()["id"]
    process_job(j)
    ir = read_ir(db, j)
    assert [b["raw_text"] for b in ir["blocks"]] == ["1、什么是 RAII？", "\t  answer <T>", "A\tB"]
    assert ir["blocks"][-1]["kind"] == "table"
    from app.markdown_checks import source_of

    blocks = {b["id"]: b for b in ir["blocks"]}
    row = dict(title="RAII", question_block_ids=list(blocks)[:2], answer_block_ids=list(blocks)[2:])
    assert source_of(row, blocks)["answer"] == "A\tB"
    assert source_of(row, blocks, display=True)["answer"] == "| A | B |\n| --- | --- |"
    assert [b["paragraph"] for b in ir["blocks"]] == [1, 2, 3]
    assert all(not b["regions"] for b in ir["blocks"])
    bad = make_docx('<!DOCTYPE test [<!ENTITY x "unsafe">]>' + xml)
    assert admin_client.post("/api/import", files={"file": ("invalid.docx", bad)}).status_code == 422


def test_docx_preserves_native_heading_depth_and_literal_code(admin_client, db):
    from app.markdown_checks import check_many, join_blocks, wrap
    from app.question_extraction import text_question_sections

    xml = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
    <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>SQL</w:t></w:r></w:p>
    <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>How is a table created?</w:t></w:r></w:p>
    <w:p><w:r><w:t>A minimal example follows.</w:t></w:r></w:p>
    <w:p><w:pPr><w:pStyle w:val="HTMLPreformatted"/></w:pPr>
    <w:r><w:t>CREATE TABLE t (</w:t><w:br/><w:tab/><w:t>v INTEGER</w:t><w:br/><w:t>);</w:t></w:r></w:p>
    <w:p><w:r><w:t>The table has one column.</w:t></w:r></w:p>
    <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>(2) Indexes and constraints</w:t></w:r></w:p>
    <w:p><w:r><w:t>A unique index enforces uniqueness.</w:t></w:r></w:p>
    </w:body></w:document>"""
    result = admin_client.post("/api/import", files={"file": ("native.docx", make_docx(xml))})
    result.raise_for_status()
    jid = result.json()["id"]
    process_job(jid)
    source = read_ir(db, jid)["blocks"]
    root, first, prose, code, tail, second, last = [b["id"] for b in source]
    sections, layout = text_question_sections(source)
    assert sections == {first: {first, prose, code, tail}, second: {second, last}}
    assert layout == {root} and root not in sections
    assert source[3]["chapter_path"] == ["SQL", "How is a table created?"]
    assert source[3]["kind"] == "code"
    by_id = {b["id"]: b for b in source}
    snippet = "CREATE TABLE t (\n\tv INTEGER\n);"
    leading, trailing = "A minimal example follows.", "The table has one column."
    assert join_blocks([prose, code, tail], by_id) == f"{leading}\n{snippet}\n{trailing}"
    shown = join_blocks([prose, code, tail], by_id, True)
    assert shown == f"{leading}\n\n{wrap(snippet, 'sql')}\n\n{trailing}"
    assert check_many([dict(stem="", answer=shown)]) == [[]]


@pytest.mark.parametrize("parallel", [False, True])
def test_word_table_audit_keeps_original_answer_claims_with_proven_boundaries(
    admin_client,
    db,
    monkeypatch,
    parallel,
):
    from uuid import uuid4
    from xml.sax.saxutils import escape

    from sqlalchemy import select

    from app import ai, ai_config
    from app.ai_models import AIJob
    from app.models import Content

    c = admin_client
    ai_config.put_private(
        db,
        "ai_registry",
        dict(
            providers=[
                dict(
                    id="p",
                    name="local",
                    protocol="openai_responses",
                    base_url="http://localhost:9981",
                    credential_ref="none",
                )
            ],
            models=[dict(id="m", provider_id="p", model_id="fixture")],
            roles={"text": "m", "review": "m"},
        ),
    )
    db.commit()
    profile = c.get("/api/ai/config").json()["active_profiles"]["m"]
    trials = [
        ("Latency comparison from the two runs?", "A: The difference is 12 ms."),
        ("Storage used on the two hosts?", "A: The difference is 9 GB."),
        ("How many packets did the monitor count?", "A: The link counted 48 packets."),
        ("What upload time does this table show?", "A: Broken table."),
        ("Which storage threshold is shown?", "A: Verify the original layout."),
        ("Which execution mode has the lower latency?", "A: The direct mode is faster."),
    ]

    def p(text, level=0):
        style = f'<w:pPr><w:pStyle w:val="Heading{level}"/></w:pPr>' if level else ""
        return f"<w:p>{style}<w:r><w:t>{escape(text)}</w:t></w:r></w:p>"

    def table(index):
        merge = '<w:tcPr><w:gridSpan w:val="2"/></w:tcPr>' if index == 3 else ""
        names = [("Run", "Value"), ("Direct", "18"), ("Fallback", "30")]
        return (
            "<w:tbl>"
            + "".join(
                f"<w:tr><w:tc>{merge}{p(name)}</w:tc><w:tc>{p(value)}</w:tc></w:tr>" for name, value in names
            )
            + "</w:tbl>"
        )

    body = p("Original results", 1)
    for i, (title, answer) in enumerate(trials):
        body += p(title, 2) + table(i) + p(answer)
        if i == 2:
            body += p("A: A second possible placement.")
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>" + body + "</w:body></w:document>"
    )
    sent = c.post(
        "/api/v3/imports",
        params=dict(
            batch=str(uuid4()),
            model="m",
            profile=profile,
            reviewer="m",
            reviewer_profile=profile,
            parallel=parallel,
        ),
        files={
            "file": (
                "answers.docx",
                make_docx(xml),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    sent.raise_for_status()
    jid = sent.json()["id"]
    process_job(jid)
    document = read_ir(db, jid)
    labels = {b["raw_text"]: b["id"] for b in document["blocks"]}
    headers = {labels[title]: i for i, (title, _) in enumerate(trials)}
    published = {labels[trials[i][0]] for i in (0, 1)}
    expected_table = [["Run", "Value"], ["Direct", "18"], ["Fallback", "30"]]
    reviewed = {}

    def respond(profile, prompt, unit, **kwargs):
        if "candidates" in unit:
            verdicts = []
            for item in unit["candidates"]:
                ident = item["id"]
                i = headers[ident]
                proof = item.get("docx_table_pair")
                if i in (0, 1, 4, 5):
                    assert proof and proof["answer_start"] == item["answer"][0]
                    assert proof["tables"] == [dict(id=item["stem"][1], field="stem", rows=expected_table)]
                    assert "review_scope=source_claim" in unit["_contract"]
                else:
                    assert proof is None
                reason = (
                    "Different source block" if i == 4 else "The answer claims a different numeric result"
                )
                verdict = dict(id=ident, decision="review", reason=reason)
                if i == 5:
                    verdict.update(decision="accept", reason="Category correct", omit_tags=["Systems"])
                elif i != 4:
                    verdict["review_scope"] = "source_claim"
                reviewed[ident] = verdict
                verdicts.append(verdict)
            return dict(verdicts=verdicts), {}
        ids = unit["primary_block_ids"]
        output = []
        for title, answer in trials:
            head = labels[title]
            index = ids.index(head)
            table_id, answer_id = ids[index + 1 : index + 3]
            assert answer_id == labels[answer]
            end = labels["A: A second possible placement."] if title == trials[2][0] else answer_id
            output.append(
                dict(
                    question=head,
                    stem=[dict(start=table_id, end=table_id)],
                    answers=[dict(start=answer_id, end=end)],
                    new_category="Systems",
                    certainty="high",
                    rationale="Mock independent source mapping",
                    tags=["Mode", "Systems"] if title == trials[5][0] else [],
                )
            )
        return dict(questions=output), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    while ai.run_next():
        pass
    assert set(reviewed) == headers.keys()
    db.expire_all()
    imported = c.get(f"/api/import/{jid}").json()["result_ids"]
    actual = {db.get(Content, qid).title: qid for qid in imported}
    assert actual.keys() == {trials[i][0] for i in (0, 1, 5)}
    assert db.get(Content, actual[trials[5][0]]).tags == ["Mode"]
    for title, answer in trials[:2]:
        qid = actual[title]
        (entry,) = c.get(f"/api/answers/{qid}").json()["entries"]
        assert entry["current"]["body_md"] == answer
        assert "| Direct | 18 |\n| Fallback | 30 |" in db.get(Content, qid).body
    drafts = c.get(f"/api/v2/import/{jid}/review").json()["drafts"]
    assert {r["title"] for r in drafts} == {title for title, _ in trials[2:5]}
    assert all("audit_review" in d["auto_hold"]["reasons"] for d in drafts)
    audit = db.scalar(select(AIJob).where(AIJob.kind == "import_audit"))
    notes = []
    for i, result in enumerate(audit.results):
        assert all(v["decision"] == reviewed[v["id"]]["decision"] for v in result["verdicts"])
        view = c.get(f"/api/v3/imports/{jid}/units/{audit.id}/{i}").json()
        notes.extend(view["source_notes"])
    assert {n["id"] for n in notes} == published


@pytest.mark.ocr
def test_rotated_ocr_boxes_share_corrected_pixel_space(admin_client, db):
    from pathlib import Path

    raw = (Path(__file__).resolve().parents[2] / "tests/fixtures/generated/rotated.png").read_bytes()
    j = admin_client.post("/api/import", files={"file": ("rotated.png", raw)}).json()["id"]
    process_job(j)
    ir = read_ir(db, j)
    assert ir["pages"][0]["rotation_deg"] == 180
    image = Image.open(version_page(j, ir["document_version"], 1, db).path).convert("L")
    centers = []
    for b in ir["blocks"]:
        x, y = zip(*b["regions"][0]["polygon"])
        rect = (
            int(min(x) * image.width),
            int(min(y) * image.height),
            int(max(x) * image.width),
            int(max(y) * image.height),
        )
        assert image.crop(rect).point(lambda v: 255 if v < 100 else 0).getbbox() is not None
        centers.append(sum(y) / len(y))
    assert centers == sorted(centers)


def test_reanalysis_copy_reuses_verified_page_pixels_and_survives_backup(admin_client, db):
    from app.backup import BACKUP_DIR, create_backup, validate_backup
    from app.document_ir import fork_source
    from app.models import ImportJob

    raw = fixture_pdf(90, (520, 410), True)
    jid = admin_client.post("/api/import", files={"file": ("copy.pdf", raw, "application/pdf")}).json()["id"]
    process_job(jid)
    original = read_ir(db, jid)
    child = fork_source(db, db.get(ImportJob, jid), key="copy")
    db.commit()
    copy = read_ir(db, child.id)
    assert copy["document_version"] != original["document_version"]
    for old, new in zip(original["pages"], copy["pages"], strict=True):
        assert new["preview_id"] != old["preview_id"]
        assert new["preview_sha256"] == old["preview_sha256"]
        response = admin_client.get(new["preview_url"])
        assert hashlib.sha256(response.content).hexdigest() == old["preview_sha256"]
    assert all(
        r["preview_id"] == copy["pages"][r["page"] - 1]["preview_id"]
        for b in copy["blocks"]
        for r in b["regions"]
    )
    assert (
        admin_client.post("/api/import", files={"file": ("again.pdf", raw, "application/pdf")}).json()["id"]
        == jid
    )
    archive = BACKUP_DIR / create_backup()["filename"]
    assert validate_backup(archive.read_bytes())


def test_numeric_pdf_keeps_original_pixels_and_text_without_cross_question_leak(admin_client, db):
    from app import markdown_checks as md
    from app.formatting import allowed_images
    from app.models import ImportJob

    stream = io.BytesIO()
    c = canvas.Canvas(stream, pagesize=(480, 400))
    c.setFont("Courier", 12)
    for index, line in enumerate(
        [
            "Which group has the highest score?",
            "Group     Count     Score",
            "East      120       9.25",
            "West      130       8.50",
            "(a) Explain your choice.",
        ]
    ):
        c.drawString(40, 350 - index * 18, line)
    c.save()
    jid = admin_client.post(
        "/api/import", files={"file": ("table.pdf", stream.getvalue(), "application/pdf")}
    ).json()["id"]
    process_job(jid)
    ir = read_ir(db, jid)
    blocks = {b["id"]: b for b in ir["blocks"]}
    ids = list(blocks)
    assert len(ids) == 5
    assert [b.get("table_start") for b in blocks.values()] == [None, 2, 2, 2, None]
    aid = db.get(ImportJob, jid).options["embedded_images"][0]
    url = f"/api/files/{aid}/download"
    image = admin_client.get(url)
    assert (
        image.status_code == 200
        and Image.open(io.BytesIO(image.content)).height < ir["pages"][0]["height_px"]
    )
    crop = Image.open(io.BytesIO(image.content))
    assert crop.crop((0, 0, crop.width, 10)).getextrema() == ((255, 255),) * 3
    raw = md.join_blocks(ids, blocks)
    display = md.join_blocks(ids, blocks, display=True)
    assert url not in raw and display.count(url) == 1
    assert all(b["raw_text"] in display for b in blocks.values())
    assert not md.check_many([dict(stem=display, answer="")], allowed_images(db, jid))[0]
    partial = md.join_blocks(ids[:3], blocks, display=True)
    assert url not in partial and ("unsupported_layout", 1) in md.inspect(partial)

    # Even an authorized request must still match the saved candidate and exact crop.
    from types import SimpleNamespace

    from app.formatting import fingerprint, table_input
    from app.v2_models import ImportReview

    version = db.get(ImportJob, jid).options["document_version"]
    row = dict(
        id="test",
        title="Which group has the highest score?",
        question_block_ids=ids,
        answer_block_ids=[],
        format_job=42,
    )
    review = db.get(ImportReview, jid) or ImportReview(import_id=jid, document_version=version)
    review.drafts = [row]
    db.add(review)
    db.flush()
    job = SimpleNamespace(
        id=42,
        payload=dict(import_id=jid, candidate="test", document_version=version, fingerprint=fingerprint(row)),
    )
    unit = dict(table_crops=md.source_of(row, blocks)["table_crops"])
    assert table_input(db, job, unit)["image_jpeg"].startswith("/9j/")
    with pytest.raises(ValueError, match="invalid_crop_scope"):
        table_input(db, job, dict(table_crops=[{**unit["table_crops"][0], "attachment": aid + 1}]))
    row = {**row, "question_block_ids": ids[:3]}
    review.drafts = [row]
    with pytest.raises(ValueError, match="superseded"):
        table_input(db, job, unit)
    job.payload["fingerprint"] = fingerprint(row)
    with pytest.raises(ValueError, match="partial_table"):
        table_input(db, job, unit)
