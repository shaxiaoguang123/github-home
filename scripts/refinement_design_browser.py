#!/usr/bin/env python3
"""Run real Chromium design checks against disposable SQLite and Vite.

This is a focused development visual harness, not the complete A–F or production
quality gate. Credentials, cookies and database stay in a deleted temp directory.
Only synthetic UI screenshots, metrics and service diagnostics are written out.
"""

import argparse
import io
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium", default="/tmp/chromium")
    parser.add_argument("--pages", help="Comma-separated matrix pages for a focused follow-up")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    args.output.mkdir(parents=True, exist_ok=True)
    results = {
        "mode": "Vite development; real API; isolated synthetic SQLite",
        "checks": [],
        "screenshots": [],
        "page_errors": [],
    }
    processes = []
    with tempfile.TemporaryDirectory(prefix="margin-design-browser-") as temporary:
        env = dict(
            os.environ,
            WORKSPACE_DATA_DIR=temporary,
            DATABASE_URL=f"sqlite:///{temporary}/workspace.sqlite3",
            PYTHONPATH=str(root / "backend"),
            OCR_WORKER_ENABLED="1",
            API_TARGET="http://127.0.0.1:8162",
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
                            "8162",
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
                            "5182",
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
                        urllib.request.urlopen("http://127.0.0.1:5182/api/health", timeout=1).read()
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
                        viewport={"width": 1440, "height": 900},
                        reduced_motion="reduce",
                        timezone_id="Asia/Shanghai",
                    )
                    page = context.new_page()
                    page.on("pageerror", lambda error: results["page_errors"].append(str(error)))
                    base = "http://127.0.0.1:5182"
                    page.goto(base + "/login")
                    page.get_by_label("用户名", exact=True).fill("synthetic-design-review")
                    page.get_by_label("密码", exact=True).fill(secrets.token_urlsafe(32))
                    page.get_by_role("button", name="创建我的空间", exact=True).click()
                    page.wait_for_url("**/workspace", timeout=60000)
                    csrf = page.request.get(base + "/api/auth/me").json()["csrf_token"]

                    def mutation(path, body, method="POST"):
                        response = page.request.fetch(
                            base + "/api" + path, method=method, data=body, headers={"X-CSRF-Token": csrf}
                        )
                        if not response.ok:
                            raise RuntimeError(
                                f"Synthetic seed {path}: {response.status} {response.text()[:500]}"
                            )
                        return response.json()

                    categories = page.request.get(base + "/api/categories").json()["items"]
                    for index in range(len(categories), 108):
                        mutation("/categories", {"name": f"合成分类 {index + 1:03d}"})
                    categories = page.request.get(base + "/api/categories").json()["items"]
                    last_category = categories[-1]
                    question = mutation(
                        "/content",
                        {
                            "kind": "question",
                            "title": "数据库索引与事务隔离：从查询计划到并发一致性",
                            "category_id": last_category["id"],
                            "body": "## 场景\n\n这是一条用于视觉验收的原创合成题目。请解释 B+ 树索引和事务隔离如何协同工作。\n\n```sql\nSELECT id, title FROM notes WHERE owner_id = 42 ORDER BY updated_at DESC;\n```\n\n复杂度示例：$O(\\log n)$。",
                            "answer": "先观察执行计划，再分析索引列顺序和回表次数。所有文字为合成数据。",
                            "personal_notes": "私人备注：下次回答先说明使用场景。",
                            "code": "def lookup(key):\n    return index.get(key)",
                            "followups": "如何定位慢查询？",
                            "pitfalls": "不要把隔离级别与锁实现直接等同。",
                            "tags": ["合成验收", "数据库"],
                        },
                    )
                    mutation(
                        "/content",
                        {
                            "kind": "note",
                            "title": "合成笔记：数据库学习记录",
                            "body": "# 今日学习\n\n记录索引设计、事务边界和下一次复习。",
                        },
                    )
                    project = mutation(
                        "/content",
                        {
                            "kind": "project",
                            "title": "合成项目 · 个人知识与面试工作台",
                            "body": "# 项目介绍\n\n从问题整理、知识笔记到面试复盘的个人学习项目。\n\n## 设计取舍\n\n保留清晰的功能边界和独立公开快照。",
                            "extra": {
                                "tech_stack": ["React", "TypeScript", "FastAPI", "SQLite"],
                                "project_summary": "用于响应式验收的合成项目",
                            },
                        },
                    )
                    today = page.evaluate(
                        "new Date().toLocaleDateString('sv-SE', {timeZone:'Asia/Shanghai'})"
                    )
                    for index, title in enumerate(
                        [
                            "复习索引选择与执行计划",
                            "整理一次面试的薄弱点并将它转化为下一次练习的可执行任务",
                            "完成一篇知识笔记的校对",
                        ]
                    ):
                        mutation(
                            "/tasks",
                            {
                                "title": title,
                                "due_date": today,
                                "content_id": question["id"],
                                "status": "doing" if index == 1 else "todo",
                            },
                        )
                    mutation(
                        f"/v2/projects/{project['id']}",
                        {
                            "dossier": "# 技术档案\n\n设计由 React 阅读与管理界面、FastAPI 领域接口和 SQLite 持久层组成。\n\n保留题库、笔记和真实面试事件的不同职责。",
                            "contribution": "完成数据关联、阅读体验与测试用例。",
                        },
                        "PUT",
                    )

                    source = Image.new("RGB", (1000, 480), "white")
                    draw = ImageDraw.Draw(source)
                    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 27)
                    for index, text in enumerate(
                        [
                            "1. Explain database indexes.",
                            "2. What is transaction isolation?",
                            "3. How do you investigate a slow query?",
                            "Synthetic OCR review - no personal information.",
                        ]
                    ):
                        draw.text((44, 50 + index * 85), text, font=font, fill="#252822")
                    image_data = io.BytesIO()
                    source.save(image_data, format="PNG")
                    image_path = Path(temporary) / "synthetic-source.png"
                    image_path.write_bytes(image_data.getvalue())
                    cover = Image.new("RGB", (1000, 560), "#2f7a63")
                    cover_draw = ImageDraw.Draw(cover)
                    cover_draw.text((50, 80), "MARGIN / SYNTHETIC PROJECT", font=font, fill="white")
                    cover_draw.text((50, 155), "Visual verification only", font=font, fill="white")
                    cover_path = Path(temporary) / "synthetic-cover.png"
                    cover.save(cover_path)
                    upload = page.request.post(
                        base + "/api/import",
                        headers={"X-CSRF-Token": csrf},
                        multipart={
                            "file": {
                                "name": "synthetic-source.png",
                                "mimeType": "image/png",
                                "buffer": image_data.getvalue(),
                            }
                        },
                    )
                    if not upload.ok:
                        raise RuntimeError(f"OCR upload failed {upload.status}")
                    imported = upload.json()
                    job_id = imported["id"]
                    for _ in range(180):
                        job = page.request.get(base + f"/api/import/{job_id}").json()
                        if job["status"] in ("ready", "failed", "imported"):
                            break
                        page.wait_for_timeout(500)
                    results["ocr"] = {
                        "status": job["status"],
                        "pages": job.get("page_count"),
                        "raw_characters": len(job.get("raw_text", "")),
                        "mode": "real RapidOCR, no external model",
                    }
                    print(
                        json.dumps({"seeded": True, "categories": len(categories), "ocr": results["ocr"]}),
                        flush=True,
                    )

                    def check(name, action):
                        try:
                            details = action()
                            results["checks"].append({"name": name, "status": "passed", "details": details})
                        except Exception as error:
                            results["checks"].append(
                                {"name": name, "status": "failed", "error": str(error)[:1600]}
                            )
                            page.screenshot(path=str(args.output / ("failed-" + name + ".png")))
                        print(json.dumps(results["checks"][-1], ensure_ascii=False), flush=True)

                    def ready(path):
                        page.goto(base + path)
                        expect(page.locator("h1, .content-editor-page").first).to_be_visible(timeout=30000)
                        page.wait_for_timeout(400)
                        expect(page.locator("h1, .content-editor-page").first).to_be_visible(timeout=30000)

                    def focus_check():
                        ready("/workspace/notebooks")
                        trigger = page.get_by_role("button", name="新建文档", exact=True)
                        for _ in range(5):
                            trigger.click()
                            expect(page.get_by_role("dialog")).to_be_visible()
                            page.keyboard.press("Escape")
                            expect(page.get_by_role("dialog")).not_to_be_visible()
                            expect(trigger).to_be_focused()
                        return {
                            "cycles": 5,
                            "reduced_motion": page.evaluate(
                                "matchMedia('(prefers-reduced-motion: reduce)').matches"
                            ),
                            "focus_restored": True,
                        }

                    check("modal-focus", focus_check)

                    def motion_focus_check():
                        page.emulate_media(reduced_motion="no-preference")
                        result = focus_check()
                        page.emulate_media(reduced_motion="reduce")
                        return result

                    check("modal-focus-standard-motion", motion_focus_check)

                    def practice_check():
                        ready("/workspace/practice")
                        page.get_by_role("searchbox", name="搜索知识分类").fill(last_category["name"])
                        selector = page.locator(".practice-category-options").get_by_role(
                            "checkbox", name=last_category["name"], exact=True
                        )
                        selector.check()
                        page.get_by_role("searchbox", name="搜索知识分类").fill("")
                        expect(selector).to_be_checked()
                        page.get_by_role("button", name="创建练习", exact=True).click()
                        expect(page).to_have_url(re.compile(r".*session=\d+"))
                        expect(page.get_by_text(question["title"], exact=True).first).to_be_visible()
                        return {"selected_category": last_category["name"], "real_practice_session": True}

                    check("practice-category", practice_check)

                    def import_check():
                        page.set_viewport_size({"width": 390, "height": 844})
                        ready(f"/workspace/import/{job_id}")
                        expect(page.locator(".import-execution")).not_to_have_attribute("open", "")
                        page.get_by_role("button", name="文字校对", exact=True).click()
                        expect(page.locator(".import-correction")).to_be_visible()
                        page.get_by_role("button", name="对照原文", exact=True).click()
                        expect(page.locator(".import-original")).to_be_visible()
                        page.get_by_role("button", name="校对文本", exact=True).click()
                        expect(page.locator(".import-correction")).to_be_visible()
                        page.locator(".import-execution > summary").click()
                        expect(page.locator(".import-execution")).to_have_attribute("open", "")
                        return (
                            "ready text-first, source switch and execution disclosure work in mobile Chromium"
                        )

                    if job["status"] == "ready":
                        check("ocr-ready-layout", import_check)

                    def upload_check():
                        ready(f"/workspace/editor/{project['id']}")
                        edit = page.get_by_role("button", name="编辑", exact=True)
                        if edit.count():
                            edit.last.click()
                        control = page.get_by_label("上传项目封面", exact=True)
                        expect(control).to_be_attached()
                        page.get_by_role("button", name="从附件选择封面", exact=True).focus()
                        page.keyboard.press("Shift+Tab")
                        expect(control).to_be_focused()
                        outline = control.evaluate("el => getComputedStyle(el.closest('label')).outlineStyle")
                        if outline == "none":
                            raise AssertionError("Upload focus indicator is absent")
                        control.set_input_files(str(cover_path))
                        expect(page.get_by_alt_text("当前项目封面")).to_be_visible(timeout=30000)
                        page.get_by_role("button", name="保存", exact=True).click()
                        expect(page.locator(".editor-save-status")).to_contain_text("已保存", timeout=30000)
                        page.locator("#project-media").scroll_into_view_if_needed()
                        page.screenshot(path=str(args.output / "project-upload-focused-390.png"))
                        return {
                            "native_input_focused": True,
                            "label_outline": outline,
                            "upload_preview": True,
                        }

                    check("project-upload-focus", upload_check)

                    def publication_check():
                        page.get_by_role("button", name="公开检查与预览", exact=True).click()
                        dialog = page.get_by_role("dialog", name="公开发布检查")
                        expect(dialog).to_be_visible()
                        attachment = dialog.get_by_role(
                            "checkbox", name="公开附件 synthetic-cover.png", exact=True
                        )
                        expect(attachment).to_be_enabled(timeout=30000)
                        page.screenshot(path=str(args.output / "publication-before-390.png"))
                        attachment.check()
                        dialog.get_by_role("button", name="公开选中的 1 个附件", exact=True).click()
                        publish = dialog.get_by_role("button", name="确认公开发布", exact=True)
                        expect(publish).to_be_enabled(timeout=30000)
                        publish.click()
                        dialog.get_by_role("button", name="访客预览", exact=True).click()
                        expect(dialog.locator(".visitor-preview")).to_be_visible(timeout=30000)
                        expect(dialog.locator(".visitor-preview")).to_contain_text(project["title"])
                        successes = page.locator(".toast:not(.toast-error)")
                        expect(successes).to_have_count(1)
                        notice = successes.evaluate(
                            "e => ({pointerEvents:getComputedStyle(e).pointerEvents,close:e.querySelector('button').getBoundingClientRect().height})"
                        )
                        assert notice["pointerEvents"] == "none" and notice["close"] >= 44
                        page.screenshot(path=str(args.output / "publication-feedback-390.png"))
                        successes.get_by_role("button", name="关闭通知").click()
                        expect(successes).to_have_count(0)
                        expect(dialog).to_be_visible()
                        expect(dialog.locator(".visitor-preview")).to_be_visible()
                        for width, height in [(1440, 900), (768, 1024), (390, 844)]:
                            page.set_viewport_size({"width": width, "height": height})
                            page.screenshot(path=str(args.output / f"publication-preview-{width}.png"))
                        page.keyboard.press("Escape")
                        expect(dialog).not_to_be_visible()
                        return {
                            "anonymous_preview": True,
                            "explicit_attachment_authorization": True,
                            "mobile_success_toasts": 1,
                            "notice_pointer_events": notice["pointerEvents"],
                            "close_touch_height": notice["close"],
                            "dismissed": True,
                        }

                    check("publication-preview", publication_check)
                    page.on("dialog", lambda dialog: dialog.accept())
                    page.set_viewport_size({"width": 1440, "height": 900})
                    routes = {
                        "dashboard": "/workspace",
                        "dossier": f"/workspace/dossiers?project={project['id']}",
                        "practice": "/workspace/practice",
                        "import-center": "/workspace/import",
                        "ocr": f"/workspace/import/{job_id}",
                        "study": "/workspace/study",
                        "calendar": "/workspace/calendar",
                        "tasks": "/workspace/tasks",
                        "analytics": "/workspace/analytics",
                        "question": f"/workspace/questions/{question['id']}",
                        "notebooks": "/workspace/notebooks",
                        "project": f"/workspace/editor/{project['id']}",
                        "models": "/workspace/models",
                    }
                    if args.pages:
                        wanted = set(args.pages.split(","))
                        unknown = wanted - routes.keys()
                        if unknown:
                            raise ValueError(f"Unknown matrix pages: {sorted(unknown)}")
                        routes = {name: route for name, route in routes.items() if name in wanted}
                    viewports = [
                        (1920, 1080, "light"),
                        (1440, 900, "light"),
                        (1280, 800, "light"),
                        (1024, 768, "light"),
                        (768, 1024, "light"),
                        (390, 844, "light"),
                        (360, 800, "light"),
                        (1440, 900, "dark"),
                        (768, 1024, "dark"),
                        (390, 844, "dark"),
                    ]
                    for width, height, theme in viewports:
                        page.set_viewport_size({"width": width, "height": height})
                        page.evaluate("theme => localStorage.setItem('margin-theme', theme)", theme)
                        for name, route in routes.items():
                            try:
                                ready(route)
                                if name == "ocr":
                                    page.get_by_role("button", name="文字校对", exact=True).click()
                                if name == "project":
                                    edit = page.get_by_role("button", name="编辑", exact=True)
                                    if edit.count():
                                        edit.last.click()
                                        page.wait_for_timeout(150)
                                filename = f"{name}-{width}-{theme}.png"
                                page.screenshot(path=str(args.output / filename))
                                metrics = page.evaluate(
                                    """() => ({overflow: document.documentElement.scrollWidth > innerWidth + 1, h1: document.querySelector('h1') && getComputedStyle(document.querySelector('h1')).fontSize, innerWidth, innerHeight})"""
                                )
                                if name == "calendar":
                                    metrics["contrast"] = page.locator(".calendar-grid").evaluate("""root => {
                                      const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently:true});
                                      const parse = s => {ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);const v=Array.from(ctx.getImageData(0,0,1,1).data);v[3]/=255;return v;};
                                      const lum = a => a.slice(0,3).map(v=>{v/=255;return v<=.04045?v/12.92:Math.pow((v+.055)/1.055,2.4)}).reduce((v,c,i)=>v+c*[.2126,.7152,.0722][i],0);
                                      const bg = e => {for(let n=e;n;n=n.parentElement){const v=parse(getComputedStyle(n).backgroundColor);if(v.length===3||v[3]===1)return v;}return [255,255,255];};
                                      return ['.calendar-day.outside > span:first-child','.calendar-day.today > span:first-child','.calendar-day:not(.outside):not(.today) > span:first-child'].map(sel=>{const e=root.querySelector(sel);if(!e)return null;const color=getComputedStyle(e).color,b=bg(e),f=parse(color),l1=lum(f),l2=lum(b);return {selector:sel,foreground:color,background:b,contrast:Math.round((Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05)*100)/100};}).filter(Boolean);
                                    }""")
                                    metrics["agenda_visible"] = page.locator(".calendar-agenda").is_visible()
                                    metrics["outside_colors"] = page.locator(
                                        ".calendar-day.outside"
                                    ).first.evaluate(
                                        "e=>({color:getComputedStyle(e).color,background:getComputedStyle(e).backgroundColor,opacity:getComputedStyle(e).opacity})"
                                    )
                                if name == "study":
                                    metrics["primary_action"] = page.get_by_role(
                                        "button", name="开始专注", exact=True
                                    ).bounding_box()
                                if name == "practice":
                                    metrics["primary_action"] = page.get_by_role(
                                        "button", name="创建练习", exact=True
                                    ).bounding_box()
                                if name == "dashboard":
                                    metrics["panel_padding"] = page.locator(
                                        ".dashboard-activity .panel-header"
                                    ).evaluate("e=>getComputedStyle(e).padding")
                                results["screenshots"].append(
                                    {
                                        "page": name,
                                        "viewport": [width, height],
                                        "theme": theme,
                                        "file": filename,
                                        **metrics,
                                    }
                                )
                            except Exception as error:
                                results["screenshots"].append(
                                    {
                                        "page": name,
                                        "viewport": [width, height],
                                        "theme": theme,
                                        "error": str(error)[:1000],
                                    }
                                )
                        print(
                            json.dumps(
                                {"matrix": [width, height, theme], "screenshots": len(results["screenshots"])}
                            ),
                            flush=True,
                        )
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
