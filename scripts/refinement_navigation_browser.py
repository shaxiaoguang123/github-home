#!/usr/bin/env python3
"""Independent real-browser refinement checks, with disposable synthetic SQLite.

Uses the project's installed environment and Node on PATH. Run both services and
Chromium in one process namespace. API calls prepare synthetic fixtures; user
journeys, editing, media selection and publication below use the browser UI.
No authentication storage, passwords or database are written to the evidence.
"""

import argparse
import json
import os
import secrets
import subprocess
import tempfile
import time
import traceback
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chromium", default="/tmp/chromium")
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--only", default="", help="Comma separated visual page names; workflows still run")
    parser.add_argument(
        "--flows", default="", help="Comma separated workflow names; omitted workflows are explicitly skipped"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    args.output.mkdir(parents=True, exist_ok=True)
    shots = args.output / "screenshots"
    shots.mkdir(exist_ok=True)
    result = {
        "synthetic_data": True,
        "mode": "production" if args.production else "Vite development",
        "flows": [],
        "screenshots": [],
        "page_errors": [],
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
    }
    processes = []
    base = "http://127.0.0.1:" + ("8157" if args.production else "5178")
    with tempfile.TemporaryDirectory(prefix="margin-navigation-browser-") as temporary:
        env = dict(
            os.environ,
            WORKSPACE_DATA_DIR=temporary,
            DATABASE_URL=f"sqlite:///{temporary}/workspace.sqlite3",
            PYTHONPATH=str(root / "backend"),
            OCR_WORKER_ENABLED="0",
            API_TARGET="http://127.0.0.1:8157",
        )
        env.pop("WORKSPACE_TESTING", None)
        fixture = Path(temporary) / "synthetic-project-cover.png"
        im = Image.new("RGB", (640, 360), "#f3f0e8")
        draw = ImageDraw.Draw(im)
        draw.rounded_rectangle((35, 40, 605, 320), radius=20, fill="#2F7A63")
        draw.text((65, 90), "MARGIN / SYNTHETIC PROJECT", fill="white", font_size=30)
        draw.text((65, 175), "Browser verification only", fill="white", font_size=24)
        im.save(fixture)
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
                            "8157",
                        ],
                        cwd=root,
                        env=env,
                        stdout=backend_log,
                        stderr=subprocess.STDOUT,
                    )
                )
                if not args.production:
                    processes.append(
                        subprocess.Popen(
                            [
                                "node",
                                str(root / "frontend/node_modules/vite/bin/vite.js"),
                                "--host",
                                "127.0.0.1",
                                "--port",
                                "5178",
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
                        urllib.request.urlopen(base + "/api/health", timeout=1).read()
                        break
                    except OSError:
                        time.sleep(0.2)
                else:
                    raise RuntimeError("Isolated services did not become ready")
                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        executable_path=args.chromium, args=["--no-sandbox", "--disable-dev-shm-usage"]
                    )
                    result["browser"] = browser.version
                    context = browser.new_context(
                        base_url=base, viewport={"width": 1440, "height": 900}, reduced_motion="reduce"
                    )
                    page = context.new_page()
                    page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
                    page.set_default_timeout(15000)
                    page.goto("/login")
                    page.get_by_label("用户名", exact=True).fill("synthetic-navigation")
                    page.get_by_label("密码", exact=True).fill(secrets.token_urlsafe(32))
                    page.get_by_role("button", name="创建我的空间", exact=True).click()
                    page.wait_for_url("**/workspace", timeout=60000)
                    csrf = context.request.get("/api/auth/me").json()["csrf_token"]

                    def write(path, data=None, method="POST"):
                        response = context.request.fetch(
                            "/api" + path, method=method, data=data, headers={"X-CSRF-Token": csrf}
                        )
                        if not response.ok:
                            raise RuntimeError(
                                f"Fixture {method} {path}: {response.status} {response.text()}"
                            )
                        return response.json()

                    category = write("/categories", {"name": "合成学习分类"})
                    folder = write("/v3/notebooks/folders", {"name": "合成学习目录"})
                    notes = [
                        write(
                            "/v3/notebooks/notes",
                            {"name": f"Alpha 合成笔记 {i:02d}", "parent_id": folder["id"], "position": i},
                        )
                        for i in range(55)
                    ]
                    write(
                        f"/content/{notes[0]['id']}",
                        {"body": "# 合成笔记\n\n这里保留自己的知识整理。"},
                        "PATCH",
                    )
                    questions = [
                        write(
                            "/content",
                            {
                                "kind": "question",
                                "title": f"RAII 合成问题 {i:02d}：所有权与异常安全",
                                "body": "## 题干\n\n说明资源生命周期与对象生命周期之间的关系，并分析异常展开时资源如何释放。\n\n```cpp\nauto data = std::make_unique<std::vector<int>>(100);\n```\n\n复杂度 $O(n)$，资源必须有清晰的所有者。",
                                "answer": "构造时获取资源，析构时释放；通过所有权边界保证异常安全。",
                                "personal_notes": "PRIVATE_NOTE_SENTINEL：这是只属于自己的回忆线索。",
                                "code": "```cpp\n// CODE_SENTINEL\nstd::unique_ptr<int> value;\n```",
                                "oral_answer": "先说明所有权，再说明析构时机。",
                                "followups": "为什么 shared_ptr 仍可能产生循环引用？",
                                "explanation": "栈展开会调用已构造对象的析构函数。",
                                "pitfalls": "不要从同一个裸指针创建多个 shared_ptr 控制块。",
                                "category_id": category["id"],
                                "tags": ["C++", "资源管理"],
                                "extra": {"related_note_ids": [notes[0]["id"]]},
                            },
                        )
                        for i in range(32)
                    ]
                    question = questions[30]
                    write(f"/research/links/{question['id']}/{notes[0]['id']}", method="PUT")
                    project = write(
                        "/content",
                        {
                            "kind": "project",
                            "title": "合成项目：学习资料整理工具",
                            "body": "# 项目说明\n\n把分散资料变成可检索的知识。\n\n## 实现\n\nReact、FastAPI 与 SQLite。",
                            "extra": {
                                "tech_stack": ["React", "FastAPI", "SQLite"],
                                "project_status": "持续维护",
                            },
                        },
                    )
                    articles = [
                        write(
                            "/content",
                            {
                                "kind": "article",
                                "title": f"Alpha 合成文章 {i:02d}：从记录到理解",
                                "body": "# 合成文章\n\n这是用于实际浏览器回归的原创合成内容。\n\n## 练习方法\n\n通过主动回忆建立长期记忆。",
                                "visibility": "public",
                                "status": "published",
                                "tags": ["学习方法"],
                            },
                        )
                        for i in range(14)
                    ]
                    settings = context.request.get("/api/settings").json()
                    write(
                        "/settings",
                        {
                            "modules": {**settings["modules"], "projects": True, "articles": True},
                            "timezone": "Asia/Shanghai",
                        },
                        "PATCH",
                    )
                    result["fixtures"] = {
                        "notes": len(notes),
                        "questions": len(questions),
                        "articles": len(articles),
                        "folder_id": folder["id"],
                        "question_id": question["id"],
                        "project_id": project["id"],
                    }

                    def record(name, callback):
                        if args.flows and name not in args.flows.split(","):
                            result["flows"].append(
                                {"name": name, "status": "skipped", "reason": "Not selected by --flows"}
                            )
                            return
                        started = time.perf_counter()
                        try:
                            detail = callback() or {}
                            result["flows"].append(
                                {
                                    "name": name,
                                    "status": "passed",
                                    "detail": detail,
                                    "seconds": round(time.perf_counter() - started, 2),
                                }
                            )
                        except Exception as error:
                            result["flows"].append(
                                {
                                    "name": name,
                                    "status": "failed",
                                    "error": str(error),
                                    "trace": traceback.format_exc(),
                                    "url": page.url.replace(base, ""),
                                }
                            )
                            page.screenshot(path=str(shots / (name + "-failure.png")), full_page=True)
                        print(json.dumps(result["flows"][-1], ensure_ascii=False), flush=True)

                    list_query = f"/workspace/content/question?q=RAII&category_id={category['id']}&page=2&sort=title&item={question['id']}"

                    def rapid_filters():
                        page.goto("/workspace/content/note")
                        page_two_urls = []

                        def capture(request):
                            url = urllib.parse.urlparse(request.url)
                            query = urllib.parse.parse_qs(url.query)
                            if url.path == "/api/content" and query.get("page") == ["2"]:
                                page_two_urls.append(query)

                        page.on("request", capture)
                        try:
                            page.get_by_label("搜索内容", exact=True).fill("Alpha")
                            page.get_by_label("发布状态筛选", exact=True).select_option("draft")
                            page.get_by_label("排序方式", exact=True).select_option("title")
                            with page.expect_response(
                                lambda response: "/api/content?" in response.url and "page=2" in response.url
                            ) as received:
                                page.get_by_role("button", name="下一页", exact=True).click()
                            response = received.value
                            assert response.ok
                            assert response.json()["total"] == 55
                            assert len(response.json()["items"]) == 25
                            expect(page.get_by_label("搜索内容", exact=True)).to_have_value("Alpha")
                            assert page_two_urls and all(
                                query.get("q") == ["Alpha"]
                                and query.get("status") == ["draft"]
                                and query.get("sort") == ["title"]
                                for query in page_two_urls
                            ), f"Unexpected page-two query parameters: {page_two_urls}"
                            page.screenshot(path=str(shots / "rapid-filter-page2.png"), animations="disabled")
                            return {
                                "query": "Alpha",
                                "status": "draft",
                                "sort": "title",
                                "page": 2,
                                "matching_records": 55,
                                "page_two_records": 25,
                                "page_two_requests": len(page_two_urls),
                            }
                        finally:
                            page.remove_listener("request", capture)

                    record("rapid-filter-merging", rapid_filters)

                    def question_flow():
                        page.goto(list_query)
                        reader = page.locator(".question-detail .question-reader")
                        expect(
                            reader.get_by_role("heading", name=question["title"], exact=True)
                        ).to_be_visible()
                        for label in ("我的笔记", "代码"):
                            reader.locator("summary", has_text=label).click()
                        expect(reader.get_by_text("PRIVATE_NOTE_SENTINEL", exact=False)).to_be_visible()
                        expect(reader.get_by_text("CODE_SENTINEL", exact=False)).to_be_visible()
                        expect(reader.get_by_role("region", name="关联知识与任务")).to_be_visible()
                        expect(reader.locator("summary", has_text="知识引用与反向引用")).to_be_visible()
                        expect(reader.get_by_role("region", name="答案库", exact=True)).to_have_count(1)
                        expect(reader.locator("summary", has_text="题目来源")).to_have_count(1)
                        page.get_by_role("link", name="全屏查看", exact=True).click()
                        expect(page.locator("h1.question-reader-title")).to_have_text(question["title"])
                        for label in ("我的笔记", "代码"):
                            page.locator(".question-reader-section summary", has_text=label).click()
                        expect(page.get_by_text("PRIVATE_NOTE_SENTINEL", exact=False)).to_be_visible()
                        expect(page.get_by_text("CODE_SENTINEL", exact=False)).to_be_visible()
                        page.locator(".question-more > summary").click()
                        page.get_by_role("link", name="编辑题目", exact=True).click()
                        editor_url = page.url
                        page.reload()
                        expect(page.get_by_role("textbox", name="标题", exact=True)).to_have_value(
                            question["title"]
                        )
                        back = page.locator(".editor-page-head .back-link")
                        expect(back).to_have_attribute("href", list_query)
                        back.click()
                        expect(page.get_by_role("textbox", name="搜索内容", exact=True)).to_have_value("RAII")
                        expect(
                            page.locator(".question-detail").get_by_role("region", name="答案库", exact=True)
                        ).to_have_count(1)
                        expect(page.locator(".question-detail summary", has_text="题目来源")).to_have_count(1)
                        assert urllib.parse.parse_qs(urllib.parse.urlparse(page.url).query)["page"] == ["2"]
                        page.go_back()
                        expect(page.get_by_role("textbox", name="标题", exact=True)).to_be_visible()
                        copied = context.new_page()
                        copied.goto(editor_url)
                        expect(copied.locator(".editor-page-head .back-link")).to_have_attribute(
                            "href", list_query
                        )
                        copied.close()
                        return {
                            "return_url": list_query,
                            "shared_fields_visible": True,
                            "reload_and_new_tab": True,
                            "browser_back": True,
                        }

                    record("question-context-reader", question_flow)

                    def personal_answer_flow():
                        outcomes = []
                        for width, height, content in ((1440, 900, questions[28]), (390, 844, questions[29])):
                            page.set_viewport_size({"width": width, "height": height})
                            route = f"/workspace/content/question?item={content['id']}"
                            page.goto(route)
                            library = page.get_by_role("region", name="答案库", exact=True)
                            expect(library).to_have_count(1)
                            page.get_by_role("tab", name="我的答案", exact=True).click()
                            page.get_by_role("button", name="撰写我的答案", exact=True).click()
                            page.get_by_role("textbox", name="编辑答案正文", exact=True).fill(
                                f"合成个人回答 {width}：按所有权解释资源释放。"
                            )
                            page.get_by_role("button", name="保存新版本", exact=True).click()
                            expect(
                                library.get_by_text(
                                    f"合成个人回答 {width}：按所有权解释资源释放。", exact=True
                                )
                            ).to_be_visible()
                            page.reload()
                            expect(library).to_have_count(1)
                            page.get_by_role("tab", name="我的答案", exact=True).click()
                            expect(
                                library.get_by_text(
                                    f"合成个人回答 {width}：按所有权解释资源释放。", exact=True
                                )
                            ).to_be_visible()
                            expect(page.locator(".answer-reflections summary")).to_have_count(1)
                            page.locator(".answer-reflections summary").click()
                            page.get_by_label("本次学习感悟", exact=True).fill(f"合成学习感悟 {width}")
                            page.get_by_role("button", name="保存感悟", exact=True).click()
                            expect(page.locator(".answer-reflection")).to_contain_text(
                                f"合成学习感悟 {width}"
                            )
                            page.screenshot(
                                path=str(shots / f"personal-answer-{width}.png"), animations="disabled"
                            )
                            page.reload()
                            expect(library).to_have_count(1)
                            expect(page.locator(".answer-reflections summary")).to_have_count(1)
                            page.locator(".answer-reflections summary").click()
                            expect(page.locator(".answer-reflection")).to_contain_text(
                                f"合成学习感悟 {width}"
                            )
                            outcomes.append(
                                {
                                    "width": width,
                                    "single_answer_library": True,
                                    "personal_answer_persisted": True,
                                    "single_reflections": True,
                                }
                            )
                        page.set_viewport_size({"width": 1440, "height": 900})
                        return {"outcomes": outcomes}

                    record("personal-answer-single-instance", personal_answer_flow)

                    def notebook_flow():
                        origin = f"/workspace/notebooks?folder={folder['id']}&q=Alpha&sort=title&page=2"
                        page.goto(origin)
                        expect(page.locator(".v3-file")).to_have_count(5)
                        link = page.get_by_role("link", name="Alpha 合成笔记 50", exact=True)
                        href = link.get_attribute("href")
                        link.click()
                        expect(page.get_by_role("textbox", name="标题", exact=True)).to_have_value(
                            "Alpha 合成笔记 50"
                        )
                        page.reload()
                        back = page.locator(".editor-page-head .back-link")
                        assert "folder=" in back.get_attribute("href") and "page=2" in back.get_attribute(
                            "href"
                        )
                        back.click()
                        expect(page.get_by_role("textbox", name="搜索文档标题")).to_have_value("Alpha")
                        expect(page.locator(".v3-file")).to_have_count(5)
                        expect(
                            page.get_by_role("link", name="Alpha 合成笔记 50", exact=True)
                        ).to_have_attribute("aria-current", "true")
                        copied = context.new_page()
                        copied.goto(href)
                        expect(copied.locator(".editor-page-head .back-link")).to_have_attribute(
                            "href", origin + f"&item={notes[50]['id']}"
                        )
                        copied.close()
                        page.goto(f"/workspace/notebooks?folder={folder['id']}&page=2")
                        first = page.locator(".v3-file").first
                        first_id = int(first.get_attribute("id").removeprefix("notebook-item-"))
                        first.locator("summary").focus()
                        page.keyboard.press("Enter")
                        first.get_by_role("button", name="上移", exact=True).focus()
                        page.keyboard.press("Enter")
                        expect(page.locator(f"#notebook-item-{first_id}")).to_have_count(0)
                        ordered = context.request.get("/api/v3/notebooks").json()["notes"]
                        assert len([n for n in ordered if n["folder_id"] == folder["id"]]) == 55
                        assert next(n["position"] for n in ordered if n["id"] == first_id) == 49
                        return {
                            "page2_count": 5,
                            "return_query": origin,
                            "keyboard_cross_page_order_persisted": True,
                        }

                    record("notebook-context-keyboard", notebook_flow)

                    def interview_flow():
                        page.goto("/workspace")
                        page.get_by_role("button", name="面试回顾", exact=True).click()
                        page.get_by_role("link", name="新建面试回顾", exact=True).click()
                        expect(page.get_by_role("textbox", name="标题", exact=True)).to_be_visible()
                        page.get_by_role("textbox", name="标题", exact=True).fill("合成面试回顾：资源管理")
                        for label, value in (
                            ("实际提问", "请说明 RAII 的异常安全保证。"),
                            ("我的回答", "说明了生命周期，但遗漏了移动语义。"),
                            ("技术薄弱点", "需要补充移动语义与所有权转移。"),
                        ):
                            page.get_by_role("textbox", name=label, exact=True).fill(value)
                        page.get_by_label("搜索已有题目", exact=True).fill("RAII 合成问题 30")
                        page.get_by_role("button", name="关联题目 " + question["title"], exact=True).click()
                        page.get_by_role("button", name="保存", exact=True).click()
                        page.wait_for_url("**/workspace/editor/*")
                        interview_id = int(urllib.parse.urlparse(page.url).path.rsplit("/", 1)[-1])
                        page.reload()
                        expect(page.get_by_role("textbox", name="实际提问", exact=True)).to_contain_text(
                            "RAII"
                        )
                        expect(page.get_by_role("list", name="已关联题目")).to_contain_text(question["title"])
                        page.get_by_role("button", name="加入复习 " + question["title"], exact=True).click()
                        expect(page.get_by_text("已加入今日复习", exact=True)).to_be_visible()
                        stored = context.request.get(f"/api/content/{interview_id}").json()
                        assert stored["extra"]["related_question_ids"] == [question["id"]]
                        assert stored["visibility"] == "private"
                        result["fixtures"]["interview_id"] = interview_id
                        return {
                            "entry": "normal-navigation",
                            "saved_private": True,
                            "related_existing_question": question["id"],
                            "review_scheduled": True,
                        }

                    record("interview-entry-related", interview_flow)

                    def media_flow():
                        page.goto(f"/workspace/editor/{project['id']}")
                        page.get_by_label("上传项目封面", exact=True).set_input_files(str(fixture))
                        expect(page.get_by_role("img", name="当前项目封面", exact=True)).to_be_visible()
                        page.get_by_role("button", name="从附件选择图片", exact=True).click()
                        dialog = page.get_by_role("dialog", name="选择项目图片")
                        expect(dialog.get_by_text("私有附件", exact=True)).to_be_visible()
                        dialog.get_by_role(
                            "button", name="选择图片 synthetic-project-cover.png", exact=True
                        ).click()
                        dialog.get_by_role("button", name="完成选择", exact=True).click()
                        expect(page.get_by_role("button", name="从附件选择图片", exact=True)).to_be_focused()
                        expect(page.get_by_role("img", name="项目图片 1", exact=True)).to_be_visible()
                        page.get_by_role("button", name="保存", exact=True).click()
                        expect(page.get_by_role("button", name="保存", exact=True)).to_be_enabled()
                        page.reload()
                        expect(page.get_by_role("img", name="当前项目封面", exact=True)).to_be_visible()
                        stored = context.request.get(f"/api/content/{project['id']}").json()
                        url = stored["extra"]["cover"]
                        anonymous = browser.new_context(base_url=base)
                        assert anonymous.request.get(url).status == 404
                        anonymous.close()
                        page.locator(".cm-content").first.fill(
                            f"# 项目说明\n\n![合成项目图片]({url})\n\n"
                            "**整理学习资料**：把分散资料变成可检索的知识。\n\n"
                            "## 实现\n\nReact、FastAPI 与 SQLite。"
                        )
                        page.get_by_role("button", name="保存", exact=True).click()
                        expect(page.get_by_role("button", name="保存", exact=True)).to_be_enabled()
                        page.get_by_role("button", name="检查并发布", exact=True).click()
                        publish = page.get_by_role("dialog", name="公开发布检查")
                        expect(
                            publish.get_by_role("button", name="确认公开发布", exact=True)
                        ).to_be_disabled()
                        publish.get_by_role(
                            "checkbox", name="公开附件 synthetic-project-cover.png", exact=True
                        ).check()
                        publish.get_by_role("button", name="公开选中的 1 个附件", exact=True).click()
                        expect(publish.get_by_role("button", name="确认公开发布", exact=True)).to_be_enabled()
                        publish.get_by_role("button", name="确认公开发布", exact=True).click()
                        expect(publish.get_by_role("button", name="访客预览", exact=True)).to_be_visible()
                        page.keyboard.press("Escape")
                        anonymous = browser.new_context(base_url=base)
                        visitor = anonymous.new_page()
                        visitor.on("pageerror", lambda error: result["page_errors"].append(str(error)))
                        visitor.goto(f"/projects/{project['id']}")
                        expect(
                            visitor.get_by_role("heading", name=project["title"], exact=True)
                        ).to_be_visible()
                        assert anonymous.request.get(url).status == 200
                        visitor.get_by_role("img", name="项目封面", exact=True).wait_for(state="visible")
                        assert visitor.get_by_role("img", name="项目封面", exact=True).evaluate(
                            "image => image.naturalWidth > 0"
                        )
                        anonymous.close()
                        return {
                            "uploaded_through_input": True,
                            "selected_existing_attachment": True,
                            "private_before_explicit_consent": True,
                            "publication_after_consent": True,
                            "modal_focus_restored": True,
                        }

                    record("project-media-publication", media_flow)

                    def public_flow():
                        anonymous = browser.new_context(base_url=base)
                        visitor = anonymous.new_page()
                        visitor.on("pageerror", lambda error: result["page_errors"].append(str(error)))
                        try:
                            for route, selector in (
                                ("/blog?q=Alpha&page=2", ".public-article"),
                                ("/projects?q=合成", ".public-project-index > a"),
                            ):
                                visitor.goto(route)
                                if route.startswith("/projects"):
                                    expect(visitor.locator(".public-project-index")).not_to_contain_text("![")
                                    expect(visitor.locator(".public-project-index")).not_to_contain_text(
                                        "/api/files/"
                                    )
                                    expect(visitor.locator(".public-project-index")).to_contain_text(
                                        "整理学习资料"
                                    )
                                link = visitor.locator(selector).first
                                expect(link).to_be_visible()
                                href = link.get_attribute("href")
                                link.click()
                                expect(visitor.locator(".article-detail > .back-link")).to_be_visible()
                                visitor.reload()
                                back = visitor.locator(".article-detail > .back-link")
                                assert urllib.parse.unquote(back.get_attribute("href")) == route
                                back.click()
                                expect(
                                    visitor.get_by_role("textbox", name="搜索内容", exact=True)
                                ).to_have_value("Alpha" if "blog" in route else "合成")
                                copied = anonymous.new_page()
                                copied.goto(href)
                                expect(copied.locator(".article-detail > .back-link")).to_be_visible()
                                assert (
                                    urllib.parse.unquote(
                                        copied.locator(".article-detail > .back-link").get_attribute("href")
                                    )
                                    == route
                                )
                                copied.close()
                            visitor.goto("/tags")
                            visitor.get_by_role("link", name=articles[0]["title"], exact=True).click()
                            expect(visitor.locator(".article-detail > .back-link")).to_have_attribute(
                                "href", "/tags"
                            )
                            visitor.goto("/blog?q=Alpha")
                            far_link = visitor.locator(".public-article").nth(8)
                            far_link.scroll_into_view_if_needed()
                            offset = visitor.evaluate("scrollY")
                            assert offset > 500
                            far_link.click()
                            visitor.locator(".article-detail > .back-link").click()
                            visitor.wait_for_function("offset => Math.abs(scrollY - offset) < 5", arg=offset)
                            return {
                                "blog_page2": True,
                                "project_search": True,
                                "tag_index_return": True,
                                "anonymous_reload_and_new_tab": True,
                                "scroll_restored": offset,
                            }
                        finally:
                            anonymous.close()

                    record("public-search-return", public_flow)

                    routes = [
                        (
                            "question-full",
                            f"/workspace/questions/{question['id']}?returnTo="
                            + urllib.parse.quote(list_query, safe=""),
                            ".question-reader-title",
                            None,
                        ),
                        ("question-side", list_query, ".question-detail .question-reader-title", None),
                        ("notebooks", f"/workspace/notebooks?folder={folder['id']}", ".notebook-title", None),
                        (
                            "notebooks-page2",
                            f"/workspace/notebooks?folder={folder['id']}&page=2",
                            ".notebook-title",
                            None,
                        ),
                        (
                            "project-editor",
                            f"/workspace/editor/{project['id']}",
                            "input.title-input",
                            "media",
                        ),
                        (
                            "project-media-picker",
                            f"/workspace/editor/{project['id']}",
                            "input.title-input",
                            "picker",
                        ),
                        ("public-blog", "/blog?q=Alpha", ".public-article", None),
                        ("public-projects", "/projects", ".public-project-index > a", None),
                        ("public-project", f"/projects/{project['id']}", ".article-title h1", None),
                        ("interview-list", "/workspace/content/interview", ".page-head", None),
                    ]
                    if "interview_id" in result["fixtures"]:
                        routes.append(
                            (
                                "interview-editor",
                                f"/workspace/editor/{result['fixtures']['interview_id']}",
                                "input.title-input",
                                "related",
                            )
                        )
                    auth = context.storage_state()
                    for width, height, theme in [
                        (1440, 900, "light"),
                        (768, 1024, "light"),
                        (390, 844, "light"),
                        (1440, 900, "dark"),
                        (768, 1024, "dark"),
                        (390, 844, "dark"),
                    ]:
                        ctx = browser.new_context(
                            base_url=base,
                            viewport={"width": width, "height": height},
                            storage_state=auth,
                            color_scheme=theme,
                            reduced_motion="reduce",
                        )
                        ctx.add_init_script(
                            "localStorage.setItem('margin-theme', " + json.dumps(theme) + ");"
                        )
                        visual = ctx.new_page()
                        visual.on("pageerror", lambda error: result["page_errors"].append(str(error)))
                        visual.set_default_timeout(15000)
                        for name, route, selector, action in routes:
                            if args.only and name not in args.only.split(","):
                                continue
                            entry = {
                                "page": name,
                                "route": route,
                                "viewport": [width, height],
                                "theme": theme,
                            }
                            filename = f"{name}__{width}x{height}__{theme}.png"
                            try:
                                visual.goto(route)
                                expect(visual.locator(selector).first).to_be_visible()
                                expect(visual.locator(".loading-content")).to_have_count(0)
                                if action == "picker":
                                    visual.get_by_role("button", name="从附件选择图片", exact=True).click()
                                    expect(visual.get_by_role("dialog", name="选择项目图片")).to_be_visible()
                                elif action == "media":
                                    visual.locator(".project-media").scroll_into_view_if_needed()
                                elif action == "related":
                                    visual.locator(".related-question-picker").scroll_into_view_if_needed()
                                visual.evaluate("document.fonts.ready")
                                visual.evaluate(
                                    "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                                )
                                entry["dimensions"] = visual.evaluate(
                                    "() => ({width:innerWidth,scrollWidth:document.documentElement.scrollWidth,scrollX,scrollY})"
                                )
                                entry["status"] = "captured"
                            except Exception as error:
                                entry["status"] = "failed"
                                entry["error"] = str(error)
                            visual.screenshot(path=str(shots / filename), animations="disabled")
                            entry["screenshot"] = "screenshots/" + filename
                            result["screenshots"].append(entry)
                            print(name, width, theme, entry["status"], flush=True)
                        ctx.close()
                    context.close()
                    browser.close()
            finally:
                for process in reversed(processes):
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                (args.output / "results.json").write_text(
                    json.dumps(result, ensure_ascii=False, indent=2) + "\n"
                )
    if result["page_errors"] or any(
        item["status"] == "failed" for item in result["flows"] + result["screenshots"]
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
