from uuid import uuid4

from sqlalchemy import select

from app import ai, ai_config
from app import markdown_checks as md
from app.ai_models import AIJob
from app.models import Content, ImportJob
from app.ocr_worker import process_job


def test_shared_renderer_and_code_preservation():
    assert md.local("答：ReadonlyArray<T>。") == "答：`ReadonlyArray<T>`。"
    assert md.local("答：ReadonlyArray<T> 或 readonly T[]。") == "答：`ReadonlyArray<T>` 或 readonly T[]。"
    assert md.local("Array<script>alert(1)</script>") == "Array<script>alert(1)</script>"
    raw = "int* p = new int(10);\ndelete p;\ncout << *p;"
    assert md.local(raw) == "```cpp\n" + raw + "\n```"
    cases = [
        md.local(raw),
        "$x^2$",
        r"$\unknownCommand$",
        "```py\ndef f():\nreturn 1\n```",
        "~~~cpp\nint x;",
        "![pixel](https://invalid.test/p)",
        "|a|b|\n|--|--|\n|1|",
        "<script>alert(1)</script>",
    ]
    errors = md.check_many([dict(stem=v, answer="") for v in cases])
    assert not errors[0] and not errors[1]
    for row, code in zip(
        errors[2:],
        ["math_render", "indent_evidence", "open_fence", "image_source", "table_width", "raw_html"],
        strict=True,
    ):
        assert code in {e["code"] for e in row}


def start(c, db, monkeypatch, *, python=False):
    ai_config.put_private(
        db,
        "ai_registry",
        dict(
            providers=[
                dict(
                    id="p",
                    name="test",
                    protocol="openai_responses",
                    base_url="http://localhost:9981",
                    credential_ref="none",
                )
            ],
            models=[dict(id="m", provider_id="p", model_id="m")],
            roles={"text": "m"},
        ),
    )
    db.commit()
    params = dict(
        batch=str(uuid4()),
        model="m",
        profile=c.get("/api/ai/config").json()["active_profiles"]["m"],
        format_ai=True,
    )
    text = "Find the bug?\nint* p = new int(10);\n\ndelete p;\ncout << *p;\nInvalid access\nWhat is RAII?"
    if python:
        text = "What does f return?\ndef f():\n    if True:\n        return 1\nOne\nWhat is RAII?"
    jid = c.post(
        "/api/v3/imports", params=params, files={"file": ("x.md", text.encode(), "text/markdown")}
    ).json()["id"]
    process_job(jid)

    def extract(profile, prompt, unit, **kw):
        ids = unit["primary_block_ids"]
        base = dict(new_category="Python" if python else "cpp", certainty="high", rationale="language")
        return dict(
            questions=[
                dict(
                    **base,
                    question=ids[0],
                    stem=[dict(start=ids[1], end=ids[3])],
                    answers=[dict(start=ids[4], end=ids[4])],
                ),
                dict(**base, question=ids[5]),
            ]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next()
    db.expire_all()
    assert len(db.get(ImportJob, jid).result_ids) == 1
    assert db.scalar(select(AIJob).where(AIJob.kind == "format")).status == "queued"
    return jid


def test_approved_format_and_partial_receipts(admin_client, db, monkeypatch):
    c = admin_client
    from sqlalchemy import text

    from app.db import SessionLocal

    original = md.render
    checked = []

    def render(items):
        with SessionLocal() as other:
            other.execute(text("PRAGMA busy_timeout=200"))
            other.execute(text("BEGIN IMMEDIATE"))
            other.rollback()
        checked.append(len(items))
        return original(items)

    monkeypatch.setattr(md, "render", render)
    jid = start(c, db, monkeypatch)
    assert checked
    monkeypatch.setattr(
        ai.ai_provider, "generate", lambda *a, **k: (dict(decision="pass", edits=[], reason="matches"), {})
    )
    assert ai.run_next()
    db.expire_all()
    ids = db.get(ImportJob, jid).result_ids
    assert len(ids) == 2
    assert db.get(Content, ids[1]).body == "```cpp\nint* p = new int(10);\n\ndelete p;\ncout << *p;\n```"
    path = f"/api/v3/imports/{jid}"
    assert c.get(path + "/format").json()["counts"] == dict(passed=2, review=0, waiting=0)
    assert sorted(c.post(path + "/withdraw").json()["removed"]) == sorted(ids)


def test_model_cannot_fix_deliberate_bug_or_overwrite_owner(admin_client, db, monkeypatch):
    c = admin_client
    jid = start(c, db, monkeypatch)
    path = f"/api/v3/imports/{jid}/format"

    def suggest(*a, **k):
        return dict(
            decision="repair",
            reason="changed",
            edits=[dict(field="stem", start=5, end=5, operation="suggest", replacement="return 0;")],
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", suggest)
    assert ai.run_next()
    db.expire_all()
    assert len(db.get(ImportJob, jid).result_ids) == 1
    row = c.get(path + "?state=review").json()["items"][0]
    url = path + "/" + str(row["id"])
    d = c.get(url).json()
    assert "return 0;" in d["draft"]["stem"] and "cout << *p;" in d["source"]["stem"]
    payload = dict(
        expected_revision=d["expected_revision"],
        current=d["current"],
        stem=md.local(d["source"]["stem"]),
        answer=d["source"]["answer"],
        acknowledge=True,
    )
    assert c.post(url + "/adopt", json={**payload, "stem": "<script>bad()</script>"}).status_code == 422
    assert c.post(url + "/adopt", json=payload).is_success
    assert c.post(url + "/adopt", json=payload).status_code == 409


def test_generated_invalid_is_held_until_review(admin_client, db, monkeypatch):
    from app.ai_business import Generate, queue_answers
    from app.answer_models import AnswerEntry

    c = admin_client
    jid = start(c, db, monkeypatch)
    monkeypatch.setattr(
        ai.ai_provider, "generate", lambda *a, **k: (dict(decision="pass", edits=[], reason="ok"), {})
    )
    assert ai.run_next()
    db.expire_all()
    qid = db.get(ImportJob, jid).result_ids[0]
    task = queue_answers(
        db, Generate(question_ids=[qid], model_id="m"), from_import=jid, repair_generated=True
    )[0]
    db.commit()

    def generate(profile, prompt, unit, **kw):
        if unit.get("generated_repair"):
            return dict(decision="review", edits=[], reason="truncated"), {}
        return dict(body_md="```cpp\nint x;"), {}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    assert ai.run_next() and ai.run_next()
    db.expire_all()
    j = db.get(AIJob, task)
    assert j.payload["format_hold"]
    assert j.status == "completed", (j.status, j.error_code, j.runs, j.results)
    assert not db.scalar(select(AnswerEntry).where(AnswerEntry.question_id == qid))
    path = f"/api/v3/imports/{jid}/format/" + str(j.payload["format_revision"])
    item = c.get(path).json()
    assert item["generated"]
    data = dict(
        expected_revision=item["expected_revision"],
        current=item["current"],
        stem="",
        answer="```cpp\nint x;\n```",
        acknowledge=True,
    )
    response = c.post(path + "/adopt", json=data)
    assert response.is_success, response.text
    assert c.post(path + "/adopt", json=data).status_code == 409
    assert db.scalar(select(AnswerEntry).where(AnswerEntry.question_id == qid)).answer_type == "ai"


def test_docx_internal_image_is_local_and_external_object_is_not_fetched(admin_client, db):
    import io
    import zipfile

    from PIL import Image

    from app.files import file_view
    from app.formatting import allowed_images
    from app.models import Attachment

    buf = io.BytesIO()
    png = io.BytesIO()
    Image.new("RGB", (10, 10)).save(png, "PNG")
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:a="urn:drawing" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body><w:p><w:drawing><a:blip r:embed="a"/></w:drawing></w:p><w:p><w:drawing><a:blip r:embed="b"/></w:drawing></w:p></w:body></w:document>',
        )
        z.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships><Relationship Id="a" Target="media/test.png"/><Relationship Id="b" TargetMode="External" Target="https://invalid.test/image"/></Relationships>',
        )
        z.writestr("word/media/test.png", png.getvalue())
    jid = admin_client.post("/api/import", files={"file": ("image.docx", buf.getvalue())}).json()["id"]
    process_job(jid)
    f = db.get(ImportJob, jid)
    assert f.status == "ready"
    aid = f.options["embedded_images"][0]
    assert file_view(db, db.get(Attachment, aid))["import_count"] == 1
    text = f.raw_text.splitlines()[0]
    assert f"/api/files/{aid}/download" in text
    assert "见原始 DOCX" in f.raw_text
    assert not md.check_many([dict(stem=text, answer="")], allowed_images(db, jid))[0]
    assert md.check_many([dict(stem=text, answer="")])[0][0]["code"] == "image_source"


def test_edit_answer_preserves_adopted_stem_and_history(admin_client, db, monkeypatch):
    c = admin_client
    jid = start(c, db, monkeypatch)
    path = f"/api/v3/imports/{jid}/format"
    review = f"/api/v2/import/{jid}/review"
    row = c.get(path + "?state=waiting").json()["items"][0]
    url = path + "/" + str(row["id"])
    d = c.get(url).json()
    stem = "请阅读以下片段。\n\n" + d["draft"]["stem"]
    parent = c.post(
        url + "/adopt",
        json=dict(
            expected_revision=d["expected_revision"],
            current=d["current"],
            stem=stem,
            answer=d["draft"]["answer"],
            acknowledge=True,
        ),
    ).json()["id"]
    data = c.get(review).json()
    draft = {k: data["drafts"][0][k] for k in ("id", "title", "question_block_ids", "answer_block_ids")}
    draft["answer"] = "人工核对后的答案"
    c.patch(review, json=dict(expected_draft_revision=data["version"], drafts=[draft])).raise_for_status()
    latest = c.get(url).json()["current"]
    result = c.get(path + "/" + str(latest)).json()
    assert result["parent"] == parent and result["draft"] == dict(stem=stem, answer=draft["answer"])
    assert result["source"]["answer"] == "Invalid access"


def test_owner_recheck_is_scoped_and_requires_adoption(admin_client, db, monkeypatch):
    c = admin_client
    jid = start(c, db, monkeypatch)
    path = f"/api/v3/imports/{jid}/format"
    rid = c.get(path + "?state=waiting").json()["items"][0]["id"]
    url = path + "/" + str(rid)
    assert (
        c.post(url + "/check", json=dict(stem="~~~cpp", answer="")).json()["issues"][0]["code"]
        == "open_fence"
    )
    monkeypatch.setattr(
        ai.ai_provider, "generate", lambda *a, **k: (dict(decision="review", edits=[], reason="inspect"), {})
    )
    assert ai.run_next()
    detail = c.get(url).json()
    endpoint = path + "/" + str(detail["current"]) + "/recheck"
    data = dict(
        expected_revision=detail["expected_revision"],
        profile=c.get("/api/ai/config").json()["active_profiles"]["m"],
    )
    assert c.post(endpoint, json={**data, "profile": "0" * 64}).status_code == 409
    assert c.post(endpoint, json=data).is_success
    assert c.post(endpoint, json=data).status_code == 409
    assert ai.run_next()
    latest = c.get(path + "?state=review").json()["items"][0]
    assert any(i["code"] == "requested_review" for i in latest["issues"])
    db.expire_all()
    assert len(db.get(ImportJob, jid).result_ids) == 1


def test_model_wrap_preserves_python_indentation_and_records_reason(admin_client, db, monkeypatch):
    c = admin_client
    jid = start(c, db, monkeypatch, python=True)
    verdict = dict(
        decision="repair",
        reason="Python code needs a fence",
        edits=[dict(field="stem", start=1, end=3, operation="wrap_code", language="python")],
    )
    monkeypatch.setattr(ai.ai_provider, "generate", lambda *a, **k: (verdict, {}))
    assert ai.run_next()
    db.expire_all()
    ids = db.get(ImportJob, jid).result_ids
    assert len(ids) == 2
    expected = "def f():\n    if True:\n        return 1"
    assert db.get(Content, ids[-1]).body == "```python\n" + expected + "\n```"
    path = f"/api/v3/imports/{jid}/format"
    rid = next(i["id"] for i in c.get(path).json()["items"] if i["actor"] == "model")
    detail = c.get(path + "/" + str(rid)).json()
    assert detail["source"]["stem"] == expected and detail["reason"] == verdict["reason"]
