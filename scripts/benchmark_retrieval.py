"""Measure Margin's private local passage search on supplied, pre-judged test data."""

import argparse
import hashlib
import json
import math
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path


def relevance(ranked, relevant):
    gains = [int(ident in relevant) for ident in ranked[:3]]
    ideal = sum(1 / math.log2(k + 2) for k in range(min(3, len(relevant))))
    return (
        sum(gains) / len(relevant),
        next((1 / rank for rank, gain in enumerate(gains, 1) if gain), 0),
        sum(gain / math.log2(rank + 1) for rank, gain in enumerate(gains, 1)) / ideal,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 20:
        parser.error("--repeats must be 1..20")
    raw = args.fixture.read_bytes()
    fixture = json.loads(raw)
    document_ids = {doc[0] for doc in fixture["documents"]}
    if not fixture["queries"] or any(
        not labels or not set(labels) <= document_ids for _, labels in fixture["queries"]
    ):
        parser.error("each query needs at least one relevant document in the supplied corpus")
    with tempfile.TemporaryDirectory(prefix="margin-search-bench-") as work:
        os.environ.update(
            WORKSPACE_DATA_DIR=work,
            DATABASE_URL=f"sqlite:///{work}/test.sqlite3",
            WORKSPACE_TESTING="1",
            OCR_WORKER_ENABLED="0",
            AI_WORKER_ENABLED="0",
        )
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from app.bootstrap import initialize_database
        from app.content import create_content
        from app.db import SessionLocal
        from app.research_sources import local_search
        from app.schemas import ContentIn

        initialize_database()
        times = []
        metrics = []
        ranks = []
        with SessionLocal() as db:
            ids = {
                create_content(db, ContentIn(kind="note", title=title, body=body)).id: fixture_id
                for fixture_id, title, body in fixture["documents"]
            }
            db.commit()
            for repeat in range(args.repeats + 1):
                for query, judgments in fixture["queries"]:
                    before = time.perf_counter()
                    rows = local_search(db, query)
                    elapsed = (time.perf_counter() - before) * 1000
                    if repeat:
                        times.append(elapsed)
                    if repeat == 1:
                        ranked = list(dict.fromkeys(ids[r["content_id"]] for r in rows))[:3]
                        metrics.append(relevance(ranked, set(judgments)))
                        ranks.append(ranked)
        times.sort()
        output = {
            "fixture_sha256": hashlib.sha256(raw).hexdigest(),
            "documents": len(ids),
            "queries": len(metrics),
            "recall_at_3": statistics.mean(m[0] for m in metrics),
            "mrr_at_3": statistics.mean(m[1] for m in metrics),
            "ndcg_at_3": statistics.mean(m[2] for m in metrics),
            "samples": len(times),
            "p50_ms": round(statistics.median(times), 3),
            "p95_ms": round(times[math.ceil(0.95 * len(times)) - 1], 3),
            "ranked_document_ids": ranks,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(output, indent=2))
        print({k: v for k, v in output.items() if k != "ranked_document_ids"})


if __name__ == "__main__":
    main()
