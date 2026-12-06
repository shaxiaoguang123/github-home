"""Assemble separately authored Exercism tasks and solutions into a pinned answer-key document."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

REVISION = "9cdb9ea4b19ab2124a3b78b473eb356173d2a3d9"
REPOSITORY = "https://github.com/exercism/python"
EXERCISES = (
    "accumulate",
    "acronym",
    "all-your-base",
    "anagram",
    "armstrong-numbers",
    "binary-search",
    "circular-buffer",
    "collatz-conjecture",
    "complex-numbers",
    "difference-of-squares",
    "etl",
    "flatten-array",
    "gigasecond",
    "grains",
    "isogram",
    "leap",
    "list-ops",
    "luhn",
    "matrix",
    "meetup",
    "nth-prime",
    "pangram",
    "perfect-numbers",
    "phone-number",
    "prime-factors",
    "raindrops",
    "reverse-string",
    "roman-numerals",
    "series",
    "space-age",
    "sum-of-multiples",
    "word-count",
)


def convert(repository, output):
    def read(path):
        return subprocess.check_output(["git", "show", f"{REVISION}:{path}"], cwd=repository)

    lines = ["## Exercises", ""]
    excluded = [1]
    samples, cases, solutions = [], [], []
    for n, slug in enumerate(EXERCISES, 1):
        root = f"exercises/practice/{slug}"
        task_path, answer_path = root + "/.docs/instructions.md", root + "/.meta/example.py"
        task, answer = read(task_path), read(answer_path)
        solutions.append(answer.decode())
        samples.append(
            dict(
                task=task_path,
                solution=answer_path,
                task_sha256=hashlib.sha256(task).hexdigest(),
                solution_sha256=hashlib.sha256(answer).hexdigest(),
            )
        )
        title = slug.replace("-", " ").capitalize()
        start = len(lines) + 1
        lines.extend([f"### {n}. {title}", ""])
        lines.extend(task.decode().removeprefix("# Instructions\n\n").splitlines())
        cases.append(dict(id=slug, stem=[start, len(lines)]))
        lines.append("")
    excluded.append(len(lines) + 1)
    lines.extend(["## Answer key", ""])
    for n in range(len(cases), 0, -1):
        answer = solutions[n - 1]
        excluded.append(len(lines) + 1)
        lines.extend([f"### {n}. {EXERCISES[n - 1].replace('-', ' ').capitalize()}", ""])
        start = len(lines) + 1
        fence = chr(96) * 3
        lines.extend([fence + "python", *answer.splitlines(), fence])
        cases[n - 1]["answer"] = [start, len(lines)]
        lines.append("")
    body = ("\n".join(lines) + "\n").encode()
    output.write_bytes(body)
    checksum = hashlib.sha256(body).hexdigest()
    return dict(
        url=f"{REPOSITORY}/tree/{REVISION}/exercises/practice",
        source=REPOSITORY,
        license=f"{REPOSITORY}/blob/{REVISION}/LICENSE",
        source_sha256=checksum,
        import_sha256=checksum,
        first=1,
        last=len(lines),
        category="Python",
        filename="exercism-answer-key.md",
        source_files=samples,
        excluded_lines=excluded,
        cases=cases,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(convert(args.repository, args.output), indent=2))
