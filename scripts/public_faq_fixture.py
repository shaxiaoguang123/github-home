"""Freeze human-authored FAQ source lines before measuring any model output."""

import hashlib
import json
from collections import defaultdict
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

MANIFEST = Path(__file__).resolve().parents[1] / "docs/testing/PUBLIC_FAQ_FIXTURES.json"


def faq_manifest():
    return json.loads(MANIFEST.read_text())


def text_digest(located_text):
    return hashlib.sha256(
        json.dumps(list(located_text), ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def load_fixture(name, path):
    fixture = faq_manifest()[name]
    raw = path.read_bytes()
    if fixture.get("word_text_sha256"):
        with ZipFile(BytesIO(raw)) as archive:
            main = archive.getinfo("word/document.xml")
            if main.file_size > 8_000_000 or hashlib.sha256(archive.read(main)).hexdigest() != fixture["import_sha256"]:
                raise ValueError("Only the frozen Word FAQ body is allowed")
        return fixture["filename"], raw, fixture
    if hashlib.sha256(raw).hexdigest() != fixture["source_sha256"]:
        raise ValueError("Only the frozen upstream FAQ source is allowed")
    lines = raw.decode("utf-8").splitlines()
    body = ("\n".join(lines[fixture["first"] - 1 : fixture["last"]]) + "\n").encode()
    if hashlib.sha256(body).hexdigest() != fixture["import_sha256"]:
        raise ValueError("FAQ excerpt changed")
    return fixture["filename"], body, fixture


def bind_reference(fixture, raw, blocks):
    word_text = fixture.get("word_text_sha256")
    location = "paragraph" if word_text else "line"
    located = [(b[location], b["raw_text"]) for b in blocks]
    if word_text:
        if text_digest(located) != word_text:
            raise ValueError("The import parser did not preserve the frozen Word paragraphs")
    else:
        original = [(line, text) for line, text in enumerate(raw.decode().splitlines(), 1) if text.strip()]
        if original != located:
            raise ValueError("The import parser did not preserve the frozen FAQ text and line positions")
    excluded = set(fixture["excluded_lines"])
    by_line = {b[location] + fixture["first"] - 1: b["id"] for b in blocks}
    refs = [bid for line, bid in by_line.items() if line in excluded]

    def range_ids(span):
        return [
            by_line[line] for line in range(span[0], span[1] + 1) if line not in excluded and line in by_line
        ]

    cases = [
        dict(
            id=item["id"], stem=range_ids(item["stem"]), answer=range_ids(item["answer"]),
            **{key: item[key] for key in ("category", "category_aliases") if key in item},
        )
        for item in fixture["cases"]
    ]
    all_claims = [bid for case in cases for part in ("stem", "answer") for bid in case[part]]
    if (
        any(not c["stem"] or not c["answer"] for c in cases)
        or len(all_claims) != len(set(all_claims))
        or set(all_claims + refs) != set(by_line.values())
    ):
        raise ValueError("The frozen reference must account for each block exactly once")
    spacing = fixture.get("chapter_spacing_lines", [])
    text_by_line = {b[location] + fixture["first"] - 1: b["raw_text"] for b in blocks}
    if spacing and (
        word_text or any(line in excluded or text_by_line.get(line) != "<br><br>" for line in spacing)
    ):
        raise ValueError("The reviewed chapter spacing no longer matches the frozen source")
    return {**fixture, "cases": cases, "reference_only": refs, "chapter_spacing": [by_line[line] for line in spacing]}


def without_chapter_spacing(gold):
    """A supplementary scoring view; keep the initially frozen author ranges unchanged."""
    spacing = set(gold["chapter_spacing"])
    return {
        **gold,
        "reference_only": [*gold["reference_only"], *spacing],
        "cases": [{**case, "answer": [bid for bid in case["answer"] if bid not in spacing]} for case in gold["cases"]],
    }


def faq_passed(score):
    return (
        min(score["precision"], score["recall"], score["answer_accuracy"]) >= 0.95
        and score["automatic_rate"] >= 0.90
        and not (score["reference_leaks"] or score["stored_inexact"] or score["stored_duplicates"])
    )


def score_faq(gold, rows):
    by_anchor = defaultdict(list)
    for row in rows:
        by_anchor[row[0][0] if row[0] else None].append(row)
    results = []
    for case in gold["cases"]:
        matching = by_anchor[case["stem"][0]]
        stems = [r for r in matching if r[0] == case["stem"]]
        pairs = [r for r in stems if r[1] == case["answer"]]
        category = case.get("category", gold["category"])
        aliases = {key.casefold() for key in case.get("category_aliases", gold.get("category_aliases", []))}
        results.append(
            dict(
                id=case["id"],
                anchors=len(matching),
                stem=bool(stems),
                answer=bool(pairs),
                category=any(r[3] == category or r[3].casefold() in aliases for r in stems),
                canonical_category=any(r[3] == category for r in stems),
                stored_exact=sum(r[2] for r in pairs),
            )
        )
    expected, extracted = len(results), len(rows)
    stems = sum(r["stem"] for r in results)
    answers = sum(r["answer"] for r in results)
    automatic = sum(r["stored_exact"] > 0 for r in results)
    stored = sum(r[2] for r in rows)
    reference_leaks = sum(bool(set(q + a).intersection(gold["reference_only"])) for q, a, *_ in rows)
    return dict(
        expected=expected,
        extracted=extracted,
        detected=sum(r["anchors"] > 0 for r in results),
        stem_exact=stems,
        answer_exact=answers,
        category_exact=sum(r["category"] for r in results),
        canonical_category_exact=sum(r["canonical_category"] for r in results),
        stored=stored,
        stored_exact=automatic,
        stored_inexact=stored - sum(r["stored_exact"] for r in results),
        stored_duplicates=sum(max(0, r["stored_exact"] - 1) for r in results),
        reference_leaks=reference_leaks,
        precision=stems / extracted if extracted else 0,
        recall=stems / expected,
        answer_accuracy=answers / expected,
        automatic_rate=automatic / expected,
        cases=results,
    )
