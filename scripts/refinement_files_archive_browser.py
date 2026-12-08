"""Real browser acceptance for mobile attachment rows and the legacy archive.

Uses a disposable SQLite database and synthetic files, not the central visual
database. Vite is intentional: production-build evidence is collected separately.
No passwords, sessions, database or uploads are retained in the output directory.
"""

import argparse
import json
import os
import secrets
import sqlite3
import subprocess
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium", default="/tmp/chromium")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    args.output.mkdir(parents=True, exist_ok=True)
    results = {
        "mode": "real Chromium + Vite + migrated disposable SQLite",
        "head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "synthetic_data": True,
        "checks": [],
        "screenshots": [],
        "page_errors": [],
    }
    processes = []
    with tempfile.TemporaryDirectory(prefix="margin-files-archive-") as temporary:
        database = Path(temporary) / "workspace.sqlite3"
        env = dict(
            os.environ,
            WORKSPACE_DATA_DIR=temporary,
            DATABASE_URL=f"sqlite:///{database}",
            PYTHONPATH=str(root / "backend"),
            OCR_WORKER_ENABLED="0",
            API_TARGET="http://127.0.0.1:8173",
        )
        env.pop("MARGIN_LEGACY_RESEARCH", None)
        env.pop("WORKSPACE_TESTING", None)
        with (
            (args.output / "service.log").open("w") as backend_log,
            (args.output / "vite.log").open("w") as frontend_log,
        ):
            try:
                processes.append(subprocess.Popen(
                    [str(root / ".venv/bin/python"), "-m", "uvicorn", "app.main:app",
                     "--host", "127.0.0.1", "--port", "8173"],
                    cwd=root, env=env, stdout=backend_log, stderr=subprocess.STDOUT,
                ))
                processes.append(subprocess.Popen(
                    ["node", str(root / "frontend/node_modules/vite/bin/vite.js"),
                     "--host", "127.0.0.1", "--port", "5193", "--strictPort"],
                    cwd=root / "frontend", env=env, stdout=frontend_log, stderr=subprocess.STDOUT,
                ))
                base = "http://127.0.0.1:5193"
                for _ in range(250):
                    try:
                        urllib.request.urlopen(base + "/api/health", timeout=1).read()
                        break
                    except OSError:
                        if any(process.poll() is not None for process in processes):
                            raise RuntimeError("Isolated service exited; inspect service diagnostics")
                        time.sleep(0.2)
                else:
                    raise RuntimeError("Isolated services failed to become ready")
                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        executable_path=args.chromium,
                        args=["--no-sandbox", "--disable-dev-shm-usage"],
                    )
                    context = browser.new_context(
                        base_url=base, viewport={"width": 1440, "height": 900},
                        timezone_id="Asia/Shanghai", reduced_motion="reduce",
                    )
                    page = context.new_page()
                    page.on("pageerror", lambda error: results["page_errors"].append(str(error)))

                    def checked(name):
                        results["checks"].append({"name": name, "status": "passed"})
                        print("PASS", name, flush=True)

                    def capture(name, width, height, theme="light"):
                        page.set_viewport_size({"width": width, "height": height})
                        page.evaluate("theme => { localStorage.setItem('margin-theme', theme); document.documentElement.dataset.theme = theme; }", theme)
                        page.evaluate("document.fonts.ready")
                        page.wait_for_timeout(180)
                        filename = f"{name}__{width}x{height}__{theme}.png"
                        page.screenshot(path=str(args.output / filename))
                        metrics = page.evaluate("""() => ({
                          scrollWidth: document.documentElement.scrollWidth,
                          clientWidth: document.documentElement.clientWidth,
                          tableWidth: document.querySelector('.files-manager-table table')?.getBoundingClientRect().width,
                          firstActions: Array.from(document.querySelectorAll('.files-manager-table tbody tr:first-child .files-manager-action')).map(el => {
                            const r = el.getBoundingClientRect();
                            return {label: el.getAttribute('aria-label'), x:r.x, right:r.right, y:r.y, height:r.height};
                          })
                        })""")
                        assert metrics["scrollWidth"] <= metrics["clientWidth"], metrics
                        if width <= 800 and name == "files":
                            assert metrics["tableWidth"] <= width, metrics
                            assert len(metrics["firstActions"]) == 3, metrics
                            assert all(a["x"] >= 0 and a["right"] <= width and a["height"] >= 44 for a in metrics["firstActions"]), metrics
                        results["screenshots"].append({"path": filename, "metrics": metrics})

                    page.goto("/login")
                    page.get_by_label("用户名", exact=True).fill("synthetic-files-archive")
                    page.get_by_label("密码", exact=True).fill(secrets.token_urlsafe(32))
                    page.get_by_role("button", name="创建我的空间", exact=True).click()
                    page.wait_for_url("**/workspace", timeout=60000)
                    checked("Create disposable workspace using the real UI")

                    page.goto("/workspace/research")
                    expect(page.get_by_role("heading", name="暂无历史研究记录", exact=True)).to_be_visible()
                    expect(page.get_by_role("button", name="上一页", exact=True)).to_have_count(0)
                    expect(page.get_by_role("button", name="下一页", exact=True)).to_have_count(0)
                    for width, height, theme in [(1440, 900, "light"), (390, 844, "light"), (390, 844, "dark")]:
                        capture("archive-empty", width, height, theme)
                    page.get_by_role("link", name="返回设置", exact=True).click()
                    expect(page).to_have_url(base + "/workspace/settings")
                    page.goto("/workspace/research?offset=60")
                    expect(page.get_by_role("heading", name="这一页没有历史记录", exact=True)).to_be_visible()
                    page.get_by_role("link", name="返回归档首页", exact=True).click()
                    expect(page).to_have_url(base + "/workspace/research")
                    checked("Archive empty explanation, no inactive pager, settings return and empty deep-page recovery")

                    page.goto("/workspace/files")
                    names = ["合成附件_项目技术说明_移动端长名称换行与权限验证.txt", "合成批量选择甲.txt", "合成批量选择乙.txt"]
                    payloads = [{"name": name, "mimeType": "text/plain", "buffer": f"原创合成附件 {index}，仅供真实浏览器验收。".encode()} for index, name in enumerate(names)]
                    page.get_by_label("上传附件文件", exact=True).set_input_files(payloads)
                    expect(page.locator(".files-manager-table tbody tr")).to_have_count(3)
                    files = page.request.get("/api/files").json()["items"]
                    assert all(not f["is_public"] and not f["public_reusable"] for f in files)
                    checked("Actual file uploads remain private and not globally reusable")
                    for width, height, theme in [(1440, 900, "light"), (768, 1024, "light"), (390, 844, "light"), (360, 800, "light"), (1440, 900, "dark"), (768, 1024, "dark"), (390, 844, "dark")]:
                        capture("files", width, height, theme)
                    checked("Desktop table and 360/390 cards expose three 44px actions without horizontal overflow")

                    page.set_viewport_size({"width": 390, "height": 844})
                    page.evaluate("document.documentElement.dataset.theme = 'light'")
                    page.locator(".file-name").filter(has_text=names[0]).click()
                    expect(page.get_by_role("dialog").locator("pre")).to_contain_text("原创合成附件 0")
                    page.keyboard.press("Escape")
                    expect(page.get_by_role("dialog")).to_have_count(0)
                    expect(page.locator(".file-name").filter(has_text=names[0])).to_be_focused()
                    with page.expect_download() as download_info:
                        page.get_by_role("button", name="下载" + names[0], exact=True).click()
                    download = download_info.value
                    assert download.suggested_filename == names[0]
                    assert Path(download.path()).read_bytes() == payloads[0]["buffer"]
                    checked("Mobile preview, Escape focus return and downloaded bytes")

                    page.get_by_role("button", name="重命名" + names[0], exact=True).click()
                    expect(page.get_by_role("dialog", name="重命名文件")).to_be_visible()
                    renamed = "合成附件_已重命名.txt"
                    page.get_by_label("文件名", exact=True).fill(renamed)
                    page.get_by_role("button", name="保存文件名", exact=True).click()
                    expect(page.locator(".file-name").filter(has_text=renamed)).to_be_visible()
                    page.reload()
                    expect(page.locator(".file-name").filter(has_text=renamed)).to_be_visible()
                    checked("Mobile rename persists after actual page refresh")

                    permission = page.get_by_role("checkbox", name="公开附件" + renamed, exact=True)
                    permission.click()
                    expect(permission).to_be_checked()
                    expect(page.locator(".files-manager-table tr").filter(has=permission)).to_contain_text("允许在公开内容中复用")
                    updated = next(f for f in page.request.get("/api/files").json()["items"] if f["name"] == renamed)
                    assert updated["is_public"] and updated["public_reusable"]
                    anonymous = browser.new_context(base_url=base)
                    assert anonymous.request.get(updated["url"]).status in (401, 403, 404)
                    anonymous.close()
                    permission.click()
                    expect(permission).not_to_be_checked()
                    expect(page.locator(".files-manager-table tr").filter(has=permission)).to_contain_text("私有（可授权公开复用）")
                    updated = next(f for f in page.request.get("/api/files").json()["items"] if f["name"] == renamed)
                    assert not updated["is_public"] and not updated["public_reusable"]
                    checked("Only explicit checkbox changes public reuse; no public reference still denies anonymous download; revoke persists")

                    page.get_by_role("button", name="删除附件" + renamed, exact=True).click()
                    page.get_by_role("button", name="取消", exact=True).click()
                    expect(page.locator(".file-name").filter(has_text=renamed)).to_be_visible()
                    page.get_by_role("button", name="删除附件" + renamed, exact=True).click()
                    page.get_by_role("button", name="确认删除附件", exact=True).click()
                    expect(page.locator(".files-manager-table tbody tr")).to_have_count(2)
                    checked("Mobile individual deletion requires confirmation; cancel preserves the file")
                    page.get_by_role("checkbox", name="选择全部文件", exact=True).check()
                    expect(page.get_by_role("checkbox", name="选择文件" + names[1], exact=True)).to_be_checked()
                    expect(page.get_by_role("checkbox", name="选择文件" + names[2], exact=True)).to_be_checked()
                    page.get_by_role("button", name="删除所选", exact=True).click()
                    page.get_by_role("button", name="确认删除附件", exact=True).click()
                    expect(page.get_by_role("heading", name="资料会在这里安放", exact=True)).to_be_visible()
                    checked("Mobile select-all and batch deletion preserve shared controls and empty state")

                    # Historical rows are a deliberate fixture, not a request to revive the
                    # retired research creation API or call an external model.
                    stamp = datetime.now(timezone.utc).isoformat()
                    with sqlite3.connect(database) as db:
                        for number in range(1, 32):
                            db.execute(
                                "INSERT INTO research_runs (request_key,request_hash,question,plan,version,approved_hash,selected,report,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (str(uuid4()), "0" * 64, f"合成历史研究 {number:02d}", '["合成问题"]', 1, "", "[]",
                                 json.dumps({"markdown": "## 合成归档\n\n仅为兼容页面测试，不是真实研究。"}), stamp, stamp),
                            )
                    page.goto("/workspace/research")
                    expect(page.get_by_role("link", name="合成历史研究 31", exact=True)).to_be_visible()
                    page.get_by_role("button", name="下一页", exact=True).click()
                    expect(page).to_have_url(base + "/workspace/research?offset=30")
                    page.get_by_role("link", name="合成历史研究 01", exact=True).click()
                    expect(page).to_have_url(base + "/workspace/research?offset=30&run=1")
                    expect(page.get_by_role("heading", name="合成历史研究 01", exact=True)).to_be_visible()
                    with page.expect_download() as archive_download:
                        page.get_by_role("button", name="导出报告和来源", exact=True).click()
                    assert json.loads(Path(archive_download.value.path()).read_text())["question"] == "合成历史研究 01"
                    page.get_by_role("link", name="返回归档", exact=True).click()
                    expect(page).to_have_url(base + "/workspace/research?offset=30")
                    page.reload()
                    expect(page.get_by_role("link", name="合成历史研究 01", exact=True)).to_be_visible()
                    page.get_by_role("link", name="合成历史研究 01", exact=True).click()
                    page.go_back()
                    expect(page).to_have_url(base + "/workspace/research?offset=30")
                    capture("archive-page2", 390, 844)
                    checked("31 real legacy rows: list page 2, detail, export, in-page return, refresh and browser back preserve offset")
                    assert not results["page_errors"], results["page_errors"]
                    checked("No uncaught browser page errors in the focused flows")
                    results["status"] = "passed"
                    browser.close()
            except Exception as error:
                results["status"] = "failed"
                results["failure"] = f"{type(error).__name__}: {error}"
                raise
            finally:
                for process in reversed(processes):
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                (args.output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
