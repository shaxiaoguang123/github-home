"""Real document import tests; none of these tests mocks OCR output."""

import importlib.util
import io
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.ai_config import put_private
from app.ai_models import AIJob
from app.config import DATA_DIR
from app.db import engine
from app.imports import split_document
from app.models import Attachment, AttachmentReference, Content, ImportJob
from app.ocr_worker import process_job


@pytest.fixture(scope="session")
def materials(tmp_path_factory):
    script = Path(__file__).resolve().parents[2] / "tests/fixtures/make_ocr_fixtures.py"
    spec = importlib.util.spec_from_file_location("ocr_fixtures", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.generate(tmp_path_factory.mktemp("ocr-originals"))


def upload(client, materials, filename, mime="application/pdf"):
    response = client.post(
        "/api/import", files={"file": (filename, (materials / filename).read_bytes(), mime)}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def text_model(admin_client, db):
    put_private(
        db,
        "ai_registry",
        dict(
            providers=[dict(id="p", name="Test provider", protocol="openai_responses",
                            base_url="http://localhost:9183", credential_ref="none")],
            models=[dict(id="m", provider_id="p", model_id="m")],
            roles={"text": "m"},
        ),
    )
    db.commit()
    return admin_client.get("/api/ai/config").json()["active_profiles"]["m"]


@pytest.mark.parametrize(
    ("mode", "text", "pattern"),
    [
        ("heading", "# Alpha\nAnswer: One\n# Beta\nAnswer: Two", None),
        ("numbered", "1. Alpha\n答：One\n2. Beta\n答：Two", None),
        ("qa", "Q: Alpha\nA: One\nQ: Beta\nA: Two", None),
        ("regex", "START Alpha\nOne\nSTART Beta\nTwo", r"(?m)^START "),
    ],
)
def test_structural_split(mode, text, pattern):
    items = split_document(text, mode, pattern)
    assert len(items) == 2
    assert all(item["visibility"] == "private" for item in items)
    assert "Alpha" in items[0]["title"]


def test_manual_note_and_regex_validation():
    assert split_document("a\nb\nc", "note")[0]["body"] == "a\nb\nc"
    assert len(split_document("1. one\n2. two", "manual")) == 1
    with pytest.raises(ValueError, match="正则"):
        split_document("source", "regex", "[")
    with pytest.raises(ValueError, match="超时"):
        split_document("a" * 100_000 + "!", "regex", "(a+)+$")


def test_private_import_and_corrupt_upload(admin_client, materials):
    from fastapi.testclient import TestClient

    anonymous = TestClient(admin_client.app)
    assert anonymous.get("/api/import").status_code in (401, 403)
    bad = admin_client.post(
        "/api/import",
        files={"file": ("corrupt.pdf", (materials / "corrupt.pdf").read_bytes(), "application/pdf")},
    )
    assert bad.status_code == 422
    spoof = admin_client.post(
        "/api/import", files={"file": ("picture.png", b'<svg onload="alert(1)"></svg>', "image/png")}
    )
    assert spoof.status_code in (415, 422)


def test_native_pdf_to_reviewed_questions_is_idempotent(admin_client, materials, db):
    job = upload(admin_client, materials, "native.pdf")
    duplicate = upload(admin_client, materials, "native.pdf")
    assert duplicate["duplicate"] is True and duplicate["id"] == job["id"]
    process_job(job["id"])
    ready = admin_client.get(f"/api/import/{job['id']}").json()
    assert ready["status"] == "ready"
    assert ready["pages"][0]["method"] == "native-pdf"
    assert "Resource Acquisition" in ready["raw_text"]
    assert admin_client.get(ready["pages"][0]["preview_url"]).status_code == 200
    from fastapi.testclient import TestClient

    assert TestClient(admin_client.app).get(ready["pages"][0]["preview_url"]).status_code in (401, 403)
    changed = ready["corrected_text"].replace("What is RAII?", "Explain C++ RAII")
    assert admin_client.patch(f"/api/import/{job['id']}", json={"corrected_text": changed}).status_code == 200
    preview = admin_client.post(f"/api/import/{job['id']}/split", json={"mode": "numbered"}).json()
    assert len(preview["drafts"]) == 2
    assert preview["drafts"][0]["answer"].startswith("Resource Acquisition")
    assert db.scalar(select(func.count()).select_from(Content)) == 0
    confirmed = admin_client.post(f"/api/import/{job['id']}/confirm", json={"tags": ["导入测试"]})
    assert confirmed.status_code == 200, confirmed.text
    ids = confirmed.json()["result_ids"]
    assert len(ids) == 2
    again = admin_client.post(f"/api/import/{job['id']}/confirm", json={}).json()
    assert again["idempotent"] and again["result_ids"] == ids
    db.expire_all()
    rows = list(db.scalars(select(Content)))
    assert len(rows) == 2
    assert rows[0].visibility == "private"
    assert rows[0].status == "draft"
    assert rows[0].tags == ["导入测试"]
    assert db.scalar(select(func.count()).select_from(AttachmentReference)) == 2


def test_preview_edit_reorder_skip_and_atomic_rollback(admin_client, materials, db):
    job = upload(admin_client, materials, "numbered.md", "text/markdown")
    process_job(job["id"])
    preview = admin_client.post(f"/api/import/{job['id']}/split", json={"mode": "numbered"}).json()
    drafts = list(reversed(preview["drafts"]))
    drafts[0]["title"] = "Edited TCP question"
    drafts[1]["category_id"] = 999999
    assert admin_client.patch(f"/api/import/{job['id']}/drafts", json={"drafts": drafts}).status_code == 200
    assert admin_client.post(f"/api/import/{job['id']}/confirm", json={}).status_code == 422
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Content)) == 0
    assert db.get(ImportJob, job["id"]).status == "ready"
    drafts[1]["action"] = "skip"
    assert admin_client.patch(f"/api/import/{job['id']}/drafts", json={"drafts": drafts}).status_code == 200
    result = admin_client.post(f"/api/import/{job['id']}/confirm", json={}).json()
    assert len(result["result_ids"]) == 1 and result["skipped"] == 1


def test_cancel_retry_failure_and_worker_process(admin_client, materials, db):
    job = upload(admin_client, materials, "numbered.md", "text/markdown")
    assert admin_client.post(f"/api/import/{job['id']}/cancel").json()["status"] == "cancelled"
    from app.ocr_worker import _checkpoint

    assert not _checkpoint(job["id"], [{"number": 1, "text": "Completed before cancellation"}], 100, attempt=0, done=True)
    process_job(job["id"])
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "cancelled"
    assert admin_client.post(f"/api/import/{job['id']}/retry", json={}).json()["status"] == "queued"
    # Model the persistent claim left by an interrupted worker. The genuine
    # new subprocess must recover it before draining its queue.
    db.expire_all()
    interrupted = db.get(ImportJob, job["id"])
    interrupted.status = "processing"
    interrupted.progress = 35
    db.commit()
    env = {**os.environ, "WORKSPACE_DATA_DIR": str(DATA_DIR), "DATABASE_URL": str(engine.url)}
    result = subprocess.run(
        [sys.executable, "-m", "app.ocr_worker", "--once"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "ready"
    # A genuine missing-source failure is recoverable; no fake failure endpoint.
    db.expire_all()
    attachment = db.get(Attachment, job["attachment_id"])
    from app.ocr_worker import safe_source_path

    path = safe_source_path(attachment)
    raw = path.read_bytes()
    path.unlink()
    admin_client.post(f"/api/import/{job['id']}/retry", json={})
    process_job(job["id"])
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "failed"
    path.write_bytes(raw)
    admin_client.post(f"/api/import/{job['id']}/retry", json={})
    process_job(job["id"])
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "ready"


def test_damaged_pdf_retry_preserves_source_and_allows_manual_recovery(admin_client, materials):
    job = upload(admin_client, materials, "damaged-content.pdf")
    process_job(job["id"])
    failed = admin_client.get(f"/api/import/{job['id']}").json()
    assert failed["status"] == "failed" and failed["failed_pages"] == [1]
    assert failed["pages"][0]["recognition_error"] == "PdfStreamError"
    assert admin_client.get(f"/api/files/{job['attachment_id']}/download").status_code == 200
    retry = admin_client.post(f"/api/import/{job['id']}/retry", json={}).json()
    assert retry["status"] == "queued" and retry["options"]["retry_count"] == 1
    process_job(job["id"])
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "failed"
    corrected = "# Original source recovered manually\n\nCorrected content stays editable."
    assert admin_client.patch(f"/api/import/{job['id']}", json={"corrected_text": corrected}).status_code == 200
    drafts = admin_client.post(f"/api/import/{job['id']}/split", json={"mode": "note"}).json()
    assert drafts["drafts"][0]["body"] == corrected
    result = admin_client.post(f"/api/import/{job['id']}/confirm", json={"kind": "note"}).json()
    assert result["status"] == "imported" and len(result["result_ids"]) == 1
    content = admin_client.get(f"/api/content/{result['result_ids'][0]}").json()
    assert content["kind"] == "note" and content["body"] == corrected
    assert content["visibility"] == "private" and content["attachment_ids"] == [job["attachment_id"]]


def test_corrupt_middle_page_preserves_neighbors_and_blocks_analysis_across_gap(
    admin_client, materials, db, text_model,
):
    c = admin_client
    jid = upload(c, materials, "failed-middle.pdf")["id"]
    process_job(jid)
    path = f"/api/import/{jid}"
    before = c.get(path).json()
    assert before["status"] == "ready" and before["failed_pages"] == [2]
    first, failed, last = before["pages"]
    assert "RAII" in first["text"] and "mutex" in last["text"]
    assert failed["recognition_error"] == "PdfStreamError" and not failed["text"]
    assert c.get(failed["preview_url"]).status_code == 200
    ir = c.get(path + "/ir").json()
    assert [page["page"] for page in ir["pages"] if page.get("recognition_failed")] == [2]
    assert {b["page"] for b in ir["blocks"]} == {1, 3}

    issues = c.get("/api/v3/imports/issues").json()
    assert next(g for g in issues if g["code"] == "recognition_failed")["items"] == [
        {"file": jid, "page": 2}
    ]
    analyze = f"/api/v2/import/{jid}/analyze"
    assert c.post(analyze, json={}).status_code == 409
    c.post(analyze, json={"first_page": 3, "last_page": 3}).raise_for_status()
    extract = db.scalar(select(AIJob))
    assert all(block.startswith("p003-") for u in extract.units for block in u["primary_block_ids"])
    recovered = c.post(path + "/retry", json={})
    recovered.raise_for_status()
    child = recovered.json()
    assert child["id"] != jid and child["options"]["force_pages"] == [2]
    process_job(child["id"])
    after = c.get(f"/api/import/{child['id']}").json()
    assert after["failed_pages"] == [2]
    assert [p["text"] for p in after["pages"]] == [p["text"] for p in before["pages"]]
    assert [p["preview_sha256"] for p in after["pages"]] == [p["preview_sha256"] for p in before["pages"]]
    assert c.get(path + "/ir").json() == ir
    db.expire_all()
    assert db.get(AIJob, extract.id).status == "queued"


@pytest.mark.ocr
def test_ocr_restart_and_batch_retry_resume_only_failed_page(admin_client, materials, db, monkeypatch, text_model):
    from cv2 import error as CvError
    from pypdf import PdfReader, PdfWriter

    from app import ocr_worker

    c = admin_client
    merged = PdfWriter()
    for p in PdfReader(materials / "multi-page.pdf").pages:
        merged.add_page(p)
    merged.add_page(PdfReader(materials / "native.pdf").pages[0])
    source = io.BytesIO()
    merged.write(source)
    batch = str(uuid4())
    uploaded = c.post(
        "/api/v3/imports",
        params=dict(batch=batch, model="m", profile=text_model),
        files={"file": ("restart.pdf", source.getvalue(), "application/pdf")},
    )
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    path = f"/api/import/{jid}"

    def fail_page(_image):
        raise CvError("Test-only page decoder interruption")

    checkpoint = ocr_worker._checkpoint

    def exit_after_second(*args, **kwargs):
        accepted = checkpoint(*args, **kwargs)
        if len(args[1]) == 2:
            raise SystemExit(17)
        return accepted

    with monkeypatch.context() as fault:
        fault.setattr(ocr_worker, "orient_page", fail_page)
        fault.setattr(ocr_worker, "_checkpoint", exit_after_second)
        with pytest.raises(SystemExit, match="17"):
            process_job(jid)
    partial = c.get(path).json()
    assert partial["status"] == "processing" and partial["failed_pages"] == [2]
    restarted = subprocess.run(
        [sys.executable, "-m", "app.ocr_worker", "--once"],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "WORKSPACE_DATA_DIR": str(DATA_DIR), "DATABASE_URL": str(engine.url)},
        capture_output=True, text=True, timeout=40, check=False,
    )
    assert restarted.returncode == 0, restarted.stderr
    complete = c.get(path).json()
    assert complete["pages"][:2] == partial["pages"]
    assert complete["status"] == "ready" and complete["failed_pages"] == [2]
    assert "RAII" in complete["pages"][2]["text"]
    assert complete["options"]["automatic_request"]["model"] == "m"
    assert db.scalar(select(AIJob)) is None
    key = f"batch:{batch}"
    control = "/api/v3/imports/control"
    preview = c.get(control + "/preview", params={"key": key}).json()
    assert (preview["saved_pages"], preview["retry_pages"], preview["protected_pages"]) == (2, 1, 0)
    cmd = dict(key=key, action="retry_failed", expected_revision=preview["revision"],
               preview_hash=preview["preview_hash"], idempotency_key=str(uuid4()))
    first = c.post(control, json=cmd)
    first.raise_for_status()
    assert c.post(control, json=cmd).json() == first.json()
    queued = c.get(path).json()
    assert queued["status"] == "queued" and queued["options"]["force_pages"] == [2]
    assert queued["options"]["retry_count"] == 1
    called = []
    read = ocr_worker.read_page

    def trace(source, pdf, renderer, number, *args, **kwargs):
        called.append(number)
        return read(source, pdf, renderer, number, *args, **kwargs)

    monkeypatch.setattr(ocr_worker, "read_page", trace)
    process_job(jid)
    after = c.get(path).json()
    assert called == [2] and after["failed_pages"] == []
    assert after["pages"][0] == complete["pages"][0] and after["pages"][2] == complete["pages"][2]
    assert "TCP" in after["pages"][1]["text"]
    assert after["options"]["document_version"] != complete["options"]["document_version"]
    assert c.post(
        path + "/retry", json={"failed_version": complete["options"]["document_version"]},
    ).status_code == 409
    db.expire_all()
    run, = db.scalars(select(AIJob)).all()
    assert run.status == "queued" and run.payload["request"]["automatic"]


def test_technical_language_titles_are_not_false_duplicates(admin_client):
    existing = admin_client.post("/api/content", json={"kind": "question", "title": "C 基础", "answer": "Original C answer"})
    assert existing.status_code == 201
    raw = "1. C++ 基础\n答：对象生命周期。\n\n2. C# 基础\n答：托管运行时。".encode()
    uploaded = admin_client.post("/api/import", files={"file": ("languages-original.txt", raw, "text/plain")})
    job = uploaded.json()
    process_job(job["id"])
    preview = admin_client.post(f"/api/import/{job['id']}/split", json={"mode": "numbered"}).json()
    assert all(draft["duplicate_id"] is None for draft in preview["drafts"])
    confirmed = admin_client.post(f"/api/import/{job['id']}/confirm", json={}).json()
    assert len(confirmed["result_ids"]) == 2 and confirmed["skipped"] == 0
    assert existing.json()["id"] not in confirmed["result_ids"]
    cpp_id = confirmed["result_ids"][0]
    replacement = admin_client.post("/api/import", files={
        "file": ("cpp-update-original.txt", "1. C++ 基础\n答：经过校对的新答案。".encode(), "text/plain"),
    }).json()
    process_job(replacement["id"])
    preview = admin_client.post(f"/api/import/{replacement['id']}/split", json={"mode": "numbered"}).json()
    assert preview["drafts"][0]["duplicate_id"] == cpp_id
    preview["drafts"][0]["action"] = "update"
    assert admin_client.patch(f"/api/import/{replacement['id']}/drafts", json={"drafts": preview["drafts"]}).status_code == 200
    updated = admin_client.post(f"/api/import/{replacement['id']}/confirm", json={}).json()
    assert updated["result_ids"] == [cpp_id]
    content = admin_client.get(f"/api/content/{cpp_id}").json()
    assert content["answer"] == "经过校对的新答案。"
    assert set(content["attachment_ids"]) == {job["attachment_id"], replacement["attachment_id"]}
    assert admin_client.get("/api/content?kind=question").json()["total"] == 3


@pytest.mark.ocr
@pytest.mark.parametrize(
    ("filename", "mime", "expected", "pages"),
    [
        ("mixed-questions.png", "image/png", "TCP", 1),
        ("mixed-questions.webp", "image/webp", "TCP", 1),
        ("chinese.png", "image/png", "虚拟内存", 1),
        ("scan.pdf", "application/pdf", "TCP", 1),
        ("multi-page.pdf", "application/pdf", "mutual exclusion", 2),
        ("low-quality.jpg", "image/jpeg", "TCP", 1),
        ("rotated.png", "image/png", "TCP", 1),
    ],
)
def test_actual_cpu_ocr(admin_client, materials, filename, mime, expected, pages):
    job = upload(admin_client, materials, filename, mime)
    process_job(job["id"])
    result = admin_client.get(f"/api/import/{job['id']}").json()
    assert result["status"] == "ready", result["error"]
    assert expected in result["raw_text"]
    assert len(result["pages"]) == pages
    scanned = [p for p in result["pages"] if p["method"] == "rapidocr-cpu"]
    assert scanned and all(p["blocks"] for p in scanned)
    assert all(0 <= b["confidence"] <= 1 and len(b["box"]) == 4 for p in scanned for b in p["blocks"])
    if filename == "rotated.png":
        assert result["pages"][0]["rotation"] == 180
        assert result["raw_text"].startswith("1.")


@pytest.mark.ocr
def test_hybrid_page_keeps_raster_and_searchable_lines_in_source_order(admin_client, materials):
    job = upload(admin_client, materials, "hybrid-page.pdf")
    job_id = job["id"]
    process_job(job_id)
    ready = admin_client.get(f"/api/import/{job_id}").json()
    assert ready["status"] == "ready", ready["error"]
    assert [page["method"] for page in ready["pages"]] == ["hybrid-pdf", "rapidocr-cpu"]
    response = admin_client.get(f"/api/import/{job_id}/ir")
    assert response.status_code == 200
    document = response.json()
    expected = [
        ("Q: What keeps a critical section exclusive?", 1, "native-pdf"),
        ("Answer: A mutex allows one holder.", 1, "rapidocr-cpu"),
        ("Q: How do TCP peers signal received data?", 1, "rapidocr-cpu"),
        ("Answer: The receiver sends acknowledgments.", 1, "rapidocr-cpu"),
        ("Q: How is an interrupted download resumed?", 1, "native-pdf"),
        ("Answer: Resume with an HTTP range request.", 2, "rapidocr-cpu"),
    ]

    def without_punctuation(s):
        return re.sub(r"[\W_]+", "", s).casefold()

    assert [
        (without_punctuation(b["raw_text"]), b["page"], b["extraction_method"])
        for b in document["blocks"]
    ] == [(without_punctuation(raw), page, method) for raw, page, method in expected]
    assert all(b["geometry_status"] == "located" for b in document["blocks"])
    assert admin_client.get(document["pages"][0]["preview_url"]).status_code == 200
    assert admin_client.post(f"/api/import/{job_id}/retry", json={"pages": [2]}).status_code == 200
    process_job(job_id)
    assert admin_client.get(f"/api/import/{job_id}").json()["pages"][0] == ready["pages"][0]


@pytest.mark.ocr
def test_illustrated_answer_keeps_private_original_graphics(admin_client, materials, db, monkeypatch):
    from fastapi.testclient import TestClient
    from test_dispatch import install

    from app import ai
    from app.answer_models import AnswerRevision
    from app.question_extraction import assigned
    from app.v2_models import QuestionDocumentSource

    install(db)
    client = admin_client
    profile = client.get("/api/ai/config").json()["active_profiles"]["local-api2"]
    uploaded = client.post(
        "/api/v3/imports",
        params=dict(model="local-api2", profile=profile, batch=str(uuid4())),
        files={"file": ("figures.pdf", (materials / "illustrated-answer.pdf").read_bytes(), "application/pdf")},
    )
    uploaded.raise_for_status()
    job = uploaded.json()["id"]
    process_job(job)
    document = client.get(f"/api/import/{job}/ir").json()
    page = document["pages"][1]
    (stem_grid,) = [b for b in document["blocks"] if b["page"] == 1 and b["kind"] == "image"]
    first_row = next(b for b in document["blocks"] if b["raw_text"].startswith("2, 3, 2"))
    assert stem_grid["order"] + 1 == first_row["order"]
    last_stem = [b["id"] for b in document["blocks"] if b["page"] == 1][-1]
    graphics = [b for b in document["blocks"] if b["page"] == 2 and b["kind"] == "image"]
    assert len(graphics) == 2
    ids = [b["id"] for b in graphics]
    caption = next(b for b in document["blocks"] if b["raw_text"].startswith("Answer to"))
    assert caption["order"] < graphics[0]["order"] < graphics[1]["order"]
    preview = Image.open(io.BytesIO(client.get(page["preview_url"]).content)).convert("RGB")
    anonymous = TestClient(client.app)
    for b in graphics:
        url = b["raw_text"].split("](", 1)[1][:-1]
        assert anonymous.get(url).status_code == 404
        crop = Image.open(io.BytesIO(client.get(url).content)).convert("RGB")
        polygon = b["regions"][0]["polygon"]
        left, top = polygon[0]
        right, bottom = polygon[2]
        assert left < 0.2 and right > 0.65
        expected = preview.crop(
            (round(left * preview.width), round(top * preview.height),
             round(right * preview.width), round(bottom * preview.height))
        )
        assert crop.size == expected.size and crop.tobytes() == expected.tobytes()

    def generate(profile, prompt, unit, **kwargs):
        assert profile["provider"]["id"] == "local-api2"
        assert set(unit["source_image_ids"]) == {stem_grid["id"], *ids}
        assert "image_jpeg" not in unit
        ignored_image = dict(start=ids[0], end=ids[-1], reason="chapter")
        assert set(ids) <= set(assigned(unit, {"questions": [], "ignored": [ignored_image]})[2])
        return {
            "questions": [
                dict(
                    question="p001-b001",
                    stem=[dict(start="p001-b002", end=last_stem)],
                    answers=[dict(start=ids[0], end=ids[-1])],
                    new_category="Encodings",
                    certainty="high",
                    rationale="The two decoded pictures answer the encoding exercise.",
                ),
            ],
            "ignored": [
                dict(start=b["id"], end=b["id"], reason="chapter")
                for b in document["blocks"]
                if b["page"] == 2 and b["id"] not in ids
            ],
        }, {"tokens": 4}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    assert ai.run_next()
    db.expire_all()
    link = db.scalar(select(QuestionDocumentSource).where(QuestionDocumentSource.import_id == job))
    assert link is not None and link.answer_block_ids == ids
    assert link.question_block_ids[-1] == last_stem
    assert stem_grid["id"] in link.question_block_ids
    assert stem_grid["raw_text"] in db.get(Content, link.question_id).body
    answer = db.scalar(select(AnswerRevision))
    assert answer.body_md == "\n\n".join(b["raw_text"] for b in graphics)
    export = client.get(f"/api/v3/questions/{link.question_id}/export")
    export.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
        (name,) = [n for n in archive.namelist() if n.endswith(".md")]
        markdown = archive.read(name).decode()
        assets = re.findall(r"\((assets/\d+\.png)\)", markdown)
        assert len(assets) == 3
        assert set(assets) == {n for n in archive.namelist() if n.startswith("assets/")}
    fork = client.post(f"/api/import/{job}/retry", json={"pages": [2]})
    fork.raise_for_status()
    copied = fork.json()["id"]
    assert copied != job
    process_job(copied)
    new_document = client.get(f"/api/import/{copied}/ir").json()
    retained = [b for b in new_document["blocks"] if b["page"] == 2 and b["kind"] == "image"]
    assert [(b["raw_text"], b["regions"][0]["polygon"]) for b in retained] == [
        (b["raw_text"], b["regions"][0]["polygon"]) for b in graphics
    ]


@pytest.mark.ocr
def test_reocr_selected_page_preserves_native_page(admin_client, materials):
    job = upload(admin_client, materials, "multi-page.pdf")
    process_job(job["id"])
    before = admin_client.get(f"/api/import/{job['id']}").json()
    assert before["pages"][0]["method"] == "native-pdf"
    response = admin_client.post(f"/api/import/{job['id']}/retry", json={"pages": [2]})
    assert response.status_code == 200
    process_job(job["id"])
    after = admin_client.get(f"/api/import/{job['id']}").json()
    assert after["pages"][0] == before["pages"][0]
    assert after["pages"][1]["method"] == "rapidocr-cpu"
    selected = admin_client.post(f"/api/import/{job['id']}/split", json={
        "mode": "manual", "text": "Selected original question\nAnswer: Selected original answer", "source_page": 2,
    })
    assert selected.status_code == 200 and selected.json()["drafts"][0]["source_page"] == 2
    assert admin_client.post(f"/api/import/{job['id']}/split", json={
        "mode": "manual", "text": "Selected original question", "source_page": 3,
    }).status_code == 422


@pytest.mark.ocr
def test_retry_confirmed_pdf_page_forks_and_carries_other_preview(admin_client, materials):
    c = admin_client
    original = upload(c, materials, "multi-page.pdf")["id"]
    process_job(original)
    base = f"/api/import/{original}"
    before = c.get(base).json()
    first_page = before["pages"][0]
    assert first_page["method"] == "native-pdf"
    c.post(base + "/split", json={"mode": "manual", "text": "Keep this document"}).raise_for_status()
    c.post(base + "/confirm", json={}).raise_for_status()
    child = c.post(base + "/retry", json={"pages": [2]}).json()["id"]
    assert child != original
    assert c.post(base + "/retry", json={"pages": [1]}).status_code == 409
    process_job(child)
    after = c.get(f"/api/import/{child}").json()
    assert after["status"] == "ready"
    copied, replaced = after["pages"]
    assert replaced["method"] == "rapidocr-cpu"
    assert copied == {**first_page, "preview_url": f"/api/import/{child}/pages/1"}
    assert c.get(copied["preview_url"]).content == c.get(first_page["preview_url"]).content
    assert c.get(base).json()["pages"] == before["pages"]
