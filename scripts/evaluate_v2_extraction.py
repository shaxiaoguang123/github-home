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


def score(predictions, blocks, anchors):
    index = {b["id"]: i for i, b in enumerate(blocks)}
    keys = [key for key in anchors if key in index]
    if not keys:
        raise ValueError("No gold question starts in selected range")
    gold = {a: {b["id"] for b in blocks[index[a] + 1 : index[z]]} for a, z in zip(keys, keys[1:])}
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
    return {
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
        "answer_f1": 2 * tp / (total_claims + total_expected) if total_claims + total_expected else None,
    }


def read(path):
    return json.loads(path.read_text())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ir", type=Path, required=True)
    p.add_argument(
        "--gold", type=Path, required=True, help="Whitespace-separated source block IDs in document order"
    )
    p.add_argument("--structured", type=Path, required=True)
    p.add_argument("--plain", type=Path, required=True)
    p.add_argument(
        "--units", type=Path, required=True, help="JSON array of original unit primary_block_ids lists"
    )
    a = p.parse_args()
    c = read(a.structured)
    start, end = c["range"]
    blocks = [b for b in read(a.ir)["blocks"] if start <= b["page"] <= end]
    by_id = {b["id"]: b for b in blocks}
    gold = a.gold.read_text().split()
    if len(gold) != len(set(gold)):
        raise ValueError("Duplicate gold anchors")
    original = "\n".join(b["raw_text"] for b in blocks)
    methods = {"A": score(map_text(split_document(original, "numbered"), blocks), blocks, gold)}
    plain = read(a.plain)
    units = read(a.units)
    if len(units) != len(plain) or any(row is None for row in plain):
        raise ValueError("Plain-model run incomplete")
    predictions = []
    for unit, r in zip(units, plain, strict=True):
        predictions += map_text(r.get("questions", []), [by_id[k] for k in unit])
    methods["B"] = score(predictions, blocks, gold)
    methods["B_usage"] = {
        "calls": len(plain),
        "failed": sum("error" in r for r in plain),
        "known_tokens": sum((r.get("usage", {}).get("tokens") or 0) for r in plain),
        "known_latency_s": round(sum(r.get("usage", {}).get("latency_ms", 0) for r in plain) / 1000, 1),
    }
    if c["status"] == "completed":
        methods["C"] = score([(r["id"], r["answer_block_ids"]) for r in c["drafts"]], blocks, gold)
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
