"""Independent local production visual audit on synthetic data.
No repository source is modified. Chromium and Uvicorn share this process namespace.
"""

import asyncio
import json
import os
import secrets
import subprocess
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright, expect

REPO = Path(__file__).resolve().parents[1]
OUT = Path(os.environ["VISUAL_EVIDENCE_DIR"]).resolve()
DATA = OUT / "runtime"
PORT = os.environ.get("VISUAL_PORT", "8166")
BASE = "http://127.0.0.1:" + PORT
VERSION = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
SOURCE_DIFF = subprocess.check_output(["git", "diff", "--stat"], cwd=REPO, text=True)
SIZES = [(1920, 1080), (1440, 900), (1280, 800), (1024, 768), (768, 1024), (390, 844), (360, 800)]
THEMED = [(w, h, "light") for w, h in SIZES] + [(1440, 900, "dark"), (768, 1024, "dark"), (390, 844, "dark")]
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "screenshots").mkdir(exist_ok=True)
DATA.mkdir(parents=True, exist_ok=True)
log = (OUT / "service.log").open("a")
env = {
    **os.environ,
    "WORKSPACE_DATA_DIR": str(DATA),
    "DATABASE_URL": f"sqlite:///{DATA / 'workspace.sqlite3'}",
    "PYTHONPATH": str(REPO / "backend"),
    "OCR_WORKER_ENABLED": "1",
}
service = subprocess.Popen(
    [str(REPO / ".venv/bin/python"), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", PORT],
    cwd=REPO,
    env=env,
    stdout=log,
    stderr=subprocess.STDOUT,
)
for _ in range(300):
    try:
        with urllib.request.urlopen(BASE + "/api/health", timeout=1) as r:
            if r.status == 200:
                break
    except Exception:
        if service.poll() is not None:
            raise RuntimeError("service exited")
        time.sleep(0.2)
else:
    raise RuntimeError("service timeout")


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE", "/tmp/chromium"),
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        ctx = await browser.new_context(
            base_url=BASE, viewport={"width": 1440, "height": 900}, reduced_motion="reduce"
        )
        password = secrets.token_urlsafe(24) + "aA9!"
        status = (await (await ctx.request.get("/api/auth/status")).json())["initialized"]
        creds = DATA / "credentials.json"
        if status:
            saved = json.loads(creds.read_text())
            r = await ctx.request.post("/api/auth/login", data=saved)
        else:
            saved = {"username": "visual-audit", "password": password}
            r = await ctx.request.post("/api/auth/setup", data=saved)
            creds.write_text(json.dumps(saved))
            creds.chmod(0o600)
        if not r.ok:
            raise RuntimeError("synthetic account setup failed " + await r.text())
        csrf = (await r.json())["csrf_token"]

        async def write(path, data=None, method="POST"):
            res = await ctx.request.fetch(
                "/api" + path, method=method, data=data, headers={"X-CSRF-Token": csrf}
            )
            if not res.ok:
                raise RuntimeError(f"{method} {path} {res.status} " + await res.text())
            return await res.json()

        seed = await write("/admin/seed-demo", {})
        settings = await (await ctx.request.get("/api/settings")).json()
        await write(
            "/settings",
            {
                "modules": {**settings["modules"], "projects": True, "articles": True, "about": True},
                "timezone": "Asia/Shanghai",
            },
            "PATCH",
        )
        items = (await (await ctx.request.get("/api/content?page_size=200")).json())["items"]

        def pick(kind):
            return next(x for x in items if x["kind"] == kind)

        note, question, project, article = map(pick, ["note", "question", "project", "article"])
        await write("/content/" + str(question["id"]) + "/personal", {"favorite": True}, "PATCH")
        if not any(x["kind"] == "interview" for x in items):
            interview = await write(
                "/content",
                {
                    "kind": "interview",
                    "title": "合成演示 · C++ 开发面试回顾",
                    "body": "# 本次面试回顾\n\n本记录仅为视觉审查合成示例，不代表真实面试。\n\n## 回答不足\n\n应先说明对象所有权，再解释异常安全。\n\n## 后续改进\n\n复习 RAII 和智能指针。",
                    "tags": ["C++", "合成示例"],
                    "extra": {
                        "demo": True,
                        "company": "合成示例公司",
                        "position": "C++ 开发",
                        "round": "技术一面",
                        "date": "2026-12-08",
                        "related_question_ids": [question["id"]],
                    },
                },
            )
        else:
            interview = pick("interview")
        synthetic_titles = [
            "合成示例 · std::mutex 与 std::atomic 的适用场景有什么区别？",
            "合成示例 · 条件变量为什么通常要在循环中检查谓词？",
            "合成示例 · 线程池如何处理任务提交、唤醒与安全退出？",
            "合成示例 · unique_ptr、shared_ptr 与 weak_ptr 的所有权边界",
            "合成示例 · C++ 模板参数推导失败时应该如何定位？",
            "合成示例 · TCP 粘包与应用层消息边界如何处理？",
            "合成示例 · Linux epoll 的边缘触发需要注意哪些问题？",
            "合成示例 · RAG 中混合检索和重排序分别解决什么问题？",
            "合成示例 · ROS2 的 Topic、Service 和 Action 如何选择？",
            "合成示例 · 设计一套支持取消与异常处理的线程池接口",
            "合成示例 · C++ 移动语义、完美转发和引用折叠之间的关系",
            "合成示例 · 数据库事务隔离级别与并发一致性分析",
        ]
        existing_titles = {x["title"] for x in items}
        for i, title in enumerate(synthetic_titles):
            if title not in existing_titles:
                await write(
                    "/content",
                    {
                        "kind": "question",
                        "title": title,
                        "body": "用于检查长标题、分类与列表密度的原创合成问题。",
                        "answer": "这是视觉审查用的合成参考答案，未调用外部模型。",
                        "category_id": question.get("category_id"),
                        "tags": ["C++" if i < 5 else "系统基础", "合成示例"],
                        "extra": {"demo": True},
                        "difficulty": ["easy", "medium", "hard"][i % 3],
                    },
                )
        await write(
            "/v2/projects/" + str(project["id"]),
            {
                "dossier": "# 合成技术档案\n\n用于视觉审查，包含模块职责、实现方案和测试范围。",
                "contribution": "合成示例：完成文档整理、题库管理与测试。",
                "github_repo": "",
                "check_interval": "off",
            },
            "PUT",
        )
        notebooks = await (await ctx.request.get("/api/v3/notebooks")).json()
        if not notebooks["folders"]:
            await write("/v3/notebooks/folders", {"name": "合成示例 · C++ 学习", "parent_id": None})
        practice = await write("/practice", {"mode": "recall", "question_ids": [question["id"]], "limit": 1})
        upload = await ctx.request.post(
            "/api/import",
            headers={"X-CSRF-Token": csrf},
            multipart={
                "file": {
                    "name": "视觉审查-合成题目.png",
                    "mimeType": "image/png",
                    "buffer": (REPO / "tests/fixtures/generated/mixed-questions.png").read_bytes(),
                }
            },
        )
        import_job = await upload.json() if upload.ok else None
        (OUT / "data-preparation.json").write_text(
            json.dumps(
                {
                    "origin": "Repository seed_demo plus explicitly synthetic audit content; no fabricated review/learning history.",
                    "seed_demo": seed,
                    "account": "visual-audit",
                    "note_id": note["id"],
                    "question_id": question["id"],
                    "project_id": project["id"],
                    "article_id": article["id"],
                    "interview_id": interview["id"],
                    "practice_id": practice["id"],
                    "synthetic_questions": synthetic_titles,
                    "import_job": import_job,
                    "import_upload_status": upload.status,
                    "version": VERSION,
                    "working_tree_changes": SOURCE_DIFF,
                    "browser": browser.version,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        auth = await ctx.storage_state()
        routes = [
            ("dashboard", "/workspace", "学习总览", None),
            ("notebooks", "/workspace/notebooks", "我的文档", None),
            ("note-editor", "/workspace/editor/" + str(note["id"]), None, "editor"),
            ("questions", "/workspace/content/question", None, "content"),
            (
                "question-list-detail",
                "/workspace/content/question?item=" + str(question["id"]),
                None,
                "content",
            ),
            ("question-full", "/workspace/questions/" + str(question["id"]), question["title"], None),
            ("question-new", "/workspace/new/question", None, "editor"),
            ("favorites", "/workspace/favorites", None, "content"),
            ("wrong", "/workspace/wrong", None, "content"),
            ("practice", "/workspace/practice", "主动回忆", None),
            ("practice-session", "/workspace/practice?session=" + str(practice["id"]), None, "practice"),
            ("reviews", "/workspace/reviews", "间隔复习", None),
            ("import", "/workspace/import", "资料导入", None),
            ("projects", "/workspace/content/project", None, "content"),
            ("project-editor", "/workspace/editor/" + str(project["id"]), None, "editor"),
            ("dossiers", "/workspace/dossiers?project=" + str(project["id"]), None, "dossier"),
            ("plans", "/workspace/plans", "学习计划", None),
            ("tasks", "/workspace/tasks", "学习任务", None),
            ("calendar", "/workspace/calendar", "学习日历", None),
            ("study", "/workspace/study", "专注与复盘", None),
            ("analytics", "/workspace/analytics", "学习统计", None),
            ("settings", "/workspace/settings", "设置与管理", None),
            ("privacy", "/workspace/settings?tab=privacy", "设置与管理", "privacy"),
            ("models", "/workspace/models", None, "models"),
            ("categories", "/workspace/categories", "分类与标签", None),
            ("files", "/workspace/files", "文件与附件", None),
            ("public-home", "/", None, "public"),
            ("public-about", "/about", None, "public"),
            ("public-projects", "/projects", None, "public"),
            ("public-project-detail", "/projects/" + str(project["id"]), project["title"], "public"),
            ("public-blog", "/blog", None, "public"),
            ("public-article-detail", "/blog/" + str(article["id"]), article["title"], "public"),
            ("interviews", "/workspace/content/interview", None, "content"),
            ("interview-editor", "/workspace/editor/" + str(interview["id"]), None, "editor"),
            ("archive", "/workspace/research", None, "archive"),
        ]
        if import_job and import_job.get("id"):
            routes.append(
                ("import-correction", "/workspace/import/" + str(import_job["id"]), None, "correction")
            )
        (OUT / "routes.json").write_text(json.dumps(routes, ensure_ascii=False, indent=2))
        queue = asyncio.Queue()
        only = os.getenv("VISUAL_ONLY", "")
        for route in routes:
            if only and route[0] not in only.split(","):
                continue
            for wh in THEMED:
                await queue.put((route, wh))
        manifest = []
        manifest_log = (OUT / "manifest.jsonl").open("w")
        expected = queue.qsize()
        print("START", expected, "screenshots", flush=True)
        lock = asyncio.Lock()

        async def worker(worker_id):
            while not queue.empty():
                try:
                    route, (w, h, theme) = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                key, url, title, action = route
                started = time.time()
                context = await browser.new_context(
                    base_url=BASE,
                    storage_state=auth,
                    viewport={"width": w, "height": h},
                    color_scheme=theme,
                    reduced_motion="reduce",
                )
                await context.add_init_script(
                    "localStorage.setItem('margin-theme'," + json.dumps(theme) + ");"
                )
                page = await context.new_page()
                errors = []
                console = []
                failed = []
                http = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
                page.on(
                    "requestfailed",
                    lambda r: failed.append({"url": r.url.replace(BASE, ""), "failure": r.failure}),
                )
                page.on(
                    "response",
                    lambda r: (
                        http.append({"url": r.url.replace(BASE, ""), "status": r.status})
                        if r.status >= 400
                        else None
                    ),
                )
                filename = f"{key}__{w}x{h}__{theme}.png"
                entry = {
                    "page": key,
                    "route": url,
                    "viewport": {"width": w, "height": h},
                    "theme": theme,
                    "screenshot": "screenshots/" + filename,
                    "synthetic_data": True,
                }
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                    if url.startswith("/workspace"):
                        await expect(page.locator("#workspace-main")).to_be_visible(timeout=20000)
                    else:
                        await expect(page.locator("main")).to_be_visible(timeout=20000)
                    await expect(page.locator(".loading-content")).to_have_count(0, timeout=20000)
                    if title:
                        await expect(page.get_by_role("heading", name=title, exact=True).first).to_be_visible(
                            timeout=10000
                        )
                    if action == "editor":
                        await expect(page.get_by_role("textbox", name="标题", exact=True)).to_be_visible(
                            timeout=12000
                        )
                    elif action == "content":
                        await expect(page.get_by_role("textbox", name="搜索内容", exact=True)).to_be_visible(
                            timeout=12000
                        )
                    elif action == "privacy":
                        tab = page.get_by_role("tab", name="公开权限", exact=True)
                        await tab.click()
                        await expect(tab).to_have_attribute("aria-selected", "true")
                    elif action == "correction":
                        tab = page.get_by_role("button", name="文字校对", exact=True)
                        if await tab.count():
                            await tab.click()
                    elif action == "dossier":
                        selects = page.locator("select")
                        if await selects.count():
                            await selects.last.select_option(str(project["id"]))
                    await page.evaluate("document.fonts.ready")
                    await page.evaluate(
                        "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
                    )
                    await page.wait_for_timeout(280)
                    entry["dom"] = await page.evaluate("""() => {
                      const dims=(s)=>Array.from(document.querySelectorAll(s)).filter(e=>{const b=e.getBoundingClientRect();return b.width&&b.height}).slice(0,12).map(e=>{const b=e.getBoundingClientRect();return {tag:e.tagName,cls:e.className?.baseVal??e.className,x:b.x,y:b.y,width:b.width,height:b.height,text:e.innerText?.slice(0,110)}});
                      const visible=e=>{const b=e.getBoundingClientRect();const s=getComputedStyle(e);return b.width&&b.height&&s.visibility!='hidden'&&s.display!='none'};
                      const all=[...document.querySelectorAll('body *')];
                      const overflow=all.filter(e=>visible(e)).map(e=>({e,b:e.getBoundingClientRect()})).filter(({e,b})=>b.right>innerWidth+2||b.left<-2).filter(({e})=>!e.closest('.sidebar:not(.mobile-open)')).slice(0,35).map(({e,b})=>({tag:e.tagName,cls:typeof e.className==='string'?e.className:'',x:b.x,width:b.width,right:b.right,text:e.innerText?.slice(0,90)}));
                      const controls=all.filter(e=>e.matches('button,input,select,textarea,a[role=button]')&&visible(e)).map(e=>{const b=e.getBoundingClientRect();return {tag:e.tagName,text:e.innerText?.slice(0,45)||e.getAttribute('aria-label'),x:b.x,y:b.y,w:b.width,h:b.height}}).filter(v=>v.y<innerHeight&&v.y+v.h>0);
                      return {scrollWidth:document.documentElement.scrollWidth,clientWidth:document.documentElement.clientWidth,
                        scrollHeight:document.documentElement.scrollHeight,clientHeight:document.documentElement.clientHeight,
                        title:document.title,visibleHeadings:all.filter(e=>e.matches('h1,h2,h3')&&visible(e)).map(e=>e.innerText).slice(0,30),
                        bounds:{main:dims('main'),sidebar:dims('.sidebar'),topbar:dims('.workspace-topbar'),pagehead:dims('.page-head'),dialog:dims('[role=dialog]'),mobileNav:dims('.v3-mobile'),editor:dims('.editor-layout,.content-layout,.v3-notebooks,.v3-controls')},
                        overflowElements:overflow,aboveFoldControls:controls,
                        bodyText:document.body.innerText.slice(0,14000),theme:document.documentElement.dataset.theme};
                    }""")
                    await page.screenshot(path=str(OUT / "screenshots" / filename), animations="disabled")
                    if key in [
                        "note-editor",
                        "question-new",
                        "privacy",
                        "models",
                        "dossiers",
                        "interview-editor",
                        "public-article-detail",
                    ] and (w, h, theme) in [(1440, 900, "light"), (390, 844, "light")]:
                        full = filename.replace(".png", "__full.png")
                        await page.screenshot(
                            path=str(OUT / "screenshots" / full), full_page=True, animations="disabled"
                        )
                        entry["full_screenshot"] = "screenshots/" + full
                    entry["status"] = "captured"
                except Exception as e:
                    entry["status"] = "capture-with-error"
                    entry["error"] = str(e)
                    try:
                        await page.screenshot(path=str(OUT / "screenshots" / filename), animations="disabled")
                    except Exception:
                        pass
                    try:
                        entry["body_text_on_error"] = await page.locator("body").inner_text()
                    except Exception:
                        pass
                entry.update(
                    page_errors=errors,
                    console_errors=console,
                    network_failed=failed,
                    http_errors=http,
                    seconds=round(time.time() - started, 2),
                    actual_url=page.url.replace(BASE, ""),
                )
                await context.close()
                async with lock:
                    manifest.append(entry)
                    manifest_log.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    manifest_log.flush()
                    (OUT / "progress.json").write_text(
                        json.dumps(
                            {
                                "done": len(manifest),
                                "expected": expected,
                                "last": key,
                                "size": [w, h, theme],
                                "status": entry["status"],
                            },
                            ensure_ascii=False,
                        )
                    )
                    print(
                        len(manifest),
                        "/",
                        expected,
                        key,
                        w,
                        theme,
                        entry["status"],
                        entry.get("dom", {}).get("scrollWidth"),
                        flush=True,
                    )
                queue.task_done()

        await asyncio.gather(*(worker(i) for i in range(2)))
        manifest_log.close()
        (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
        if import_job and import_job.get("id"):
            rr = await ctx.request.get("/api/import/" + str(import_job["id"]))
            (OUT / "import-outcome.json").write_text(
                json.dumps(await rr.json(), ensure_ascii=False, indent=2)
            )
        await ctx.close()
        await browser.close()
        print("COMPLETE", len(manifest), flush=True)


try:
    asyncio.run(main())
finally:
    service.terminate()
    try:
        service.wait(timeout=10)
    except subprocess.TimeoutExpired:
        service.kill()
    log.close()
