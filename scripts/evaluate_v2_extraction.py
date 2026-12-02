"""Score local extraction artifacts without model calls or printing source material."""

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.imports import split_document  # noqa: E402


def normalized(text):
    text = unicodedata.normalize("NFKC", text)
    return re.sub(r"[\s\u200b\ufeff]+", "", text)


def title_key(text):
    return re.sub(r"^(?:>>)?\d{1,4}[.、)）]", "", normalized(text))


def map_text(rows, blocks):
    # Only observable, verbatim source lines qualify. Never infer a block from gold ownership.
    pairs = []
    for n, row in enumerate(rows):
        title = title_key(row.get("title", ""))
        candidates = [i for i, b in enumerate(blocks) if title_key(b["raw_text"]) == title]
        if not candidates and len(title) >= 8:
            candidates = [
                i
                for i, b in enumerate(blocks)
                if len(title_key(b["raw_text"])) >= 8
                and title.startswith(title_key(b["raw_text"]))
                and title in title_key("".join(v["raw_text"] for v in blocks[i : i + 3]))
            ]
        anchor = candidates[0] if len(candidates) == 1 else None
        ids = []
        cursor = anchor + 1 if anchor is not None else 0
        for line_no, line in enumerate(row.get("answer", "").splitlines()):
            value = normalized(line)
            if not value:
                continue
            i = next(
                (i for i in range(cursor, len(blocks)) if normalized(blocks[i]["raw_text"]) == value), None
            )
            if i is None:
                ids.append(f"unmatched:{n}:{line_no}")
            else:
                ids.append(blocks[i]["id"])
                cursor = i + 1
        pairs.append((blocks[anchor]["id"] if anchor is not None else None, ids))
    return pairs


def score(predictions, blocks, anchors, answer_gold=None):
    index = {b["id"]: i for i, b in enumerate(blocks)}
    keys = [key for key in anchors if key in index]
    if not keys:
        raise ValueError("No gold question starts in selected range")
    gold = (
        {a: {b["id"] for b in blocks[index[a] + 1 : index[z]]} for a, z in zip(keys, keys[1:])}
        if answer_gold is None
        else answer_gold
    )
    predicted = {}
    others = []
    matched = set()
    for key, claims in predictions:
        if key in keys and key not in matched:
            matched.add(key)
            if key in gold:
                predicted[key] = set(claims)
        else:
            others.extend(claims)
    tp = sum(len(ids & predicted.get(k, set())) for k, ids in gold.items())
    total_claims = sum(map(len, predicted.values())) + len(others)
    total_expected = sum(map(len, gold.values()))
    pages = {b["id"]: b["page"] for b in blocks}
    cross = [k for k, ids in gold.items() if any(pages[k] != pages[i] for i in ids)]
    code_ids = {b["id"] for b in blocks if b.get("kind") == "code"}
    owners = {bid: qid for qid, claims in gold.items() for bid in claims}
    by_id = {b["id"]: b for b in blocks}
    omissions = Counter()
    for qid, claims in gold.items():
        for bid in claims - predicted.get(qid, set()):
            b = by_id[bid]
            raw = b["raw_text"].strip()
            if raw.isdecimal():
                kind = "numeric_only"
            elif raw in ("•", "◦", "▪", "●", "○", "·", "‣", "⁃") or re.fullmatch(r"\d+[.、)）]", raw):
                kind = "list_marker_only"
            elif b.get("kind") == "code":
                kind = "code"
            else:
                kind = "text"
            omissions[kind] += 1
    return {
        "omissions": dict(omissions),
        "blocks_assigned_to_a_different_scored_answer": sum(
            bid in owners and owners[bid] != key for key, ids in predicted.items() for bid in ids
        ),
        "code_gold": sum(len(ids & code_ids) for ids in gold.values()),
        "code_assigned_correctly": sum(
            len(ids & code_ids & predicted.get(k, set())) for k, ids in gold.items()
        ),
        "titles": len(predictions),
        "correct_titles": len(matched),
        "gold_titles": len(keys),
        "answer_tp": tp,
        "answer_fp": total_claims - tp,
        "answer_fn": total_expected - tp,
        "cross_complete": sum(predicted.get(k, set()) == gold[k] for k in cross),
        "cross_gold": len(cross),
        "answer_exact": sum(k in predicted and predicted[k] == ids for k, ids in gold.items()),
        "answer_scored": len(gold),
        "title_insertions_or_deletions": len(keys) + len(predictions) - 2 * len(matched),
        "answer_block_insertions_or_deletions": total_claims + total_expected - 2 * tp,
        "answer_f1": 2 * tp / (total_claims + total_expected) if total_claims + total_expected else None,
    }


def proposal_score(drafts, blocks, keys, answer_gold=None):
    offsets = {b["id"]: i for i, b in enumerate(blocks)}
    keys = [key for key in keys if key in offsets]
    gold = answer_gold
    if gold is None:
        gold = {a: {b["id"] for b in blocks[offsets[a] + 1 : offsets[z]]} for a, z in zip(keys, keys[1:])}
    predicted = []
    by_reason = Counter()
    correct = wrong = unscored = 0
    for draft in drafts:
        qid = draft["id"]
        claims = list(draft["answer_block_ids"])
        for suggestion in draft.get("gap_suggestions", []):
            ids = suggestion["block_ids"]
            by_reason[suggestion["reason"]] += len(ids)
            if suggestion["reason"] not in ("inside_answer", "before_next_question"):
                continue
            claims.extend(ids)
            if qid not in gold:
                unscored += len(ids)
            else:
                correct += sum(b in gold[qid] for b in ids)
                wrong += sum(b not in gold[qid] for b in ids)
        predicted.append((qid, claims))
    simulated = score(predicted, blocks, keys, gold)
    return {
        "blocks_by_reason": dict(by_reason),
        "suggested_correct": correct,
        "suggested_wrong": wrong,
        "suggested_unscored": unscored,
        "cross_complete_if_accepted": simulated["cross_complete"],
        "cross_gold": simulated["cross_gold"],
        "answer_fn_if_accepted": simulated["answer_fn"],
        "answer_fp_if_accepted": simulated["answer_fp"],
    }


def read_gold(path, ir, blocks):
    text = path.read_text().strip()
    if not text.startswith("{"):
        anchors = text.split()
        if len(anchors) != len(set(anchors)):
            raise ValueError("Duplicate gold anchors")
        return anchors, None, {}
    labels = json.loads(text)
    if any(labels[k] != ir[k] for k in ("document_version", "file_sha256")):
        raise ValueError("Gold refers to a different document snapshot")
    allowed = {b["id"] for b in blocks}
    anchors, answers, stems, used = [], {}, {}, set()
    for q in labels["questions"]:
        key, claims = q["id"], q["answer_block_ids"]
        stem = q.get("question_block_ids", [key])
        if not stem or stem[0] != key:
            raise ValueError("Gold question must start at its anchor")
        selected = [*stem, *(claims or [])]
        if "question_block_ids" in q:
            stems[key] = stem
        if len(set(selected)) != len(selected) or used.intersection(selected) or not set(selected) <= allowed:
            raise ValueError("Unknown or multiply owned gold block")
        used.update(selected)
        anchors.append(key)
        if claims is not None:
            answers[key] = set(claims)
    return anchors, answers, stems


def read(path):
    return json.loads(path.read_text())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ir", type=Path, required=True)
    p.add_argument(
        "--gold",
        type=Path,
        required=True,
        help="Ordered title IDs or snapshot-bound JSON with explicit answer IDs",
    )
    p.add_argument("--structured", type=Path, required=True)
    p.add_argument("--plain", type=Path)
    p.add_argument("--units", type=Path, help="JSON array of original unit primary_block_ids lists")
    a = p.parse_args()
    c = read(a.structured)
    start, end = c["range"]
    ir = read(a.ir)
    if c.get("document_version", ir["document_version"]) != ir["document_version"]:
        raise ValueError("Results and IR refer to different document snapshots")
    blocks = [b for b in ir["blocks"] if start <= b["page"] <= end]
    by_id = {b["id"]: b for b in blocks}
    gold, answer_gold, stems = read_gold(a.gold, ir, blocks)
    original = "\n".join(b["raw_text"] for b in blocks)
    methods = {"A": score(map_text(split_document(original, "numbered"), blocks), blocks, gold, answer_gold)}
    if bool(a.plain) != bool(a.units):
        p.error("--plain and --units must be supplied together")
    if a.plain:
        plain = read(a.plain)
        units = read(a.units)
        if len(units) != len(plain) or any(row is None for row in plain):
            raise ValueError("Plain-model run incomplete")
        predictions = []
        for unit, r in zip(units, plain, strict=True):
            predictions += map_text(r.get("questions", []), [by_id[k] for k in unit])
        methods["B"] = score(predictions, blocks, gold, answer_gold)
        methods["B_usage"] = {
            "calls": len(plain),
            "failed": sum("error" in r for r in plain),
            "known_tokens": sum((r.get("usage", {}).get("tokens") or 0) for r in plain),
            "known_latency_s": round(sum(r.get("usage", {}).get("latency_ms", 0) for r in plain) / 1000, 1),
        }
    if c["status"] == "completed":
        methods["C"] = score(
            [(r["id"], r["answer_block_ids"]) for r in c["drafts"]], blocks, gold, answer_gold
        )
        methods["review_proposals_simulated"] = proposal_score(c["drafts"], blocks, gold, answer_gold)
        if stems:
            found = {d["id"]: d["question_block_ids"] for d in c["drafts"]}
            methods["C"]["complete_stems"] = sum(found.get(k) == v for k, v in stems.items())
            methods["C"]["scored_stems"] = len(stems)
        cited = [b for d in c["drafts"] for b in [*d["question_block_ids"], *d["answer_block_ids"]]]
        methods["C"]["cited_blocks"] = len(cited)
        methods["C"]["locatable_blocks"] = sum(bool(by_id.get(b, {}).get("regions")) for b in cited)
        methods["C"]["raw_reconstruction_mismatches"] = sum(
            d["answer"] != "\n".join(by_id[k]["raw_text"] for k in d["answer_block_ids"]) for d in c["drafts"]
        )
    methods["C_usage"] = {
        "status": c["status"],
        "calls": len(c["runs"]),
        "statuses": dict(Counter(r["status"] for r in c["runs"])),
        "known_tokens": sum(r.get("tokens") or 0 for r in c["runs"]),
        "known_latency_s": round(sum(r.get("latency_ms", 0) for r in c["runs"]) / 1000, 1),
    }
    print(json.dumps(methods, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
