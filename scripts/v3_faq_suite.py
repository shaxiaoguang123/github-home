"""Run a frozen public FAQ corpus on the same application revision."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from public_faq_fixture import faq_manifest, load_fixture

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "go": "go-faq.upstream.md",
    "python": "python-design.upstream.rst",
    "git": "git-faq.c44beea.adoc",
    "sqlite": "sqlite-faq.docx",
    "js-zh": "lydia-js-zh-cain.md",
    "exercism-key": "exercism-answer-key.md",
}
SCORES = (
    "extracted",
    "stem_exact",
    "answer_exact",
    "category_exact",
    "canonical_category_exact",
    "stored_exact",
    "stored_inexact",
    "stored_duplicates",
    "reference_leaks",
    "calls",
    "reported_tokens",
    "calls_with_usage",
)


def summarize(expected, results):
    totals = dict.fromkeys(SCORES, 0)
    for row in results.values():
        for key in totals:
            totals[key] += row[key]
    questions = sum(expected.values())
    return {
        **totals,
        "expected": questions,
        "evaluated": sum(expected[name] for name in results),
        "precision": totals["stem_exact"] / totals["extracted"] if totals["extracted"] else 0,
        "recall": totals["stem_exact"] / questions,
        "answer_accuracy": totals["answer_exact"] / questions,
        "automatic_rate": totals["stored_exact"] / questions,
        "strict_gate": expected.keys() == results.keys() and all(r["strict_gate"] for r in results.values()),
    }


def read_score(log, fixture, expected):
    with log.open() as lines:
        for line in lines:
            if not line.startswith("{"):
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("case") == "public_faq":
                if (row["fixture"], row["expected"], row["provider"], row["model"]) != (
                    fixture, expected, "local-api2", "gpt-6-luna",
                ):
                    raise ValueError(f"Unexpected evaluation identity for {fixture}")
                return row
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-file", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=(1, 2, 4, 8), default=4)
    parser.add_argument("--cohort", choices=("regression", "independent", "multilingual"), default="regression")
    parser.add_argument("--audit", action="store_true", help="Enable independent review for each import")
    args = parser.parse_args()

    source_files = FILES if args.cohort == "regression" else {
        key: entry["source_filename"]
        for key, entry in faq_manifest().items() if entry.get("cohort") == args.cohort
    }
    sources = {key: (args.source_dir / value).resolve(strict=True) for key, value in source_files.items()}
    expected = {key: len(load_fixture(key, file)[2]["cases"]) for key, file in sources.items()}
    api_file = args.api_file.resolve(strict=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    clean_before = not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()
    args.evidence_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="faq-suite-", dir=args.evidence_dir.resolve()))
    print(f"Public FAQ suite {revision[:8]} under {directory}", flush=True)

    results, files = {}, {}
    for key, file in sources.items():
        folder = directory / key
        folder.mkdir(mode=0o700)
        log = folder / "pilot.log"
        print(f"{key} started ({expected[key]} questions)", flush=True)
        with log.open("w") as output:
            run = subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts/v3_import_pilot.py"), "--live-api2",
                    "--api-file", str(api_file), "--python-only", "--workers", str(args.workers),
                    "--public-faq", key, str(file), "--evidence-dir", str(folder),
                    *(["--audit"] if args.audit else []),
                ],
                stdout=output, stderr=subprocess.STDOUT, cwd=ROOT, check=False,
            )
        row = read_score(log, key, expected[key])
        if row:
            row["strict_gate"] = row["strict_gate"] and run.returncode == 0
            results[key] = row
            files[key] = {
                **{k: row[k] for k in (*SCORES, "strict_gate", "seconds", "held_reasons", "peak_in_flight", "errors")},
                **({"chapter_spacing_adjusted": row["chapter_spacing_adjusted"]} if "chapter_spacing_adjusted" in row else {}),
                "expected": expected[key],
                "exit_code": run.returncode,
            }
        else:
            files[key] = {"expected": expected[key], "exit_code": run.returncode, "strict_gate": False}
        print(key, json.dumps(files[key]), flush=True)

    clean_after = not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()
    revision_after = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    report = {
        "revision": revision,
        "clean_checkout": clean_before and clean_after and revision_after == revision,
        "workers": args.workers,
        "cohort": args.cohort,
        "audit": args.audit,
        "files": files,
        "totals": summarize(expected, results),
    }
    if any(row.get("chapter_spacing_adjusted") for row in results.values()):
        report["chapter_spacing_adjusted_totals"] = summarize(expected, {
            name: {**row, **row.get("chapter_spacing_adjusted", {})} for name, row in results.items()
        })
    (directory / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report), flush=True)
    return 0 if report["totals"]["strict_gate"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
