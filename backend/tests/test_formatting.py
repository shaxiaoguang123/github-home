from uuid import uuid4

import pytest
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


def test_one_saved_response_can_render_more_than_four_import_groups(monkeypatch):
    groups = [dict(stem=f"<em>Group {n}</em>", answer="") for n in range(6)]
    rendered = []
    render = md.render_groups

    def capture(key):
        rendered.append(key)
        return render(key)

    def publish(_dispatch):
        for n, group in enumerate(groups):
            drafts, issues = md.normalize_and_check([group])
            assert drafts[0]["stem"] == f"*Group {n}*"
            assert not issues[0]

    monkeypatch.setattr(ai, "_apply_saved", publish)
    monkeypatch.setattr(md, "render_groups", capture)
    ai.apply_saved(123)
    assert len(rendered) == len(set(rendered)) == 6
    assert md.render_cache.get() is None


def test_renderer_preserves_source_comments_and_holds_html():
    drafts = [
        dict(stem="", answer="A paragraph.\n\n<!-- Editorial note -->\n\nAnother paragraph."),
        dict(stem="", answer="A paragraph.\n\n<!-- Note --><script>alert(1)</script>"),
    ]
    allowed, blocked = md.check_many(drafts)
    assert not allowed
    assert [i["code"] for i in blocked] == ["raw_html"]


def test_markdown_normalization_changes_only_plain_emphasis_in_prose():
    prose = "它们不会被<i>初始化</i>。也可以 <STRONG>加粗</STRONG>。"
    expected = "它们不会被*初始化*。也可以 **加粗**。"
    code = '\n\n`<i>内联代码</i>`\n\n```html\n<i>字面 HTML</i>\n```'
    literal = r"Escaped \<i>literal\</i> and `<em>literal</em>`."
    drafts = [
        dict(stem=prose + code, answer=literal),
        dict(stem='有属性的 <i title="示例">文本</i>。', answer='const jsx = <i>保留源码</i>;'),
        dict(stem='![外图](https://invalid.test/p)', answer='<img src="https://invalid.test/p" width="200">'),
        dict(stem="Allow x<i>!</i>x and unmatched <b>raw.", answer=""),
    ]
    normalized, findings = md.normalize_and_check(drafts)
    assert drafts[0] == dict(stem=prose + code, answer=literal)
    assert normalized == [dict(stem=expected + code, answer=literal), *drafts[1:]]
    assert findings[0] == []
    assert {"unfenced_code", "raw_html"} <= {i["code"] for i in findings[1]}
    assert {i["field"] for i in findings[2] if i["code"] == "image_source"} == {"stem", "answer"}
    assert "raw_html" in {i["code"] for i in findings[3]}


def test_renderer_reads_large_markdown_payloads_from_a_pipe():
    fence = chr(96) * 3
    snippet = fence + "python\n" + "print('example line')\n" * 72 + fence
    drafts = [dict(stem=f"Example {n}\n\n{snippet}", answer="") for n in range(36)]
    assert md.check_many(drafts) == [[] for _ in drafts]


def test_explicit_literal_blocks_keep_every_code_line_and_return_to_prose():
    example = "   def f():\n       return 1 / 0"
    output = "   ZeroDivisionError: division by zero"
    raw = f"For example::\n\n{example}\n\nOutput::\n\n{output}\n\nThe error is intentional."
    display = md.local(raw)
    assert display == (
        f"For example::\n\n{md.wrap(example, 'python')}\n\n"
        f"Output::\n\n{md.wrap(output, 'text')}\n\nThe error is intentional."
    )
    assert md.check_many([dict(stem="", answer=display)]) == [[]]

    ambiguous = "For example::\n\n   x = 1\nProse follows immediately."
    directive = ".. note::\n\n   This is prose."
    blockquote = "> for example::\n\n   This is prose."
    for unchanged in (ambiguous, directive, blockquote, md.wrap(raw, "rst")):
        assert md.local(unchanged) == unchanged


def test_rst_named_code_blocks_preserve_language_and_every_source_line():
    console = "    >>> count = 2\n    >>> print(count)\n    2"
    query = "    SELECT id\n      FROM items;"
    raw = f"Try it.\n\n.. code-block:: pycon\n\n{console}\n\n.. code-block:: sql\n\n{query}\n\nThat is the result."
    formatted = md.local(raw)
    assert formatted == (
        f"Try it.\n\n{md.wrap(console, 'pycon')}\n\n{md.wrap(query, 'sql')}\n\nThat is the result."
    )
    assert md.check_many([dict(stem="", answer=formatted)]) == [[]]
    for uncertain in (
        ".. literalinclude:: file.py\n\n    secret",
        ".. code-block:: python\n    :linenos:\n\n    print(1)",
        ".. code-block:: python\n\n    :emphasize-lines: 1\n\n    print(1)",
        "Same paragraph.\n.. code-block:: python\n\n    print(1)",
        ".. code-block:: python\n\n    print(1)\nText glued to the source.",
    ):
        assert md.wrap_literals(uncertain.splitlines()) is None


def import_example(c, db, text):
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
    jid = c.post(
        "/api/v3/imports", params=params, files={"file": ("x.md", text.encode(), "text/markdown")}
    ).json()["id"]
    process_job(jid)
    return jid


def start(c, db, monkeypatch, *, python=False):
    text = "Find the bug?\nint* p = new int(10);\n\ndelete p;\ncout << *p;\nInvalid access\nWhat is RAII?"
    if python:
        text = "What does f return?\ndef f():\n    if True:\n        return 1\nOne\nWhat is RAII?"
    jid = import_example(c, db, text)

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


def test_import_preserves_html_source_and_charges_no_model_repair_for_emphasis(admin_client, db, monkeypatch):
    from app.v2_models import FormatRevision

    prose = "它们不会被<i>初始化</i>。"
    image = '<img src="https://invalid.test/p" width="200">'
    jid = import_example(
        admin_client,
        db,
        f"Why can't JavaScript access this variable during initialization?\n\n{prose}"
        f"\n\nWhich callback is invoked by the runtime?\n\n{image}",
    )

    def extract(profile, prompt, unit, **kw):
        q1, a1, q2, a2 = unit["primary_block_ids"]
        return {
            "questions": [
                dict(
                    question=q,
                    answers=[dict(start=a, end=a)],
                    new_category="JavaScript",
                    certainty="high",
                    rationale="JavaScript",
                )
                for q, a in ((q1, a1), (q2, a2))
            ]
        }, {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next()
    db.expire_all()
    rows = {
        r.source["answer"]: r
        for r in db.scalars(select(FormatRevision).where(FormatRevision.import_id == jid))
    }
    assert rows[prose].state == "passed"
    assert rows[prose].draft["answer"] == "它们不会被*初始化*。"
    assert rows[prose].source["verified_emphasis"] == ["answer"]
    assert rows[prose].rules == "markdown-2"
    assert rows[image].state == "review"
    assert rows[image].draft["answer"] == image
    assert "image_source" in {i["code"] for i in rows[image].issues}
    assert len(db.get(ImportJob, jid).result_ids) == 1
    assert db.scalar(select(AIJob).where(AIJob.kind == "format")) is None


def test_review_preserves_explicit_literals_without_extra_calls(admin_client, db, monkeypatch):
    from app.v2_models import FormatRevision

    code = "   def f():\n       return 1 / 0"
    literal = "For example::\n\n" + code
    jid = import_example(
        admin_client,
        db,
        f"Why does this fail?\n\n{literal}\n\nWhat was missing?\n\n{literal}"
        f"\n\nCan the code explain it?\n\nA brief explanation.\n\n{literal}",
    )

    def extract(profile, prompt, unit, **kw):
        q1, cue1, _, end1, q2, cue2, _, end2, q3, answer3, cue3, _, end3 = unit["primary_block_ids"]
        base = dict(new_category="Python", certainty="high", rationale="Language")
        return {
            "questions": [
                dict(**base, question=q1, answers=[dict(start=cue1, end=end1)]),
                dict(**base, question=q2, answers=[dict(start=cue2, end=end2)], flags=["code_truncated"]),
                dict(
                    **base,
                    question=q3,
                    stem=[dict(start=cue3, end=end3)],
                    answers=[dict(start=answer3, end=answer3)],
                ),
            ]
        }, {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next()
    assert len(db.get(ImportJob, jid, populate_existing=True).result_ids) == 1
    accepted, held, out_of_order = db.scalars(select(FormatRevision).order_by(FormatRevision.id)).all()
    assert accepted.question_id and accepted.state == "passed"
    assert accepted.source["answer"] == literal
    assert accepted.draft["answer"] == "For example::\n\n" + md.wrap(code, "python")
    assert not held.question_id and held.issues[0]["code"] == "source_truncated"
    assert not out_of_order.question_id and not out_of_order.source["answer_follows_stem"]
    queued = db.scalars(select(AIJob).where(AIJob.kind == "format", AIJob.status == "queued")).all()
    assert {job.payload["candidate"] for job in queued} == {held.candidate, out_of_order.candidate}


@pytest.mark.parametrize("intro", ["", "Consider this example.\n\n"])
@pytest.mark.parametrize("label", ["Answer:", "A:"])
def test_code_following_an_author_heading_requires_evidence_for_the_stem(
    admin_client, db, monkeypatch, intro, label
):
    c = admin_client
    snippet = chr(96) * 3 + "python\nprint(4)\n" + chr(96) * 3
    titles = ["### How do I print a number?", "### What does this print?", "### How is the result printed?"]
    body = "\n\n".join(
        f"{title}\n\n{intro}{snippet}\n\n{prose}"
        for title, prose in zip(
            titles, ["It prints the number.", f"{label} It prints 4.", "It prints the result."], strict=True
        )
    )
    jid = import_example(c, db, body)

    def extract(profile, prompt, unit, **kw):
        if "fields" in unit:
            return dict(decision="pass", reason="Valid Markdown"), {}
        ids = unit["primary_block_ids"]
        span = 6 if intro else 5
        assert unit["source_question_ids"] == ids[::span]
        questions = []
        for i in range(0, len(ids), span):
            question, start, *_, end, answer = ids[i : i + span]
            questions.append(
                dict(
                    question=question,
                    stem=[dict(start=start, end=end)] if i < 2 * span else [],
                    answers=[dict(start=answer if i < 2 * span else start, end=answer)],
                    new_category="Python",
                    certainty="high",
                    rationale="Uses Python print",
                )
            )
        return dict(questions=questions), {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    for _ in range(4):
        assert ai.run_next()
    assert not ai.run_next()
    job = db.get(ImportJob, jid, populate_existing=True)
    assert [db.get(Content, ident).title for ident in job.result_ids] == titles[1:]
    review = c.get(f"/api/v2/import/{jid}/review").json()
    (held,) = review["drafts"]
    assert held["title"] == titles[0]
    assert held["auto_hold"]["reasons"] == ["uncertain_boundary"]


def test_code_explanation_cannot_be_committed_as_an_unanswered_stem(admin_client, db, monkeypatch):
    c = admin_client
    snippet = md.wrap("print('example')", "python")
    title, practice = "### How can I write a string literal?", "### What does this print?"
    jid = import_example(c, db, f"{title}\n\nUse single quotes around the value.\n\n{snippet}\n\n{practice}\n\n{snippet}")

    def generate(profile, prompt, unit, **kwargs):
        if "fields" in unit:
            return dict(decision="pass", reason="Valid Markdown"), {}
        first, second = unit["source_question_ids"]
        blocks = unit["primary_block_ids"]
        split = blocks.index(second)
        common = dict(new_category="Python", certainty="high", rationale="Python strings")
        return dict(questions=[
            dict(**common, question=first, stem=[dict(start=blocks[1], end=blocks[split - 1])]),
            dict(**common, question=second, stem=[dict(start=blocks[split + 1], end=blocks[-1])]),
        ]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", generate)
    for _ in range(3):
        assert ai.run_next()
    assert not ai.run_next()
    job = db.get(ImportJob, jid, populate_existing=True)
    (question_id,) = job.result_ids
    assert db.get(Content, question_id).title == practice
    review = c.get(f"/api/v2/import/{jid}/review").json()
    (held,) = review["drafts"]
    assert held["title"] == title
    assert held["auto_hold"]["reasons"] == ["uncertain_boundary"]


@pytest.mark.parametrize("detached", [False, True])
@pytest.mark.parametrize("anchors", [False, True])
def test_declared_answers_keep_code_and_hold_only_repeated_stimuli(admin_client, db, monkeypatch, detached, anchors):
    fence = chr(96) * 3
    literal = '<p onclick="show()">Hi</p>'
    examples = [
        (literal, "A"),
        ("function concat(a, b) { return a + b; }", "B"),
        ("// comment\n" + literal, "A"),
    ]
    def heading(i, level):
        return f"{level} {i}. What is the output?" + (f" {{#example-{i}}}" if anchors else "")

    if detached:
        questions = [
            f"{heading(i, '###')}\n\n{fence}\n{code}\n{fence}"
            for i, (code, _) in enumerate(examples, 1)
        ]
        answers = [
            f"{heading(i, '###')}\n\n#### 答案：{key}\nThe example is deliberate."
            for i, (_, key) in reversed(list(enumerate(examples, 1)))
        ]
        source = "\n\n".join(["## Exercises", *questions, "## Answer key", *answers])
    else:
        source = "\n---\n".join(
            f"{heading(i, '######')}\n\n{fence}\n{code}\n{fence}\n"
            "<details><summary><b>答案</b></summary>\n<p>\n"
            f"#### 答案：{key}\nThe example is deliberate.\n</p>\n</details>\n"
            for i, (code, key) in enumerate(examples, 1)
        )
    jid = import_example(admin_client, db, source)

    def classify(profile, prompt, unit, **kwargs):
        assert unit["boundary_contract"] == "authored_answers_v1"
        assert "source_answer_frames" not in unit
        return dict(
            questions=[
                dict(question=bid, new_category="JavaScript", certainty="high", rationale="Authored practice")
                for bid in unit["source_question_ids"]
            ]
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", classify)
    assert ai.run_next() and not ai.run_next()
    job = db.get(ImportJob, jid, populate_existing=True)
    level = "###" if detached else "######"
    assert [db.get(Content, ident).title for ident in job.result_ids] == [heading(2, level)]
    review = admin_client.get(f"/api/v2/import/{jid}/review").json()
    assert len(review["drafts"]) == 2 and not review["unassigned"]
    assert all(d["auto_hold"]["reasons"] == ["same_batch_similar"] for d in review["drafts"])
    assert all(
        d["answer"].startswith("#### 答案：A") and "</details>" not in d["answer"] for d in review["drafts"]
    )
    from app.document_ir import read_ir
    from app.markdown_checks import source_of

    ir = read_ir(db, jid)
    blocks = {b["id"]: b for b in ir["blocks"]}
    assert source_of(review["drafts"][0], blocks)["stem"] == f"{fence}\n{literal}\n{fence}"
    assert sum(r["reason"] == "source_layout" for r in review["ignored"]) == (5 if detached else 14)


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


def test_import_progress_distinguishes_queued_and_running_format_checks(admin_client, db, monkeypatch):
    jid = start(admin_client, db, monkeypatch)
    task = db.scalar(select(AIJob).where(AIJob.kind == "format"))
    def progress():
        return admin_client.get(f"/api/import/{jid}").json()["extraction"]

    assert (progress()["formatting"], progress()["format_running"]) == (1, 0)
    task.status = "running"
    db.commit()
    assert (progress()["formatting"], progress()["format_running"]) == (1, 1)
    task.status = "failed"
    db.commit()
    assert (progress()["formatting"], progress()["format_running"]) == (0, 0)
    assert progress()["format_review"] == 1


@pytest.mark.parametrize("incomplete", [False, True])
def test_asciidoc_answers_preserve_listing_and_hold_incomplete_source(
    admin_client, db, monkeypatch, incomplete
):
    from app.v2_models import FormatRevision

    code = (
        "$ printf '%s' '$VALUE'\n\necho second\n[[not-a-heading]]\nLooks like a question?::\n\tStill literal."
    )
    first = "How is a placeholder displayed?"
    second = "Why keep the original source?"
    description = "The command `write <file/path>` writes to the <file>."
    text = (
        f"Examples\n--------\n\n[[placeholder]]\n{first}::\n"
        f"\t{description}\n+\n----\n{code}\n----\n\n"
        f"Evidence\n--------\n\n[[source]]\n{second}::\n"
        "\tThe original text remains available."
    )
    if incomplete:
        text = text.replace("\nEvidence\n", "\nDetached material with unclear ownership.\n\nEvidence\n")
    jid = import_example(admin_client, db, text)
    seen = []

    def extract(profile, prompt, unit, **kwargs):
        seen.append(unit["chunk_id"])
        one, two = unit["source_question_ids"]
        proposals = [dict(question=q, new_category="Reference", rationale="A source-backed question",
                          certainty="high") for q in (one, two)]
        if incomplete:
            assert not unit.get("source_descriptions_closed")
            by_text = {text: bid for bid, text in unit["blocks"]}
            proposals[0]["answers"] = [dict(start=by_text["\t" + description], end=by_text["\tStill literal."])]
            proposals[1]["answers"] = [unit["source_descriptions"][0]["answer"]]
        else:
            assert unit["source_descriptions_closed"] and not unit["context"]
        return {"questions": proposals}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next()
    accepted = db.get(ImportJob, jid, populate_existing=True).result_ids
    assert [db.get(Content, i).title for i in accepted] == ([second] if incomplete else [first, second])
    assert seen == [1]
    revision = db.scalar(select(FormatRevision).where(FormatRevision.source["title"].as_string() == first))
    assert revision.source["answer"].startswith("\t" + description)
    if incomplete:
        assert revision.question_id is None
        assert any(i["code"] == "unsupported_layout" for i in revision.issues)
    else:
        assert revision.question_id in accepted
        assert not revision.issues
        assert md.wrap(code, "text") in revision.draft["answer"]
        assert revision.draft["answer"].startswith(description.replace("the <file>", "the `<file>`"))
        assert not ai.run_next()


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


@pytest.mark.parametrize("field", [None, "answer"])
def test_owner_recheck_is_scoped_and_requires_adoption(admin_client, db, monkeypatch, field):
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
        field=field,
    )
    assert c.post(endpoint, json={**data, "profile": "0" * 64}).status_code == 409
    queued = c.post(endpoint, json=data)
    queued.raise_for_status()
    assert c.post(endpoint, json=data).status_code == 409
    if field:
        task = db.get(AIJob, queued.json()["job"])
        base = c.get(path + "/" + str(detail["current"])).json()
        calls = []

        def scoped(profile, prompt, unit, **kwargs):
            calls.append(unit["fields"])
            if len(calls) == 1:
                return dict(
                    decision="repair",
                    reason="Out of scope",
                    edits=[dict(field="stem", start=1, end=1, operation="suggest", replacement="changed")],
                ), {}
            return dict(decision="pass", edits=[], reason="Answer only"), {}

        monkeypatch.setattr(ai.ai_provider, "generate", scoped)
        assert ai.run_next()
        db.refresh(task)
        assert task.error_code == "invalid_result" and not task.results
        assert task.units[0]["output_schema"]["$defs"]["Edit"]["properties"]["field"]["enum"] == [field]
        assert c.get(path + "/" + str(base["id"])).json()["current"] == base["id"]
    assert ai.run_next()
    latest = c.get(path + "?state=review").json()["items"][0]
    assert any(i["code"] == "requested_review" for i in latest["issues"])
    if field:
        assert calls == [{field: base["draft"][field]}] * 2
        assert c.get(path + "/" + str(latest["id"])).json()["draft"] == base["draft"]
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


def test_replayed_review_resumes_and_formats_only_current_draft(admin_client, db, monkeypatch):
    from sqlalchemy import update

    from app import ai_prompts
    from app.ai_models import Dispatch
    from app.v2_models import ImportReview

    c = admin_client
    jid = start(c, db, monkeypatch, python=True)
    original = c.get(f"/api/v2/import/{jid}/review").json()
    original_drafts = db.get(ImportReview, jid).drafts
    (protected,) = db.get(ImportJob, jid).result_ids
    original_content = c.get(f"/api/content/{protected}").json()
    original_format = db.scalar(select(AIJob).where(AIJob.kind == "format"))
    c.post(f"/api/ai/jobs/{original_format.id}/pause").raise_for_status()
    source = db.scalar(select(AIJob).where(AIJob.kind == "extract"))
    at = f"/api/v3/imports/{jid}/units/{source.id}/0"
    plan = c.get(at).json()["replay"]["followup"]
    receipt = c.post(at + "/replay", json=dict(expected=plan["expected"], followup=True))
    receipt.raise_for_status()
    target = receipt.json()["import_id"]
    review_url = f"/api/v2/import/{target}/review"
    assert target != jid and ai.run_next()
    version = ai_config.read_private(db, "ai_prompt_active", {})
    change = ai_prompts.save_version(db, "markdown_repair", "Updated prompt", [])
    ai_config.put_private(db, "ai_prompt_active", {**version, "markdown_repair": change.id})
    db.commit()
    audit = db.scalar(select(AIJob).where(AIJob.kind == "import_audit"))
    calls = []
    snippet = "def f():\n    if True:\n        return 1"

    def respond(profile, prompt, unit, **kwargs):
        if "candidates" in unit:
            calls.append("audit")
            if len(calls) == 1:
                raise ai.ai_provider.ProviderError("http_502")
            return dict(verdicts=[
                dict(id=row["id"], decision="accept", reason="Source matches") for row in unit["candidates"]
            ]), {}
        assert unit["fields"]["stem"] == snippet
        assert prompt["id"] == version["markdown_repair"] != change.id
        calls.append("format")
        return dict(
            decision="repair",
            reason="Preserve Python indentation",
            edits=[dict(field="stem", start=1, end=3, operation="wrap_code", language="python")],
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    assert ai.run_next()
    db.refresh(audit)
    assert audit.error_code == "result_unknown"
    ready = c.get(review_url).json()
    rows = [
        {key: row[key] for key in ("id", "title", "question_block_ids", "answer_block_ids", "answer", "tags")}
        for row in ready["drafts"]
    ]
    rows[1]["title"] = "Owner edited the second question"
    c.patch(review_url, json=dict(expected_draft_revision=ready["version"], drafts=rows)).raise_for_status()
    c.post(
        f"/api/v3/ai/jobs/{audit.id}/resend",
        json=dict(attempt=audit.attempt, confirm_possible_charge=True),
    ).raise_for_status()
    assert not ai.run_next()
    db.execute(update(Dispatch).where(Dispatch.job_id == audit.id).values(expires=0))
    db.commit()
    assert ai.run_next() and ai.run_next() and not ai.run_next()
    assert calls == ["audit", "audit", "format"]
    finished = c.get(review_url).json()
    checked, edited = finished["drafts"]
    assert checked["audit"]["decision"] == "accept" and checked["format_state"] == "passed"
    assert checked["formatted_stem"] == md.wrap(snippet, "python")
    assert edited["title"] == rows[1]["title"] and not edited.get("audit")
    assert c.get(f"/api/import/{target}").json()["result_ids"] == []
    assert c.get(f"/api/v2/import/{jid}/review").json() == original
    committed = c.post(
        f"/api/import/{target}/confirm",
        json=dict(
            expected_draft_revision=finished["version"],
            idempotency_key=str(uuid4()),
            items=[dict(draft_id=checked["id"], action="create_question")],
        ),
    )
    committed.raise_for_status()
    (saved,) = committed.json()["created_question_ids"]
    assert c.get(f"/api/content/{saved}").json()["body"] == md.wrap(snippet, "python")
    assert db.get(ImportReview, jid, populate_existing=True).drafts == original_drafts
    assert c.get(f"/api/content/{protected}").json() == original_content


def test_page_reanalysis_keeps_owner_edits_and_never_auto_commits(admin_client, db, monkeypatch):
    c = admin_client
    jid = start(c, db, monkeypatch)
    path = f"/api/v3/imports/{jid}"
    review = f"/api/v2/import/{jid}/review"
    row = c.get(path + "/format?state=waiting").json()["items"][0]
    url = path + "/format/" + str(row["id"])
    detail = c.get(url).json()
    c.post(
        url + "/adopt",
        json=dict(
            expected_revision=detail["expected_revision"],
            current=detail["current"],
            stem="我的题干",
            answer="我的校对答案",
            acknowledge=True,
        ),
    ).raise_for_status()
    before = c.get(review).json()
    config = c.get("/api/ai/config").json()
    data = dict(
        document_version=before["document_version"],
        expected_revision=before["version"],
        first_page=1,
        last_page=1,
        model_id="m",
        profile=config["active_profiles"]["m"],
        mode="standard",
        operation="test-reanalysis",
    )
    assert c.post(path + "/reanalyze", json={**data, "profile": "0" * 64}).status_code == 409
    assert (
        c.post(f"/api/v2/import/{jid}/analyze", json={"expected_revision": before["version"]}).status_code
        == 409
    )
    result = c.post(path + "/reanalyze", json=data)
    result.raise_for_status()
    copy = result.json()["import_id"]
    assert copy != jid and c.post(path + "/reanalyze", json=data).json() == result.json()

    def respond(profile, prompt, unit, **kw):
        if "primary_block_ids" in unit:
            return {"questions": [{"question": unit["primary_block_ids"][0]}]}, {}
        return {"decision": "pass", "reason": "ok", "edits": []}, {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    for _ in range(4):
        if not ai.run_next():
            break
    after = c.get(review).json()
    assert after["drafts"] == before["drafts"] and after["version"] == before["version"]
    assert after["drafts"][0]["formatted_stem"] == "我的题干"
    assert c.get(f"/api/v2/import/{copy}/review").json()["drafts"]
    assert c.get(f"/api/import/{copy}").json()["result_ids"] == []
    assert c.get(f"/api/import/{jid}").json()["analysis_copies"] == [copy]


def test_ocr_retry_protects_manual_text_before_question_review(admin_client):
    c = admin_client
    jid = c.post("/api/import", files={"file": ("saved.txt", b"Original")}).json()["id"]
    process_job(jid)
    path = f"/api/import/{jid}"
    assert c.patch(path, json={"corrected_text": "人工修订"}).json()["retry_as_new"]
    child = c.post(path + "/retry", json={}).json()["id"]
    assert child != jid and c.post(path + "/retry", json={}).json()["id"] == child
    process_job(child)
    assert c.get(path).json()["corrected_text"] == "人工修订"


def test_reclassify_requires_consent_and_current_revision_reuses_aliases(admin_client, db, monkeypatch):
    from app.common import taxonomy_key
    from app.models import Category, CategoryAlias, Tag
    from app.v2_models import ImportReview

    c = admin_client
    jid = start(c, db, monkeypatch)
    monkeypatch.setattr(
        ai.ai_provider,
        "generate",
        lambda *a, **k: ({"decision": "review", "edits": [], "reason": "review"}, {}),
    )
    assert ai.run_next()
    db.expire_all()
    review = db.get(ImportReview, jid)
    original = review.drafts[0]
    category = Category(name="计算机网络")
    db.add(category)
    db.flush()
    db.add(CategoryAlias(key=taxonomy_key("网络"), name="网络", category_id=category.id))
    db.add(Tag(name="传输控制", aliases=["TCP"]))
    db.commit()
    path = f"/api/v3/imports/{jid}/classify"
    data = dict(
        candidate=original["id"],
        revision=review.version,
        profile=c.get("/api/ai/config").json()["active_profiles"]["m"],
        operation="request-1",
    )
    assert c.post(path, json={**data, "profile": "0" * 64}).status_code == 409
    first = c.post(path, json=data).json()["job_id"]
    assert c.post(path, json=data).json()["job_id"] == first
    second = c.post(path, json={**data, "operation": "request-2"}).json()["job_id"]

    def respond(profile, prompt, unit, **kw):
        assert ["网络", category.id] in unit["aliases"]
        assert "source" not in unit and "image_jpeg" not in unit
        return dict(
            category_id=None,
            new_category="网络",
            tags=["TCP", "传输控制"],
            certainty="review",
            rationale="test",
        ), {}

    monkeypatch.setattr(ai.ai_provider, "generate", respond)
    assert ai.run_next() and ai.run_next()
    db.refresh(review)
    assert review.drafts[0] == original
    endpoint = path + f"/{first}/adopt"
    result = c.post(endpoint)
    assert result.json() == dict(category_id=category.id, tags=["传输控制"])
    assert c.post(endpoint).json() == result.json()
    assert c.post(path + f"/{second}/adopt").status_code == 409
    db.refresh(review)
    after = review.drafts[0]
    assert after["category_id"] == category.id and after["tags"] == ["传输控制"]
    assert all(
        after[k] == original[k]
        for k in ("title", "answer", "format_id", "question_block_ids", "answer_block_ids")
    )
    assert not db.scalar(select(Category).where(Category.name == "网络"))


def test_existing_question_preview_private_and_versioned(admin_client, db):
    c = admin_client
    raw = "int* p = new int(10);\ndelete p;\ncout << *p;"
    q = c.post(
        "/api/content", json=dict(kind="question", title="Find the bug", body=raw, answer="ReadonlyArray<T>")
    ).json()
    qid = q["id"]
    personal = c.post(f"/api/v3/answers/{qid}", json=dict(kind="personal", label="私人", body_md=raw))
    personal.raise_for_status()
    path = f"/api/v3/questions/{qid}/format"
    before = c.get(path).json()
    assert before["source"] == raw and before["draft"] == "```cpp\n" + raw + "\n```"
    assert len(before["entries"]) == 1 and before["entries"][0]["kind"] == "source"
    assert c.get(f"/api/content/{qid}").json()["version"] == before["version"]
    body = dict(entry=0, expected=before["expected"])
    assert c.post(path, json={**body, "expected": "0" * 64}).status_code == 409
    c.post(path, json=body).raise_for_status()
    assert c.get(path).json()["version"] == before["version"] + 1
    history = c.get(f"/api/content/{qid}/revisions").json()["items"]
    assert history[0]["reason"] == "format" and history[1]["snapshot"]["body"] == raw
    eid = before["entries"][0]["id"]
    answer = c.get(path, params={"entry": eid}).json()
    assert answer["draft"] == "`ReadonlyArray<T>`"
    c.post(path, json=dict(entry=eid, expected=answer["expected"])).raise_for_status()
    rows = c.get(f"/api/answers/{qid}").json()["entries"]
    private = next(r for r in rows if r["answer_type"] == "personal")
    assert private["current"]["body_md"] == raw
    assert c.get(path, params={"entry": private["id"]}).status_code == 404
    assert next(r for r in rows if r["id"] == eid)["current_revision"] == 2
    assert not db.scalar(select(AIJob))


@pytest.mark.parametrize("outcome", ["adopt", "edited_before", "edited_during", "manual"])
def test_published_format_replays_one_saved_field_without_overwriting(admin_client, db, monkeypatch, outcome):
    from app.answer_models import AnswerEntry, AnswerRevision
    from app.v2_models import FormatRevision, QuestionDocumentSource

    c = admin_client
    jid = import_example(c, db, "What does the function do?\nIt returns a value.")
    seen = []
    raw = "def result():\n    return 1"
    other = "My edited source answer"
    changed = "I edited this on another device."

    def extract(profile, prompt, unit, **kwargs):
        first, second = unit["primary_block_ids"]
        return dict(questions=[dict(
            question=first, answers=[dict(start=second, end=second)], new_category="Python",
            certainty="high", rationale="Source-backed example",
        )]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next()
    db.expire_all()
    qid, = db.get(ImportJob, jid).result_ids
    revision = db.scalar(select(FormatRevision).where(FormatRevision.question_id == qid))
    path = f"/api/v3/imports/{jid}/format/{revision.id}/published-recheck"
    question_path = f"/api/content/{qid}"
    source_id = db.scalar(select(QuestionDocumentSource.id).where(QuestionDocumentSource.question_id == qid))
    entry = db.scalar(select(AnswerEntry).where(AnswerEntry.question_id == qid))
    assert entry and entry.answer_type == "source"
    assert len(db.scalars(select(AnswerRevision)).all()) == 1

    def edit_question(session, body):
        from app.content import update_content
        from app.schemas import ContentPatch

        q = session.get(Content, qid)
        update_content(session, q, ContentPatch(body=body, version=q.version))
        session.commit()

    edit_question(db, other)
    response = c.post(
        f"/api/answers/{qid}/entries/{entry.id}/revisions",
        json=dict(expected_revision=entry.current_revision, body_md=raw),
    )
    response.raise_for_status()
    plan = c.get(path + "?field=answer").json()
    assert plan["saved"]["source"] == raw and not plan["history"]
    params = dict(field="answer", expected=plan["expected"], profile=plan["model"]["profile"], operation="manual-check-001")
    check = c.post(path, json=params)
    check.raise_for_status()
    task = check.json()["job_id"]
    assert c.post(path, json=params).json() == check.json()
    assert c.post(path, json={**params, "operation": "another-request"}).status_code == 409

    def replace_answer():
        with ai.SessionLocal() as tx:
            from app.answers import edit_revision, get_entry

            e, r = get_entry(tx, qid, entry.id)
            edit_revision(tx, e, r, e.current_revision, dict(body_md=changed))
            tx.commit()

    if outcome == "edited_before":
        replace_answer()

    def format_only(profile, prompt, unit, **kwargs):
        assert unit["fields"] == {"answer": raw} and other not in str(unit)
        assert "send_tables" not in unit
        seen.append("format")
        if outcome == "edited_during":
            replace_answer()
        edit = dict(field="answer", start=1, end=2, operation="wrap_code", language="python")
        if outcome == "manual":
            edit.update(operation="suggest", replacement="def result():\n    return 2")
        return dict(decision="repair", reason="Review supplied answer only", edits=[edit]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", format_only)
    assert ai.run_next() and not ai.run_next()
    history, = c.get(path + "?field=answer").json()["history"]
    assert history["superseded"] == (outcome.startswith("edited"))
    assert history["status"] == ("failed" if outcome == "edited_before" else "completed")
    assert seen == ([] if outcome == "edited_before" else ["format"])
    assert c.get(question_path).json()["body"] == other
    assert c.get(path + "?field=answer").json()["saved"]["source"] == (changed if outcome.startswith("edited") else raw)
    result_path = path + f"/{task}/adopt"
    if outcome == "adopt":
        assert history["proposal"]["applicable"]
        assert c.post(result_path, json={}).json() == {"saved": True}
        assert c.post(result_path, json={}).json() == {"saved": True}
        saved = c.get(path + "?field=answer").json()
        assert saved["saved"]["source"] == md.wrap(raw, "python")
        assert saved["history"][0]["applied"]
        assert saved["saved"]["version"] == 3
    else:
        assert c.post(result_path, json={}).status_code == 409
    db.expire_all()
    assert db.get(QuestionDocumentSource, source_id).answer_block_ids == revision.source["answer_blocks"]
    assert c.get(f"/api/v3/imports/{jid}/format").json()["counts"] == dict(passed=1, review=0, waiting=0)


def test_published_rst_code_keeps_raw_directive_and_markdown_language(admin_client, db, monkeypatch):
    from app.answer_models import AnswerRevision

    code = "    SELECT id\n      FROM items;"
    source = f"The query is:\n\n.. code-block:: sql\n\n{code}\n\nIt lists every id."
    jid = import_example(admin_client, db, "Which query lists every ID?\n\n" + source)

    def extract(profile, prompt, unit, **kwargs):
        first, second, *remaining = unit["primary_block_ids"]
        return dict(questions=[dict(
            question=first, answers=[dict(start=second, end=remaining[-1])],
            new_category="SQL", certainty="high", rationale="Source-backed example",
        )]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next()
    db.expire_all()
    (question_id,) = db.get(ImportJob, jid).result_ids
    answer = db.scalar(select(AnswerRevision))
    assert db.get(Content, question_id).visibility == "private"
    assert answer.body_md == f"The query is:\n\n{md.wrap(code, 'sql')}\n\nIt lists every id."
    assert ".. code-block:: sql" in answer.provenance["raw_text"]
    assert code in answer.provenance["raw_text"]


def test_shared_markdown_definitions_keep_question_links_and_original_source(admin_client, db, monkeypatch):
    import io
    import zipfile

    from app.answer_models import AnswerRevision
    from app.document_ir import read_ir
    from app.v2_models import ImportReview, QuestionDocumentSource

    target = '[guide]: <https://example.org/guide>\n  "Original title"'
    raw = "Read [the guide][guide]."
    second = "See [guide][] for the details."
    fence = "```markdown\n[guide]: https://example.org/in-code\n```"
    source = (
        f"### How do scopes work?\n\n{raw}\n\n{fence}\n\n"
        f"### What about nested scopes?\n\n{second}\n\n"
        f"{target}\n[unused]: https://example.org/unused\n\n<!-- vim: set textwidth=0: -->"
    )
    jid = import_example(admin_client, db, source)

    def extract(profile, prompt, unit, **kwargs):
        ids = unit["primary_block_ids"]
        texts = {line: bid for bid, line in unit["blocks"]}
        return dict(questions=[
            dict(question=ids[0], answers=[dict(start=ids[1], end=texts["```"])],
                 new_category="Scope", certainty="high", rationale="The question asks about scopes"),
            dict(question=texts["### What about nested scopes?"], answers=[dict(start=texts[second], end=ids[-1])],
                 new_category="Scope", certainty="high", rationale="The question asks about scopes"),
        ]), {}

    monkeypatch.setattr(ai.ai_provider, "generate", extract)
    assert ai.run_next()
    db.expire_all()
    ir = read_ir(db, jid)
    blocks = {b["id"]: b["raw_text"] for b in ir["blocks"]}
    ids = db.get(ImportJob, jid).result_ids
    assert len(ids) == 2, (
        [(job.kind, job.status, job.error_code) for job in db.scalars(select(AIJob))],
        db.get(ImportReview, jid).drafts if db.get(ImportReview, jid) else None,
    )
    assert [a.body_md for a in db.scalars(select(AnswerRevision).order_by(AnswerRevision.id))] == [
        raw + "\n\n" + fence + "\n\n" + target, second + "\n\n" + target,
    ]
    for a in db.scalars(select(AnswerRevision)):
        assert target not in a.provenance["raw_text"]
        assert "\n".join(blocks[i] for i in a.provenance["reference_block_ids"]) == target
        assert not md.check_many([{"stem": "", "answer": a.body_md}])[0]
    sources = db.scalars(select(QuestionDocumentSource)).all()
    assert all(s.citations[0]["text"] == target for s in sources)
    assert {blocks[r["id"]] for r in db.get(ImportReview, jid).ignored if r["reason"] == "markdown_reference"} == {
        *target.splitlines(), "[unused]: https://example.org/unused", "<!-- vim: set textwidth=0: -->",
    }
    result = admin_client.get(f"/api/v3/imports/{jid}/export")
    assert result.status_code == 200
    with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
        exported = [archive.read(name).decode() for name in archive.namelist() if name.endswith(".md")]
    assert len(exported) == 2 and all(target in text and "[unused]" not in text for text in exported)


def test_reference_layout_respects_actual_markdown_and_security():
    text = (
        "[guide]: https://example.org/first\n\nSee [guide].\n\n"
        "```markdown\n[guide]: https://example.org/fenced\n```\n\n"
        "[guide]: https://example.org/duplicate\n[two]: https://example.org/two"
    )
    result, = md.render([dict(value=text, document_references=True)])
    assert result == {"layout": [[9, 9], [10, 10]], "uses": []}
    issues = md.check_many([
        dict(stem="", answer="[go][doc]\n\n[doc]: javascript:alert"),
        dict(stem="", answer="![image][doc]\n\n[doc]: https://example.org/image.png"),
    ])
    assert ["unsafe_link", "image_source"] == [problems[0]["code"] for problems in issues]
