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
from app.imports import _normalized, split_document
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


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("What happens when x == 0?", "What happens when x != 0?"),
        ("Compare a - b", "Compare a + b"),
        ("Explain a <= b", "Explain a < b"),
        ("What does user_id mean?", "What does userid mean?"),
        ("Compare version 3.11", "Compare version 311"),
        ("What does f(a,b) return?", "What does f(ab) return?"),
        ("How does x² grow?", "How does x2 grow?"),
        ("What is n!", "What is n?"),
        ("Explain i++", "Explain i + +"),
        ("Why use return x?", "Why use returnx?"),
    ],
)
def test_duplicate_key_preserves_technical_meaning(first, second):
    assert _normalized(first) != _normalized(second)
    assert _normalized("1. C++ 基础？") == _normalized("C++ 基础")


def test_stale_duplicate_match_cannot_silently_skip_a_different_question(admin_client, db):
    old = admin_client.post(
        "/api/content", json={"kind": "question", "title": "What happens when x == 0?", "answer": "Original"}
    ).json()
    uploaded = admin_client.post("/api/import", files={
        "file": (
            "comparison.txt",
            b"1. How do we record a value?\nAnswer: Save it.\n\n"
            b"2. What happens when x != 0?\nAnswer: Different condition.",
            "text/plain",
        )
    }).json()
    jid = uploaded["id"]
    process_job(jid)
    preview = admin_client.post(f"/api/import/{jid}/split", json={"mode": "numbered"}).json()
    assert all(d["duplicate_id"] is None for d in preview["drafts"])

    # A draft saved before the matching rule changed can still contain the old suggestion.
    job = db.get(ImportJob, jid, populate_existing=True)
    job.drafts = [job.drafts[0], {**job.drafts[1], "duplicate_id": old["id"]}]
    db.commit()
    assert admin_client.post(f"/api/import/{jid}/confirm", json={}).status_code == 409
    assert db.scalar(select(func.count(Content.id))) == 1
    assert admin_client.get(f"/api/content/{old['id']}").json()["answer"] == "Original"
    job = db.get(ImportJob, jid, populate_existing=True)
    job.drafts = [job.drafts[0], {**job.drafts[1], "action": "update"}]
    db.commit()
    assert admin_client.post(f"/api/import/{jid}/confirm", json={}).status_code == 409
    assert db.scalar(select(func.count(Content.id))) == 1
    assert admin_client.get(f"/api/content/{old['id']}").json()["answer"] == "Original"
    fresh = [{**draft, "duplicate_id": None} for draft in preview["drafts"]]
    assert admin_client.patch(f"/api/import/{jid}/drafts", json={"drafts": fresh}).status_code == 200
    confirmed = admin_client.post(f"/api/import/{jid}/confirm", json={}).json()
    assert confirmed["skipped"] == 0 and len(confirmed["result_ids"]) == 2
    assert admin_client.get(f"/api/content/{confirmed['result_ids'][1]}").json()["title"] == fresh[1]["title"]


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


@pytest.mark.parametrize("color", [(255, 255, 255), (0, 0, 0), (21, 34, 55)])
def test_uniform_images_keep_preview_without_loading_ocr(admin_client, monkeypatch, color):
    from app import ocr_worker

    source = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(source, format="PNG")
    response = admin_client.post("/api/import", files={"file": ("solid.png", source.getvalue(), "image/png")})
    response.raise_for_status()

    def unexpected_ocr():
        raise AssertionError("uniform image must not load OCR")

    monkeypatch.setattr(ocr_worker, "get_ocr", unexpected_ocr)
    jid = response.json()["id"]
    process_job(jid)
    result = admin_client.get(f"/api/import/{jid}").json()
    assert result["status"] == "ready" and "未识别到文字" in result["error"]
    (page,) = result["pages"]
    assert page["method"] == "blank-page" and not page["blocks"]
    preview = admin_client.get(page["preview_url"])
    assert preview.status_code == 200
    assert Image.open(io.BytesIO(preview.content)).convert("RGB").getpixel((0, 0)) == color
    assert admin_client.get(f"/api/import/{jid}/ir").json()["blocks"] == []


def test_a_single_changed_pixel_still_uses_the_ocr_path(tmp_path, monkeypatch):
    from app import ocr_worker

    image = Image.new("RGB", (40, 40), "white")
    image.putpixel((20, 20), (254, 255, 255))
    path = tmp_path / "not-uniform.png"
    image.save(path)
    calls = []
    monkeypatch.setattr(ocr_worker, "orient_page", lambda img: (img, 0))
    monkeypatch.setattr(ocr_worker, "recognize_image", lambda *_a, **_kw: (calls.append(True) or "", [], None))
    page, _ = ocr_worker.read_page(path, None, None, 1, 1, 1)
    assert calls == [True] and page["method"] == "rapidocr-cpu"


def test_uniform_forced_retry_retains_previous_image_blocks(tmp_path, monkeypatch):
    from app import ocr_worker

    path = tmp_path / "solid.png"
    Image.new("RGB", (40, 40), "white").save(path)
    prior = {"width": 40, "height": 40, "rotation": 0, "blocks": [{
        "kind": "image", "text": "![source](/private-image)",
        "box": [[2, 3], [8, 3], [8, 9], [2, 9]],
    }]}

    def unexpected_ocr():
        raise AssertionError("uniform image must not load OCR")

    monkeypatch.setattr(ocr_worker, "get_ocr", unexpected_ocr)
    page, _ = ocr_worker.read_page(path, None, None, 1, 1, 1, forced=True, previous=prior)
    assert page["method"] == "blank-page" and page["blocks"] == prior["blocks"]


def test_blank_pdf_pages_keep_numbering_and_neighboring_source(admin_client, materials, monkeypatch):
    from pypdf import PdfReader, PdfWriter

    from app import ocr_worker

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_page(PdfReader(materials / "native.pdf").pages[0])
    writer.add_blank_page(width=612, height=792)
    data = io.BytesIO()
    writer.write(data)
    response = admin_client.post(
        "/api/import", files={"file": ("mixed-blank.pdf", data.getvalue(), "application/pdf")}
    )
    response.raise_for_status()

    def unexpected_ocr():
        raise AssertionError("blank or native text pages must not load OCR")

    monkeypatch.setattr(ocr_worker, "get_ocr", unexpected_ocr)
    jid = response.json()["id"]
    process_job(jid)
    result = admin_client.get(f"/api/import/{jid}").json()
    assert result["status"] == "ready" and not result["failed_pages"]
    assert [p["method"] for p in result["pages"]] == ["blank-page", "native-pdf", "blank-page"]
    assert "RAII" in result["pages"][1]["text"]
    assert all(admin_client.get(p["preview_url"]).status_code == 200 for p in result["pages"])
    ir = admin_client.get(f"/api/import/{jid}/ir").json()
    assert [p["page"] for p in ir["pages"]] == [1, 2, 3]
    assert ir["blocks"] and all(b["page"] == 2 for b in ir["blocks"])


@pytest.mark.parametrize("start_fails", [False, True])
def test_ocr_worker_child_crash_is_recoverable(admin_client, materials, monkeypatch, start_fails):
    from types import SimpleNamespace

    from app import ocr_worker

    job = upload(admin_client, materials, "numbered.md", "text/markdown")
    def run(*args, **kwargs):
        if start_fails:
            raise OSError("Unable to start worker")
        return SimpleNamespace(wait=lambda timeout: 137)

    monkeypatch.setattr(ocr_worker.subprocess, "Popen", run)
    ocr_worker.run_worker(once=True)
    failed = admin_client.get(f"/api/import/{job['id']}").json()
    assert failed["status"] == "failed"
    assert "进程异常退出" in failed["error"]
    assert admin_client.post(f"/api/import/{job['id']}/retry", json={}).json()["status"] == "queued"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group shutdown")
def test_ocr_shutdown_escalates_for_the_whole_process_group(monkeypatch):
    from app import ocr_worker

    class Worker:
        pid = 123456

        def __init__(self):
            self.terminated = False
            self.waits = 0

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout):
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired("worker", timeout)
            return -9

    worker = Worker()
    killed = []
    monkeypatch.setattr(ocr_worker, "_process", worker)
    monkeypatch.setattr(ocr_worker.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    ocr_worker.stop_worker()
    assert worker.terminated and worker.waits == 2
    assert killed == [(worker.pid, 9)]
    assert ocr_worker._process is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group shutdown")
@pytest.mark.ocr
def test_ocr_shutdown_reaps_active_child_and_resumes(admin_client, materials):
    import time

    job = upload(admin_client, materials, "chinese.png", "image/png")
    env = {**os.environ, "WORKSPACE_DATA_DIR": str(DATA_DIR), "DATABASE_URL": str(engine.url)}
    worker = subprocess.Popen(
        [sys.executable, "-m", "app.ocr_worker", "--once"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    child = None
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and worker.poll() is None:
            found = subprocess.run(["pgrep", "-P", str(worker.pid)], capture_output=True, text=True, check=False)
            if found.stdout.strip():
                child = int(found.stdout.split()[0])
                break
            time.sleep(0.05)
        assert child is not None
        worker.terminate()
        assert worker.wait(timeout=10) == 0
        with pytest.raises(ProcessLookupError):
            os.kill(child, 0)
        assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "queued"
    finally:
        if worker.poll() is None:
            os.killpg(worker.pid, 9)
            worker.wait(timeout=5)
    restarted = subprocess.run(
        [sys.executable, "-m", "app.ocr_worker", "--once"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert restarted.returncode == 0, restarted.stderr
    ready = admin_client.get(f"/api/import/{job['id']}").json()
    assert ready["status"] == "ready" and "虚拟内存" in ready["raw_text"]


def test_ocr_worker_waits_for_departing_owner(admin_client, materials):
    import time

    from filelock import FileLock

    job = upload(admin_client, materials, "numbered.md", "text/markdown")
    env = {**os.environ, "WORKSPACE_DATA_DIR": str(DATA_DIR), "DATABASE_URL": str(engine.url)}
    with FileLock(DATA_DIR / ".ocr-worker.lock"):
        worker = subprocess.Popen(
            [sys.executable, "-m", "app.ocr_worker", "--once"],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(6.5)
        assert worker.poll() is None
    assert worker.wait(timeout=20) == 0
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "ready"


def test_ocr_worker_escalates_if_child_ignores_shutdown(admin_client, materials, monkeypatch):
    import signal

    from app import ocr_worker

    job = upload(admin_client, materials, "numbered.md", "text/markdown")
    handlers = {}
    monkeypatch.setattr(ocr_worker, "_stopping", False)
    monkeypatch.setattr(ocr_worker.signal, "signal", lambda name, handler: handlers.update({name: handler}))

    class Child:
        terminated = False
        killed = False
        waits = 0

        def poll(self):
            return -9 if self.killed else None

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

        def wait(self, timeout):
            self.waits += 1
            if self.waits == 1:
                handlers[signal.SIGTERM](signal.SIGTERM, None)
            if not self.killed:
                raise subprocess.TimeoutExpired("child", timeout)
            return -9

    child = Child()
    monkeypatch.setattr(ocr_worker.subprocess, "Popen", lambda *args, **kwargs: child)
    ocr_worker.run_worker(once=True)
    assert child.terminated and child.killed and child.waits == 4
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "queued"


def test_ocr_worker_stops_waiting_when_parent_disappears(admin_client, materials, monkeypatch):
    from filelock import FileLock

    from app import ocr_worker

    job = upload(admin_client, materials, "numbered.md", "text/markdown")
    parents = iter([12345, 1])
    monkeypatch.setattr(ocr_worker.os, "getppid", lambda: next(parents))
    monkeypatch.setattr(ocr_worker.signal, "signal", lambda *args: None)
    with FileLock(DATA_DIR / ".ocr-worker.lock"):
        ocr_worker.run_worker(once=True, parent_pid=12345)
    assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "queued"


@pytest.mark.skipif(os.name != "posix", reason="POSIX parent and child process check")
@pytest.mark.ocr
def test_ocr_exits_after_parent_disappears_and_resumes(admin_client, materials):
    import signal
    import time

    job = upload(admin_client, materials, "chinese.png", "image/png")
    env = {**os.environ, "WORKSPACE_DATA_DIR": str(DATA_DIR), "DATABASE_URL": str(engine.url)}
    wrapper = (
        "import os, subprocess, sys, time; "
        "worker=subprocess.Popen([sys.executable, '-m', 'app.ocr_worker', '--parent-pid', str(os.getpid())], "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True); "
        "print(worker.pid, flush=True); time.sleep(30)"
    )
    parent = subprocess.Popen(
        [sys.executable, "-c", wrapper],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert parent.stdout is not None
    worker_id = int(parent.stdout.readline())
    child_id = None
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            found = subprocess.run(["pgrep", "-P", str(worker_id)], capture_output=True, text=True, check=False)
            if found.stdout.strip():
                child_id = int(found.stdout.split()[0])
                break
            time.sleep(0.05)
        assert child_id is not None
        # Freeze only this test's child so a fast OCR completion cannot win the crash race.
        assert os.getpgid(child_id) == worker_id
        os.kill(child_id, signal.SIGSTOP)
        assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "processing"
        parent.kill()
        parent.wait(timeout=5)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = subprocess.run(
                ["ps", "-o", "stat=", "-p", str(worker_id)], capture_output=True, text=True, check=False
            ).stdout.strip()
            if not status or status.startswith("Z"):
                break
            time.sleep(0.1)
        assert not status or status.startswith("Z")
        with pytest.raises(ProcessLookupError):
            os.kill(child_id, 0)
        assert admin_client.get(f"/api/import/{job['id']}").json()["status"] == "queued"
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=5)
        try:
            os.killpg(worker_id, 9)
        except ProcessLookupError:
            pass
        parent.stdout.close()
    restarted = subprocess.run(
        [sys.executable, "-m", "app.ocr_worker", "--once"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert restarted.returncode == 0, restarted.stderr
    ready = admin_client.get(f"/api/import/{job['id']}").json()
    assert ready["status"] == "ready" and "虚拟内存" in ready["raw_text"]


@pytest.mark.ocr
def test_ocr_worker_processes_two_images_and_releases_children(admin_client, materials):
    import signal

    jobs = [
        upload(admin_client, materials, "mixed-questions.png", "image/png"),
        upload(admin_client, materials, "chinese.png", "image/png"),
    ]
    env = {**os.environ, "WORKSPACE_DATA_DIR": str(DATA_DIR), "DATABASE_URL": str(engine.url)}
    worker = subprocess.Popen(
        [sys.executable, "-m", "app.ocr_worker", "--once"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=os.name == "posix",
    )
    try:
        _, error = worker.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(worker.pid, signal.SIGKILL)
        else:
            worker.kill()
        worker.communicate()
        raise
    assert worker.returncode == 0, error
    if os.name == "posix":
        with pytest.raises(ProcessLookupError):
            os.killpg(worker.pid, 0)
    for job, expected in zip(jobs, ("TCP", "虚拟内存"), strict=True):
        data = admin_client.get(f"/api/import/{job['id']}").json()
        assert data["status"] == "ready", data["error"]
        assert expected in data["raw_text"]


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


def test_ocr_replay_scope_closes_cross_page_claims_and_missing_ranges():
    from app.ocr_replay import affected_range

    ir = {"pages": [{}] * 8, "blocks": [{"page": i, "id": f"b{i}"} for i in (1, 2, 4, 5, 6, 7, 8)]}
    claims = [(31, ["b4", "b6"]), (95, ["b8"])]
    assert affected_range(ir, 3, {3}, [["b6", "b7"]], claims) == (2, 7, [31])


def test_labeled_pdf_import_reviews_and_stores_verbatim_shared_instructions(
    admin_client, db, monkeypatch, text_model,
):
    from reportlab.pdfgen.canvas import Canvas

    from app import ai

    pdf = io.BytesIO()
    doc = Canvas(pdf, pagesize=(650, 640), invariant=True)
    options = ["1. Binary tree", "2. Linked list", "3. Sorted array"]
    rubric = "Select a structure with the lowest time cost for each workload."
    for i, line in enumerate([
        "Problem 1. Data structures (2 parts)",
        rubric,
        "(a) How should you implement a queue",
        "with constant-time removal?",
        *options,
        "Solution: Linked list with access to both ends.",
        "(b) Which structure permits indexed access to a sorted set?",
        *options,
        "Solution: Sorted array supports direct indexing.",
    ]):
        doc.drawString(34, 594 - 32 * i, line)
    doc.save()
    c = admin_client
    launch = c.post(
        "/api/v3/imports",
        params=dict(batch=str(uuid4()), model="m", profile=text_model, reviewer="m", reviewer_profile=text_model),
        files={"file": ("structures.pdf", pdf.getvalue(), "application/pdf")},
    )
    launch.raise_for_status()
    jid = launch.json()["id"]
    process_job(jid)
    stages = []

    def provider(_profile, prompt, unit, **_kwargs):
        stages.append(prompt["group"])
        if "candidates" in unit:
            assert prompt["audit_protocol"] == 2
            for candidate in unit["candidates"]:
                instruction, = candidate["instructions"]
                source = dict(candidate["blocks"])
                assert source[instruction] == rubric
                if "saved" in candidate:
                    assert candidate["saved"]["stem"].startswith(rubric)
                else:
                    assert candidate["authored_pair"] and candidate["numbered_part"]
                    assert set(source) == set(candidate["stem"] + candidate["answer"] + [instruction])
            return dict(verdicts=[
                dict(id=row["id"], decision="accept", reason="Complete choices and source answer",
                     omit_tags=row["tags"])
                for row in unit["candidates"]
            ]), {}
        assert len(unit["source_question_ids"]) == 2
        return dict(questions=[
            dict(question=bid, new_category="Data structures", rationale="Choose a data structure",
                 certainty="high", tags=["Unrelated tag"])
            for bid in unit["source_question_ids"]
        ]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", provider)
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    assert stages == ["qa_extraction", "import_quality"]
    ids = c.get(f"/api/import/{jid}").json()["result_ids"]
    assert len(set(ids)) == 2, [row["issues"] for row in c.get(f"/api/v3/imports/{jid}/format").json()["items"]]
    titles = []
    for ident in ids:
        question = c.get(f"/api/content/{ident}").json()
        assert question["visibility"] == "private" and not question["tags"]
        assert question["body"].startswith(rubric) and all(opt in question["body"] for opt in options)
        assert "with constant-time removal?" not in question["body"]
        titles.append(question["title"])
        (source,) = c.get(f"/api/answers/{ident}/document-sources").json()["items"]
        assert source["citations"] == [dict(block_ids=["p001-b002"], marker="题目说明", text=rubric)]
        path = f"/api/v3/answers/{ident}/document-sources/{source['id']}/audit"
        c.post(
            path, json=dict(expected=c.get(path).json()["expected"], profile=text_model, operation=str(uuid4())),
        ).raise_for_status()
        assert ai.run_next() and c.get(path).json()["jobs"][0]["result"]["decision"] == "accept"
    assert "(a) How should you implement a queue with constant-time removal?" in titles


def test_pdf_inline_verdict_is_saved_as_an_answer_and_can_be_rechecked(admin_client, db, monkeypatch, text_model):
    from reportlab.pdfgen.canvas import Canvas

    from app import ai
    from app.answer_models import AnswerRevision

    pdf = io.BytesIO()
    doc = Canvas(pdf, pagesize=(650, 650), invariant=True)
    for i, line in enumerate((
        "Problem 1 (3 points). Sampling with replacement",
        "Choose objects independently and return each object immediately after choosing it.",
        "(a) (1 point) Explain the sampling rule.",
        "Solution. Each choice is independent of the previous choices.",
        "(b) (2 points) Write T or F next to each statement.",
        "• T The same object can be chosen twice.",
        "Solution. Each draw can choose any object because it was returned.",
        "• F The objects in the sample must all differ.",
        "Solution. Returning an object allows it to occur again.",
    )):
        doc.drawString(34, 594 - 32 * i, line)
    doc.save()

    seen = []

    def provider(_profile, _prompt, unit, **_kwargs):
        if "candidates" in unit:
            seen.extend(c["inline_verdict"] for c in unit["candidates"] if c.get("inline_verdict"))
            return dict(verdicts=[dict(id=c["id"], decision="accept", reason="Complete") for c in unit["candidates"]]), {}
        return dict(questions=[
            dict(question=bid, new_category="Probability", rationale="Independent sampling", certainty="high")
            for bid in unit["source_question_ids"]
        ]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", provider)
    c = admin_client
    response = c.post(
        "/api/v3/imports",
        params=dict(batch=str(uuid4()), model="m", profile=text_model, reviewer="m", reviewer_profile=text_model),
        files={"file": ("sampling.pdf", pdf.getvalue(), "application/pdf")},
    )
    response.raise_for_status()
    jid = response.json()["id"]
    process_job(jid)
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    assert seen == ["T", "F"]
    rows = [c.get(f"/api/content/{ident}").json() for ident in c.get(f"/api/import/{jid}").json()["result_ids"]]
    assert len(rows) == 3
    true = next(q for q in rows if q["title"] == "The same object can be chosen twice.")
    assert "same object can be chosen twice" not in true["body"] and true["visibility"] == "private"
    answer = next(r for r in db.scalars(select(AnswerRevision)) if r.provenance.get("inline_verdict") == "T")
    assert answer.body_md.startswith("**判断：正确**") and answer.provenance["verdict_block_id"] == "p001-b006"
    (source,) = c.get(f"/api/answers/{true['id']}/document-sources").json()["items"]
    path = f"/api/v3/answers/{true['id']}/document-sources/{source['id']}/audit"
    c.post(path, json=dict(expected=c.get(path).json()["expected"], profile=text_model, operation=str(uuid4()))).raise_for_status()
    assert ai.run_next() and seen == ["T", "F", "T"]


def test_dependent_pdf_part_requires_owner_and_keeps_its_source_links(admin_client, db, monkeypatch, text_model):
    from reportlab.pdfgen.canvas import Canvas

    from app import ai

    pdf = io.BytesIO()
    doc = Canvas(pdf, pagesize=(640, 400), invariant=True)
    first = "(a) [3 points] Choose a route for the connection."
    premise = "The network has two available routes."
    second = "(b) [3 points] Explain the result of part (a)."
    for lines in (
        ("Problem 1. Routing [6 points] (2 parts)", premise, first, "Solution: Use the path through the hub."),
        (second, "Solution: The shorter path saves one hop."),
    ):
        for i, line in enumerate(lines):
            doc.drawString(34, 340 - 36 * i, line)
        doc.showPage()
    doc.save()
    c = admin_client
    launch = c.post(
        "/api/v3/imports", params=dict(batch=str(uuid4()), model="m", profile=text_model,
                                      reviewer="m", reviewer_profile=text_model),
        files={"file": ("graded-routing.pdf", pdf.getvalue(), "application/pdf")},
    )
    launch.raise_for_status()
    jid = launch.json()["id"]
    process_job(jid)

    def provider(_profile, prompt, unit, **_kwargs):
        if prompt["group"] == "import_quality":
            assert all(item["instructions"] == ["p001-b001", "p001-b002"] for item in unit["candidates"])
            return dict(verdicts=[
                dict(id=item["id"], decision="accept", reason="Exact published question and answer")
                for item in unit["candidates"]
            ]), {}
        return dict(questions=[
            dict(question=bid, new_category="Routing", rationale="Network paths", certainty="high")
            for bid in unit["source_question_ids"]
        ]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", provider)
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    original, = c.get(f"/api/import/{jid}").json()["result_ids"]
    saved = c.get(f"/api/content/{original}").json()
    assert premise in saved["body"] and first == saved["title"]
    path = f"/api/v2/import/{jid}/review"
    review = c.get(path).json()
    draft, = review["drafts"]
    assert draft["title"] == second and draft["source_dependency_ids"] == ["p001-b003"]
    assert draft["question_block_ids"] == ["p002-b001"] and draft["answer_block_ids"] == ["p002-b002"]
    assert draft["auto_hold"]["reasons"] == ["source_dependency"]
    edited = {
        k: draft[k] for k in ("id", "title", "question_block_ids", "answer_block_ids", "answer", "category_id", "tags")
    }
    edited["title"] += " Show your reasoning."
    c.patch(path, json=dict(expected_draft_revision=review["version"], drafts=[edited])).raise_for_status()
    review = c.get(path).json()
    draft, = review["drafts"]
    assert draft["source_dependency_ids"] == ["p001-b003"]
    confirmed = c.post(
        f"/api/import/{jid}/confirm",
        json=dict(expected_draft_revision=review["version"], idempotency_key=str(uuid4()),
                  items=[dict(draft_id=draft["id"], action="create_question")]),
    )
    confirmed.raise_for_status()
    question, = confirmed.json()["created_question_ids"]
    saved = c.get(f"/api/content/{question}").json()
    assert premise in saved["body"] and "Use the path through the hub" not in saved["body"]
    source, = c.get(f"/api/answers/{question}/document-sources").json()["items"]
    assert [(note["marker"], note["block_ids"]) for note in source["citations"]] == [
        ("题目说明", ["p001-b001", "p001-b002"]), ("前置小问", ["p001-b003"]),
    ]


@pytest.mark.ocr
@pytest.mark.parametrize("interrupted", [False, True])
def test_page_replay_runs_on_new_ocr_and_keeps_original(
    admin_client, db, monkeypatch, text_model, interrupted,
):
    from cv2 import error as CvError
    from fastapi.testclient import TestClient
    from reportlab.pdfgen.canvas import Canvas

    from app import ai, ai_config, ocr_worker
    from app.main import app

    c = admin_client
    pdf = io.BytesIO()
    document = Canvas(pdf, pagesize=(640, 450), invariant=True)
    for lines in (
        ("# Private outside header",),
        ("1. What does this Python function return?", "Assume that the function only returns the integer one."),
        ("The original result is written as $x = 1$ and matches the constant.",),
        ("4. What happens if we reopen an unrelated network socket?",),
    ):
        document.setFont("Helvetica", 18)
        for i, line in enumerate(lines):
            document.drawString(32, 370 - i * 48, line)
        document.showPage()
    document.save()
    uploaded = c.post("/api/import", files={"file": ("page-replay.pdf", pdf.getvalue(), "application/pdf")})
    uploaded.raise_for_status()
    jid = uploaded.json()["id"]
    process_job(jid)
    original_url = f"/api/import/{jid}"
    original_review = f"/api/v2/import/{jid}/review"
    ir = c.get(original_url + "/ir").json()
    front = [b for b in ir["blocks"] if b["page"] == 2]
    answer, = [b for b in ir["blocks"] if b["page"] == 3]
    outside, = [b for b in ir["blocks"] if b["page"] == 4]
    started = c.post(original_review, json={"document_version": ir["document_version"]}).json()
    before = c.patch(original_review, json=dict(expected_draft_revision=started["version"], drafts=[
        dict(id=front[0]["id"], title=front[0]["raw_text"], question_block_ids=[b["id"] for b in front],
             answer_block_ids=[answer["id"]], answer=answer["raw_text"]),
        dict(id=outside["id"], title="My unrelated draft", question_block_ids=[outside["id"]], answer_block_ids=[]),
    ]))
    assert before.is_success, before.text
    committed = c.post(original_url + "/confirm", json=dict(
        expected_draft_revision=before.json()["version"], idempotency_key=str(uuid4()),
        items=[dict(draft_id=front[0]["id"], action="create_question")],
    ))
    committed.raise_for_status()
    question, = committed.json()["created_question_ids"]
    protected = c.get(f"/api/answers/{question}").json()
    untouched = c.get(original_review).json()
    original = c.get(original_url).json()
    route = f"/api/v3/imports/{jid}/page-replay"
    proposal = c.get(route, params={"page": 2}).json()
    assert (proposal["first_page"], proposal["last_page"], proposal["reidentify"], proposal["protected"]) == (
        2, 3, [2], 1
    )
    body = dict(page=2, expected=proposal["expected"])
    guest = TestClient(app)
    try:
        assert guest.get(route, params={"page": 2}).status_code == 401
        assert guest.post(route, json=body).status_code == 401
    finally:
        guest.close()
    assert c.post(route, json=body, headers={"X-CSRF-Token": "incorrect"}).status_code == 403
    assert c.post(route, json={**body, "expected": "0" * 64}).status_code == 409
    receipt = c.post(route, json=body)
    receipt.raise_for_status()
    target = receipt.json()["import_id"]
    assert target != jid and c.post(route, json=body).json() == receipt.json()
    target_url = f"/api/import/{target}"
    seed = c.get(target_url).json()["options"]["document_version"]
    assert not ai.run_next()
    called = []
    read_page = ocr_worker.read_page

    def trace(source, pdf, renderer, number, *args, **kwargs):
        called.append(number)
        assert kwargs["forced"]
        return read_page(source, pdf, renderer, number, *args, **kwargs)

    monkeypatch.setattr(ocr_worker, "read_page", trace)
    if interrupted:
        def fail(_image):
            raise CvError("test-only OCR failure")

        with monkeypatch.context() as fault:
            fault.setattr(ocr_worker, "orient_page", fail)
            process_job(target)
        failed = c.get(target_url).json()
        assert failed["failed_pages"] == [2] and not ai.run_next()
        c.post(target_url + "/retry", json={"failed_version": failed["options"]["document_version"]}).raise_for_status()
        assert c.get(target_url).json()["options"]["force_pages"] == [2]
        config = ai_config.current(db)
        config.models[0].model_id = "changed-model"
        put_private(db, "ai_registry", config.model_dump())
        db.commit()
    process_job(target)

    copy = c.get(target_url).json()
    version = copy["options"]["document_version"]
    assert version != seed and copy["pages"][1]["method"] == "rapidocr-cpu"
    assert called == ([2, 2] if interrupted else [2])
    for index in (0, 2, 3):
        expected_page = {**original["pages"][index], "preview_url": f"/api/import/{target}/pages/{index + 1}"}
        assert copy["pages"][index] == expected_page
    if interrupted:
        assert not ai.run_next() and "模型配置有变更" in copy["error"]
        resume = f"/api/v3/imports/{target}/page-replay"
        new = c.get(resume, params={"page": 2}).json()
        assert (new["reidentify"], new["first_page"], new["last_page"]) == ([], 2, 3)
        request = dict(page=2, expected=new["expected"])
        assert c.post(resume, json=request).json() == receipt.json()
        assert c.post(resume, json=request).json() == receipt.json()
        assert c.get(target_url).json()["options"]["document_version"] == version
    sent = []

    def provider(_profile, prompt, unit, **_options):
        payload = str(unit)
        assert "Private outside header" not in payload and "unrelated network socket" not in payload
        assert "p001-" not in payload and "p004-" not in payload
        group = prompt["group"]
        sent.append(group)
        if group == "qa_extraction":
            assert unit["document_version"] == version
            blocks = unit["primary_block_ids"]
            return dict(questions=[dict(
                question=blocks[0], stem=[] if interrupted else [dict(start=blocks[1], end=blocks[1])],
                answers=[dict(start=blocks[1] if interrupted else blocks[-1], end=blocks[-1])],
                new_category="Python", certainty="high", rationale="Python question",
            )]), {}
        if group == "import_quality":
            candidate, = unit["candidates"]
            assert candidate["stem"][0].startswith("p002-") and candidate["answer"][-1].startswith("p003-")
            assert bool(candidate.get("cross_page_premise")) == interrupted
            return dict(verdicts=[dict(id=candidate["id"], decision="accept", reason="Verified cross-page")]), {}
        assert group == "markdown_repair" and "$x = 1$" in unit["fields"]["answer"]
        return dict(decision="pass", edits=[], reason="Formula preserved"), {}

    monkeypatch.setattr(ai.ai_provider, "generate", provider)
    assert all(ai.run_next() for _ in range(3)) and not ai.run_next()
    assert sent == ["qa_extraction", "import_quality", "markdown_repair"]
    review = c.get(f"/api/v2/import/{target}/review").json()
    draft, = review["drafts"]
    assert draft["format_state"] == "passed"
    if interrupted:
        assert draft["audit"]["decision"] == "review" and "核对题答归属" in draft["audit"]["reason"]
    else:
        assert draft["audit"]["reason"] == "Verified cross-page"
    assert c.get(target_url).json()["result_ids"] == []
    assert c.get(original_url + "/ir").json() == ir
    assert c.get(original_review).json() == untouched
    assert c.get(f"/api/answers/{question}").json() == protected
    if not interrupted:
        adopted = c.post(target_url + "/confirm", json=dict(
            expected_draft_revision=review["version"], idempotency_key=str(uuid4()),
            items=[dict(draft_id=draft["id"], action="link_existing", target_question_id=question)],
        ))
        assert adopted.is_success, adopted.text
        assert adopted.json()["created_question_ids"] == [] and adopted.json()["result_ids"] == [question]
        sources = c.get(f"/api/answers/{question}/document-sources").json()["items"]
        assert {source["document_id"] for source in sources} == {jid, target}
        assert c.get(f"/api/answers/{question}").json() == protected
