from uuid import uuid4

from sqlalchemy import select

from app import ai, ai_config
from app.ai_models import AIJob, Dispatch
from app.ai_provider import ProviderError
from app.answer_models import AnswerEntry
from app.models import ImportJob
from app.ocr_worker import process_job

QUESTIONS = [
    "When does a tuple retain its original elements?",
    "Which reply acknowledges received TCP data?",
    "How does an index locate a database row?",
    "What is the purpose of a Kubernetes pod?",
]
SOURCE_ANSWER = "A pod groups containers that share a network identity."


def config(c, db, answer_port):
    providers = [
        dict(
            id=name,
            name=name,
            protocol="openai_responses",
            base_url=f"http://localhost:{port}/v1",
            credential_ref="none",
        )
        for name, port in (("parse", 9981), ("writer", answer_port))
    ]
    ai_config.put_private(
        db,
        "ai_registry",
        dict(
            providers=providers,
            models=[dict(id=p["id"], provider_id=p["id"], model_id=p["id"]) for p in providers],
            roles=dict(text="parse", answer="writer"),
        ),
    )
    db.commit()
    return c.get("/api/ai/config").json()["active_profiles"]


def stored_import(c, db, monkeypatch, *, old_authorization, answer_output):
    profiles = config(c, db, 52009)
    name = "practice.md"
    raw = (
        "\n\n".join(f"{i}. {title}" for i, title in enumerate(QUESTIONS, 1)) + "\n\n" + SOURCE_ANSWER
    ).encode()
    file = c.post(
        "/api/v3/imports",
        params=dict(
            batch=str(uuid4()),
            model="parse",
            profile=profiles["parse"],
            answer="writer",
            answer_profile=profiles["writer"],
        ),
        files={"file": (name, raw, "text/markdown")},
    )
    file.raise_for_status()
    jid = file.json()["id"]
    process_job(jid)
    if old_authorization:
        config(c, db, 52011)

    def generate(profile, prompt, unit, **kwargs):
        if profile["id"] == "writer":
            return answer_output(unit)
        blocks = [(bid, text) for bid, text in unit["blocks"] if bid in unit["primary_block_ids"]]
        by_title = {title: next(bid for bid, text in blocks if title in text) for title in QUESTIONS}
        answer = next(bid for bid, text in blocks if SOURCE_ANSWER in text)
        return dict(
            questions=[
                dict(
                    question=by_title[title],
                    answers=[dict(start=answer, end=answer)] if title == QUESTIONS[-1] else [],
                    new_category="计算机",
                    certainty="high",
                    rationale="Stamped source question heading",
                )
                for title in QUESTIONS
            ]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    assert ai.run_next()
    job = read_import(c, jid)
    assert len(job["result_ids"]) == len(QUESTIONS), job
    ids = {title: next(q["id"] for q in job["result_items"] if title in q["title"]) for title in QUESTIONS}
    return jid, ids


def read_import(c, jid):
    response = c.get(f"/api/import/{jid}")
    response.raise_for_status()
    return response.json()


def answer(c, qid, label, body):
    c.post(f"/api/v3/answers/{qid}", json=dict(kind="source", label=label, body_md=body)).raise_for_status()


def test_import_progress_distinguishes_queued_and_running_answers(admin_client, db, monkeypatch):
    jid, _ = stored_import(admin_client, db, monkeypatch, old_authorization=False, answer_output=lambda _: {})
    jobs = db.scalars(select(AIJob).where(AIJob.kind == "ai").order_by(AIJob.id)).all()
    assert len(jobs) == 3
    def progress():
        return read_import(admin_client, jid)["extraction"]

    assert (progress()["waiting_answers"], progress()["running_answers"]) == (3, 0)
    jobs[0].status = "running"
    db.commit()
    assert (progress()["waiting_answers"], progress()["running_answers"]) == (3, 1)
    jobs[0].status = "failed"
    db.commit()
    assert (progress()["waiting_answers"], progress()["running_answers"]) == (2, 0)


def test_recover_missing_answers_only_after_current_approval(admin_client, db, monkeypatch):
    c = admin_client
    called = []

    def make_answer(unit):
        called.append(unit)
        if QUESTIONS[2] in unit["question"]:
            answer(c, ids[QUESTIONS[2]], "人工确认", "已在发送期间写好参考答案。")
        return dict(body_md="A separately reviewed model reference."), {"tokens": 7}

    jid, ids = stored_import(c, db, monkeypatch, old_authorization=True, answer_output=make_answer)
    before = read_import(c, jid)
    assert before["extraction"]["completed_answers"] == 0
    assert [a["reason"] for a in before["extraction"]["answer_recovery"]] == ["not_queued"] * 3
    assert not ai.run_next() and not called
    path = f"/api/v3/imports/{jid}/answer-recovery"
    first = c.get(path).json()["plan"]
    assert first["destination"] == "http://localhost:52011/v1"
    assert [q["id"] for q in first["questions"]] == list(ids.values())[:3]
    assert c.get(path, params=dict(question=ids[QUESTIONS[-1]])).json()["plan"] is None

    csrf = c.headers.pop("X-CSRF-Token")
    assert c.post(path, json=dict(expected=first["expected"])).status_code == 403
    c.headers["X-CSRF-Token"] = csrf

    answer(c, ids[QUESTIONS[1]], "人工参考", "这是在确认发送前保存的参考答案。")
    assert c.post(path, json=dict(expected=first["expected"])).status_code == 409
    selected = c.get(path, params=dict(question=ids[QUESTIONS[0]])).json()["plan"]
    config(c, db, 52012)
    body = dict(question=ids[QUESTIONS[0]], expected=selected["expected"])
    assert c.post(path, json=body).status_code == 409
    config(c, db, 52011)
    result = c.post(path, json=body)
    result.raise_for_status()
    assert c.post(path, json=body).json() == result.json()
    assert c.post(path, json={**body, "question": ids[QUESTIONS[2]]}).status_code == 409
    remainder = c.get(path).json()["plan"]
    assert [q["id"] for q in remainder["questions"]] == [ids[QUESTIONS[2]]]
    c.post(path, json=dict(expected=remainder["expected"])).raise_for_status()
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    assert len(called) == 2 and all(not item["reference"] for item in called)
    after = read_import(c, jid)
    assert after["result_ids"] == before["result_ids"]
    assert after["options"]["document_version"] == before["options"]["document_version"]
    assert after["extraction"]["completed_answers"] == 1
    assert after["extraction"]["existing_answers"] == 2
    assert not after["extraction"]["failed_answers"]
    statuses = dict(
        db.execute(
            select(AnswerEntry.question_id, AnswerEntry.answer_type).where(
                AnswerEntry.question_id.in_(ids.values())
            )
        ).all()
    )
    assert statuses == {
        ids[QUESTIONS[0]]: "ai",
        ids[QUESTIONS[1]]: "source",
        ids[QUESTIONS[2]]: "source",
        ids[QUESTIONS[3]]: "source",
    }
    jobs = db.scalars(select(AIJob).where(AIJob.kind == "ai").order_by(AIJob.id)).all()
    assert [j.model_snapshot["provider"]["base_url"] for j in jobs] == ["http://localhost:52011/v1"] * 2
    assert jobs[1].results[0]["validation"] == "superseded"
    assert db.get(ImportJob, jid).result_ids == before["result_ids"]


def test_recovery_retires_known_failure_and_preserves_unknown_and_saved_format(
    admin_client,
    db,
    monkeypatch,
):
    c = admin_client

    def fail(unit):
        if QUESTIONS[0] in unit["question"]:
            raise ProviderError("http_401")
        if QUESTIONS[1] in unit["question"]:
            raise ProviderError("http_502")
        return dict(body_md="Unclosed example\n\n" + chr(96) * 3 + "python\nprint(42)"), {}

    jid, ids = stored_import(c, db, monkeypatch, old_authorization=False, answer_output=fail)
    assert ai.run_next()
    c.put(
        "/api/v3/ai/providers/writer/scheduling",
        json=dict(expected_revision=0, limit=4, clear_error=True),
    ).raise_for_status()
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    db.expire_all()
    jobs = {j.payload["question_id"]: j for j in db.scalars(select(AIJob).where(AIJob.kind == "ai"))}
    unknown = jobs[ids[QUESTIONS[1]]]
    format_job = jobs[ids[QUESTIONS[2]]]
    assert unknown.runs[0]["error_code"] == "http_502"
    assert format_job.payload["format_revision"]
    result = read_import(c, jid)["extraction"]
    items = {a["question"]: a for a in result["answer_recovery"]}
    assert items[ids[QUESTIONS[0]]]["retryable"]
    assert items[unknown.payload["question_id"]]["reason"] == "result_unknown"
    assert items[format_job.payload["question_id"]]["reason"] == "format_review"

    recovery = f"/api/v3/imports/{jid}/answer-recovery"
    config(c, db, 52011)
    plan = c.get(recovery).json()["plan"]
    assert [q["id"] for q in plan["questions"]] == [ids[QUESTIONS[0]]]
    new_job = c.post(recovery, json=dict(expected=plan["expected"])).json()["jobs"][0]
    old_job = jobs[ids[QUESTIONS[0]]].id
    assert c.post(f"/api/ai/jobs/{old_job}/retry").status_code == 409
    db.expire_all()
    assert db.get(AIJob, old_job).payload["replaced_by"] == new_job
    assert db.get(AIJob, unknown.id).status == "interrupted"
    assert db.get(AIJob, format_job.id).payload["format_hold"]

    answer(c, ids[QUESTIONS[0]], "排队后补写", "派发前已有人维护参考答案。")
    assert ai.run_next() and not ai.run_next()
    assert not db.scalar(select(Dispatch.id).where(Dispatch.job_id == new_job))
    assert read_import(c, jid)["extraction"]["existing_answers"] == 1
