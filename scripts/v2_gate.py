"""Run Margin acceptance gates with uv and pnpm. Artifacts stay in tmp/v2-gates."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from xml.etree.ElementTree import parse

ROOT = Path(__file__).resolve().parents[1]
GATES = {
    "baseline": ["test_workspace", "test_imports", "test_acceptance_security", "test_timezones"],
    "geometry": ["test_v2_document_geometry"],
    "migration": ["test_v2_migration"],
    "provider": ["test_v2_provider"],
    "ingestion": ["test_v2_ingestion"],
    "answers": ["test_v2_answers"],
    "projects": ["test_v2_projects"],
    "prompts": ["test_v2_prompts"],
    "security": ["test_acceptance_security", "test_v2_security"],
    "browser": [],
    "regression": [],
}


def main(gate):
    dest = ROOT / "tmp/v2-gates" / gate / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest.mkdir(parents=True)
    env = os.environ.copy()
    for key in ("DATABASE_URL", "E2E_BASE_URL", "E2E_PASSWORD", "E2E_USERNAME"):
        env.pop(key, None)
    env.update(
        WORKSPACE_DATA_DIR=str(dest / "data"),
        E2E_EVIDENCE_DIR=str(dest / "browser"),
        PYTHONPATH=str(ROOT / "backend"),
        AI_WORKER_ENABLED="1",
        FORCE_COLOR="0",
    )
    js = [shutil.which("pnpm") or "pnpm", "--dir", "frontend"]
    py = [sys.executable, "-m"]
    commands = []
    if gate != "browser":
        paths = [f"backend/tests/{name}.py" for name in GATES[gate]] or ["backend/tests"]
        commands.append(py + ["pytest", *paths, "-q", f"--junitxml={dest / 'pytest.xml'}"])
    if gate in ("baseline", "regression"):
        commands.extend(
            [
                py + ["ruff", "check", "backend"],
                js + ["typecheck"],
                js + ["lint"],
                js + ["exec", "vitest", "run", "--reporter=junit", "--outputFile", str(dest / "vitest.xml")],
            ]
        )
    if gate in ("baseline", "geometry", "browser", "regression"):
        commands.append(js + ["build"])
    if gate in ("geometry", "browser", "regression"):
        commands.append(
            js
            + ["exec", "playwright", "test"]
            + (["e2e/v2_document_geometry.spec.ts"] if gate == "geometry" else [])
        )
    results = []
    for i, cmd in enumerate(commands):
        log = dest / f"{i + 1:02}-{Path(cmd[0]).stem}.log"
        print(subprocess.list2cmdline(cmd), flush=True)
        started_at = time.time()
        start = time.monotonic()
        with log.open("w", encoding="utf-8") as stream:
            try:
                code = subprocess.run(
                    cmd, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT
                ).returncode
            except OSError as exc:
                print(exc, file=stream)
                code = 127
        entry = {"command": cmd, "exit": code, "seconds": round(time.monotonic() - start, 2), "log": str(log)}
        xml = dest / ("pytest.xml" if "pytest" in cmd else "vitest.xml")
        if ("pytest" in cmd or "vitest" in cmd) and xml.exists():
            cases = parse(xml).findall(".//testcase")
            failed = sum(any(c.find(k) is not None for k in ("error", "failure")) for c in cases)
            skipped = sum(c.find("skipped") is not None for c in cases)
            entry.update(
                tests=len(cases), passed=len(cases) - failed - skipped, failed=failed, skipped=skipped
            )
        if "playwright" in cmd:
            report = dest / "browser/playwright-results.json"
            if report.exists() and report.stat().st_mtime >= started_at - 1:
                shutil.copyfile(report, dest / "playwright.json")
                stats = json.loads(report.read_text())["stats"]
                entry.update(
                    passed=stats["expected"],
                    failed=stats["unexpected"],
                    skipped=stats["skipped"],
                    flaky=stats["flaky"],
                )
                entry["tests"] = sum(entry[k] for k in ("passed", "failed", "skipped", "flaky"))
        results.append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)
        (dest / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if code:
            return code
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gate", choices=GATES)
    sys.exit(main(parser.parse_args().gate))
