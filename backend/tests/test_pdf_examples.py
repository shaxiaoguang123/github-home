import io
from contextlib import closing
from uuid import uuid4

import pypdfium2
import pytest
from reportlab.pdfgen import canvas
from test_dispatch import install

from app import ai
from app.document_ir import pdf_lines, read_ir
from app.ocr_worker import process_job


def example_pdf(*, strip=True, divider=True, external=False, internal_image=False):
    stream = io.BytesIO()
    c = canvas.Canvas(stream, pagesize=(600, 700))
    c.setFillColorRGB(0.96, 0.98, 1)
    c.rect(50, 430, 480, 190, fill=1, stroke=0)
    if strip:
        c.setFillColorRGB(0.27, 0.38, 0.66)
        c.rect(48, 430, 2, 190, fill=1, stroke=0)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 12)
    c.drawString(62, 604, "EXAMPLE 14.2")
    c.drawString(62, 580, "Assume the array contains exactly seven integers.")
    question = "Why is the invariant preserved?"
    if external:
        question = "Why is the invariant from the previous page preserved?"
    c.drawString(62, 557, question)
    if divider:
        c.line(62, 544, 135, 544)
    c.drawString(62, 526, "The initial prefix is empty and therefore ordered.")
    c.drawString(62, 488, "Every insertion retains the invariant for the next prefix.")
    if internal_image:
        from PIL import Image
        from reportlab.lib.utils import ImageReader

        c.drawImage(ImageReader(Image.new("RGB", (15, 15), "red")), 320, 501)
    c.drawString(
        62,
        395,
        "Figure 2: The input structure"
        if external
        else "What changes if the definition of ordering is reversed?",
    )
    c.save()
    return stream.getvalue()


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, [4, 5]),
        ({"strip": False}, None),
        ({"divider": False}, None),
        ({"internal_image": True}, None),
    ],
)
def test_worked_example_requires_actual_vector_bounds(kwargs, expected):
    with closing(pypdfium2.PdfDocument(example_pdf(**kwargs))) as doc, closing(doc[0]) as page:
        lines = pdf_lines(page, (1200, 1400))
    assert lines[0].get("worked_example") == expected
    assert len(lines) == 6


@pytest.mark.parametrize(
    ("repair", "external", "stored", "calls"),
    [(True, False, True, 2), (False, False, False, 2), (True, True, False, 1)],
)
def test_example_bounds_use_one_retry_and_hold_uncertain_ownership(
    admin_client, db, monkeypatch, repair, external, stored, calls
):
    install(db)
    c = admin_client
    profile = c.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    uploaded = c.post(
        "/api/v3/imports",
        params=dict(model="local-api2", profile=profile, batch=str(uuid4())),
        files={"file": ("examples.pdf", example_pdf(external=external), "application/pdf")},
    )
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    process_job(jid)
    (frame,) = read_ir(db, jid)["worked_examples"]
    assert frame == dict(stem=["p001-b001", "p001-b002", "p001-b003"], answer=["p001-b004", "p001-b005"])
    seen = []

    def generate(profile, prompt, unit, **kwargs):
        assert unit["worked_examples"] == [frame]
        assert "image_jpeg" not in unit
        seen.append(1)
        end = frame["answer"][-1] if external or (repair and len(seen) == 2) else frame["answer"][0]
        return {
            "questions": [
                dict(
                    question=frame["stem"][0],
                    stem=[dict(start=frame["stem"][1], end=frame["stem"][-1])],
                    answers=[dict(start=frame["answer"][0], end=end)],
                    new_category="Algorithms",
                    certainty="high",
                    rationale="The prompt concerns an invariant.",
                )
            ],
            "ignored": [dict(start="p001-b006", end="p001-b006", reason="chapter")] if external else [],
        }, {"tokens": 3}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    while ai.run_next():
        assert len(seen) <= calls
    assert len(seen) == calls
    result = c.get(f"/api/import/{jid}").json()["result_ids"]
    review = c.get(f"/api/v2/import/{jid}/review").json()
    assert ("p001-b006" in review["unassigned"]) is not external
    if stored:
        assert len(result) == 1
        assert not review["drafts"]
        assert review["unassigned"] == ["p001-b006"]
        qid = result[0]
        content = c.get(f"/api/content/{qid}").json()
        assert content["title"] == "Why is the invariant preserved?"
        assert "EXAMPLE 14.2" in content["body"]
        assert "Assume the array contains exactly seven integers." in content["body"]
        evidence = c.get(f"/api/answers/{qid}/document-sources").json()["items"][0]
        assert evidence["question_block_ids"] == frame["stem"]
        assert evidence["answer_block_ids"] == frame["answer"]
        answer = c.get(f"/api/answers/{qid}").json()["entries"][0]["current"]["body_md"]
        assert "Every insertion retains the invariant" in answer
        assert "reversed" not in answer
    else:
        assert not result
        draft = review["drafts"][0]
        if external:
            assert draft["auto_hold"]["reasons"] == ["example_external_source"]
        else:
            assert "example_boundary" in draft["auto_hold"]["reasons"]
            assert draft["gap_suggestions"][0]["block_ids"] == ["p001-b005"]
