"""Real document import tests; none of these tests mocks OCR output."""

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import func, select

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
    assert failed["status"] == "failed" and failed["pages"] == []
    assert "PdfStreamError" in failed["error"]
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
