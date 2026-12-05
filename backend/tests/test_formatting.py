from uuid import uuid4

from sqlalchemy import select

from app import ai, ai_config
from app import markdown_checks as md
from app.ai_models import AIJob
from app.models import Content, ImportJob
from app.ocr_worker import process_job


def test_shared_renderer_and_code_preservation():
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


def start(c, db, monkeypatch):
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
    jid = c.post(
        "/api/v3/imports", params=params, files={"file": ("x.md", text.encode(), "text/markdown")}
    ).json()["id"]
    process_job(jid)

    def extract(profile, prompt, unit, **kw):
        ids = unit["primary_block_ids"]
        base = dict(new_category="cpp", certainty="high", rationale="C++")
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
    jid = start(c, db, monkeypatch)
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
