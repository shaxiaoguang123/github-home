#!/usr/bin/env python3
"""Measure actual notebook DOM at 1k/5k rows with isolated synthetic SQLite.

Run with a Python that provides Playwright, Node matching .nvmrc on PATH and
the project's uv environment installed. This uses Vite development mode to
decide whether bounded row rendering is warranted; it is not a production
LCP/INP benchmark. No cookies, credentials or database enter the output.
"""

import argparse
import json
import os
import secrets
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium", default="/tmp/chromium")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    args.output.mkdir(parents=True, exist_ok=True)
    results = {"mode": "Vite development, warm browser navigation", "samples": [], "page_errors": []}
    processes = []
    with tempfile.TemporaryDirectory(prefix="margin-notebook-browser-") as temporary:
        env = dict(
            os.environ,
            WORKSPACE_DATA_DIR=temporary,
            DATABASE_URL=f"sqlite:///{temporary}/workspace.sqlite3",
            PYTHONPATH=str(root / "backend"),
            OCR_WORKER_ENABLED="0",
            API_TARGET="http://127.0.0.1:8158",
        )
        env.pop("WORKSPACE_TESTING", None)
        with (
            (args.output / "service.log").open("w") as backend_log,
            (args.output / "vite.log").open("w") as frontend_log,
        ):
            try:
                processes.append(
                    subprocess.Popen(
                        [
                            str(root / ".venv/bin/python"),
                            "-m",
                            "uvicorn",
                            "app.main:app",
                            "--host",
                            "127.0.0.1",
                            "--port",
                            "8158",
                        ],
                        cwd=root,
                        env=env,
                        stdout=backend_log,
                        stderr=subprocess.STDOUT,
                    )
                )
                processes.append(
                    subprocess.Popen(
                        [
                            "node",
                            str(root / "frontend/node_modules/vite/bin/vite.js"),
                            "--host",
                            "127.0.0.1",
                            "--port",
                            "5179",
                            "--strictPort",
                        ],
                        cwd=root / "frontend",
                        env=env,
                        stdout=frontend_log,
                        stderr=subprocess.STDOUT,
                    )
                )
                for _ in range(200):
                    try:
                        urllib.request.urlopen("http://127.0.0.1:5179/api/health", timeout=1).read()
                        break
                    except OSError:
                        time.sleep(0.2)
                else:
                    raise RuntimeError("Isolated services did not become ready")
                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        executable_path=args.chromium, args=["--no-sandbox", "--disable-dev-shm-usage"]
                    )
                    context = browser.new_context(
                        viewport={"width": 1440, "height": 900}, reduced_motion="reduce"
                    )
                    page = context.new_page()
                    page.on("pageerror", lambda error: results["page_errors"].append(str(error)))
                    page.goto("http://127.0.0.1:5179/login")
                    page.get_by_label("用户名", exact=True).fill("synthetic-notebook-bench")
                    page.get_by_label("密码", exact=True).fill(secrets.token_urlsafe(32))
                    page.get_by_role("button", name="创建我的空间", exact=True).click()
                    page.wait_for_url("**/workspace", timeout=60000)
                    for count in (1000, 5000):
                        seed = """
from sqlalchemy import select,func
from app.db import SessionLocal
from app.models import Content
with SessionLocal() as db:
    existing=db.scalar(select(func.count()).select_from(Content).where(Content.kind=='note'))
    db.add_all(Content(kind='note',title=f'Synthetic notebook {i:05d}',body='Synthetic benchmark only. '*20) for i in range(existing,COUNT))
    db.commit()
""".replace("COUNT", str(count))
                        subprocess.run(
                            [str(root / ".venv/bin/python"), "-c", seed],
                            cwd=root,
                            env=env,
                            check=True,
                            stdout=subprocess.DEVNULL,
                        )
                        for width, height in ((1440, 900), (390, 844)):
                            page.set_viewport_size({"width": width, "height": height})
                            start = time.perf_counter()
                            page.goto("http://127.0.0.1:5179/workspace/notebooks")
                            expect(page.get_by_role("textbox", name="搜索文档标题")).to_be_visible(
                                timeout=60000
                            )
                            expect(page.locator(".notebook-title").first).to_be_visible(timeout=60000)
                            page.evaluate(
                                "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                            )
                            navigation_ms = (time.perf_counter() - start) * 1000
                            rendered = page.locator(".v3-file").count()
                            nodes = page.locator("*").count()
                            start = time.perf_counter()
                            page.get_by_role("textbox", name="搜索文档标题").fill(f"{count - 1:05d}")
                            expect(page.locator(".v3-file")).to_have_count(1, timeout=60000)
                            page.evaluate(
                                "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                            )
                            filter_ms = (time.perf_counter() - start) * 1000
                            page.screenshot(path=str(args.output / f"notebooks-{count}-{width}-filtered.png"))
                            sample = {
                                "notes": count,
                                "viewport": [width, height],
                                "rendered_rows": rendered,
                                "dom_nodes": nodes,
                                "navigation_visible_ms": round(navigation_ms, 2),
                                "filter_visible_ms": round(filter_ms, 2),
                                "filtered_rows": 1,
                            }
                            results["samples"].append(sample)
                            print(json.dumps(sample), flush=True)
                    browser.close()
            finally:
                for process in reversed(processes):
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                (args.output / "results.json").write_text(
                    json.dumps(results, ensure_ascii=False, indent=2) + "\n"
                )


if __name__ == "__main__":
    main()
