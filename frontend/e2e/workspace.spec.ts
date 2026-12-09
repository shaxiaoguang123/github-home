import { test, expect, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const stateDirectory = path.resolve(process.cwd(), "../data/e2e");
fs.mkdirSync(stateDirectory, { recursive: true });
const credentialPath = path.join(stateDirectory, "credentials.json");
const credentials = process.env.E2E_PASSWORD
  ? {
      username: process.env.E2E_USERNAME || "verification-admin",
      password: process.env.E2E_PASSWORD,
    }
  : fs.existsSync(credentialPath)
    ? JSON.parse(fs.readFileSync(credentialPath, "utf8"))
    : {
        username: "verification-admin",
        password: randomBytes(24).toString("base64url") + "aA9!",
      };
if (!fs.existsSync(credentialPath) && !process.env.E2E_PASSWORD)
  fs.writeFileSync(credentialPath, JSON.stringify(credentials), {
    mode: 0o600,
  });
const unique = (label: string) => `原创验收 · ${label} · ${randomBytes(12).toString("hex")}`;
const sampleMarkdown = `# 持久化与主动回忆\n\n这是一篇原创验收笔记，验证 C++、中文和 Markdown。\n\n| 机制 | 目的 |\n| --- | --- |\n| RAII | 资源生命周期 |\n\n\`\`\`cpp\nstd::unique_ptr<int> value = std::make_unique<int>(42);\n\`\`\`\n\n$$ E = mc^2 $$\n\n\`\`\`mermaid\nflowchart TD\n  A[学习] --> B[回忆]\n  B --> C[复习]\n\`\`\`\n`;

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("用户名", { exact: true }).fill(credentials.username);
  await page.getByLabel("密码", { exact: true }).fill(credentials.password);
  const setup = page.getByRole("button", { name: "创建我的空间", exact: true });
  if ((await setup.count()) && (await setup.isVisible())) await setup.click();
  else await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace/);
}
async function csrf(page: Page) {
  const r = await page.request.get("/api/auth/me");
  expect(r.ok()).toBeTruthy();
  return (await r.json()).csrf_token as string;
}
async function mutate(page: Page, url: string, method: string, data?: unknown) {
  const result = await page.request.fetch("/api" + url, {
    method,
    data,
    headers: { "X-CSRF-Token": await csrf(page) },
  });
  expect(result.ok(), `${method} ${url}: ${await result.text()}`).toBeTruthy();
  return result;
}
async function create(
  page: Page,
  kind: string,
  fields: Record<string, unknown> = {},
) {
  return (
    await mutate(page, "/content", "POST", {
      kind,
      title: unique(kind),
      body: "原创验收内容",
      ...fields,
    })
  ).json();
}
async function fillEditor(page: Page, value: string, index = 0) {
  const editor = page.locator(".cm-content").nth(index);
  await editor.click();
  await editor.fill(value);
}

// Each test signs in independently. A failure never turns subsequent tests into silent serial skips.
test("A · initialize/login, persistent session, logout and server authorization", async ({
  page,
}) => {
  await login(page);
  await page.reload();
  await expect(page).toHaveURL(/\/workspace/);
  expect((await page.request.get("/api/auth/me")).ok()).toBeTruthy();
  await mutate(page, "/auth/logout", "POST");
  await page.goto("/workspace");
  await expect(page).toHaveURL(/\/login/);
  expect((await page.request.get("/api/content")).status()).toBe(401);
});

test("B · Markdown creation, real preview, refresh, revision and export", async ({
  page,
}) => {
  await login(page);
  const title = unique("Markdown 笔记");
  await page.goto("/workspace/new/note");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await page.getByRole("button",{name:"Markdown 源码",exact:true}).click();
  await fillEditor(page, sampleMarkdown);
  await expect(page.locator(".editor-preview table")).toBeVisible();
  await expect(page.locator(".editor-preview .katex").first()).toBeVisible();
  await expect(page.getByRole("img", { name: "Mermaid 图表" })).toBeVisible();
  await expect(page.locator(".editor-preview .mermaid-diagram svg")).toBeVisible();
  await expect(page.locator(".editor-preview .mermaid-diagram svg")).toContainText("学习");
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/content") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const first = await (await saved).json();
  expect(first.id).toBeGreaterThan(0);
  await page.goto(`/workspace/editor/${first.id}`);
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(title);
  await expect(page.locator(".cm-content").first()).toContainText(
    "持久化与主动回忆",
  );
  await fillEditor(page, "# 修改后的版本\n\n这是第二个真实版本。");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/content/${first.id}`)).json())
          .body,
    )
    .toContain("第二个真实版本");
  await page.getByRole("button", { name: "历史版本", exact: true }).click();
  await page.getByRole("button", { name: "恢复此版本" }).last().click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/content/${first.id}`)).json())
          .body,
    )
    .toContain("持久化与主动回忆");
  const exported = await page.request.get(`/api/content/${first.id}/export`);
  expect(exported.ok()).toBeTruthy();
  expect(await exported.text()).toContain("RAII");
});

test("C · category UI and detailed question persistence/search/batch move", async ({
  page,
}) => {
  await login(page);
  const categoryName = unique("自定义分类");
  await page.goto("/workspace/categories");
  await page.getByRole("button", { name: "新建分类", exact: true }).click();
  await page.getByLabel("分类名称", { exact: true }).fill(categoryName);
  await page.getByRole("button", { name: "保存分类", exact: true }).click();
  await expect(
    page.getByText(categoryName, { exact: true }).first(),
  ).toBeVisible();
  const categories = await (await page.request.get("/api/categories")).json();
  const category = categories.items.find(
    (c: { name: string }) => c.name === categoryName,
  );
  expect(category).toBeTruthy();
  const title = unique("C++ RAII 为什么能管理资源");
  await page.goto("/workspace/new/question");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await fillEditor(page, "# 问题\n解释资源获取即初始化。");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace\/editor\/\d+/);
  const id = Number(new URL(page.url()).pathname.split("/").pop());
  await mutate(page, `/content/${id}`, "PATCH", {
    answer: "对象生命周期管理资源。",
    oral_answer: "构造时获取，析构时释放。",
    followups: "异常时会发生什么？",
    tags: ["C++", "资源管理"],
    difficulty: "medium",
    category_id: category.id,
  });
  await page.reload();
  const query = await (
    await page.request.get("/api/search?q=" + encodeURIComponent("RAII"))
  ).json();
  expect(
    query.items.some((item: { id: number }) => item.id === id),
  ).toBeTruthy();
  const another = await (
    await mutate(page, "/categories", "POST", { name: unique("批量目标") })
  ).json();
  await mutate(page, "/content/batch", "POST", {
    ids: [id],
    action: "update",
    changes: { category_id: another.id },
  });
  expect(
    (await (await page.request.get(`/api/content/${id}`)).json()).category_id,
  ).toBe(another.id);
});

test("D · genuine text PDF correction, metadata, confirmation and duplicate safety", async ({
  page,
}) => {
  test.setTimeout(150_000);
  await login(page);
  const native = Buffer.concat([
    await fs.promises.readFile(
      path.resolve("../tests/fixtures/generated/native.pdf"),
    ),
    Buffer.from(`\n% ${randomBytes(12).toString("hex")}\n`),
  ]);
  const category = await (
    await mutate(page, "/categories", "POST", { name: unique("文档导入分类") })
  ).json();
  await page.goto("/workspace/import");
  const uploaded = page.waitForResponse(
    (r) => r.url().endsWith("/api/import") && r.request().method() === "POST",
  );
  await page
    .getByLabel("上传资料")
    .setInputFiles({
      name: "native.pdf",
      mimeType: "application/pdf",
      buffer: native,
    });
  const response = await uploaded;
  expect(response.ok()).toBeTruthy();
  const job = await response.json();
  expect(job.duplicate).toBe(false);
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/import/${job.id}`)).json()).status,
      { timeout: 90_000 },
    )
    .toBe("ready");
  await page.goto(`/workspace/import/${job.id}`);
  await expect(page).toHaveURL(new RegExp(`/workspace/import/${job.id}$`));
  await page.getByRole("button", {name: "文字校对", exact: true}).click();
  await expect(page.locator(".cm-content").first()).toBeVisible();
  await expect(
    page.locator(".import-original").getByRole("img", { name: "原始资料第 1 页", exact: true }),
  ).toBeVisible();
  const title = unique("C++ RAII 是什么");
  const correction = `1. ${title}\n答案：使用对象生命周期管理资源。\n\n2. ${unique("TCP 为什么三次握手")}\n答案：双方确认各自收发能力。`;
  await fillEditor(page, correction);
  const saved = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/api/import/${job.id}`) &&
      r.request().method() === "PATCH",
  );
  await page.getByRole("button", { name: "保存校对", exact: true }).click();
  expect((await saved).ok()).toBeTruthy();
  await page.getByRole("button", { name: "拆分预览", exact: true }).click();
  await page
    .getByLabel("批量分类", { exact: true })
    .selectOption(String(category.id));
  await page.getByLabel("批量标签", { exact: true }).fill("浏览器OCR,原创验收");
  await page.getByRole("button", { name: "确认入库", exact: true }).click();
  const confirmed = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/api/import/${job.id}/confirm`) &&
      r.request().method() === "POST",
  );
  await page
    .getByRole("dialog", { name: "确认导入这些内容？", exact: true })
    .getByRole("button", { name: "确认保存到知识库", exact: true })
    .click();
  const confirmation = await confirmed;
  expect(confirmation.ok()).toBeTruthy();
  const result = await confirmation.json();
  expect(result.result_ids).toHaveLength(2);
  await expect(
    page.getByRole("heading", { name: "这份资料已经整理入库", exact: true }),
  ).toBeVisible();
  for (const id of result.result_ids) {
    const row = await (await page.request.get(`/api/content/${id}`)).json();
    expect(row.category_id).toBe(category.id);
    expect(row.tags).toEqual(expect.arrayContaining(["浏览器OCR", "原创验收"]));
    expect(row.visibility).toBe("private");
    expect(row.status).toBe("draft");
    expect(row.answer.length).toBeGreaterThan(5);
    expect(row.attachment_ids).toContain(job.attachment_id);
  }
  const same = await (
    await mutate(page, `/import/${job.id}/confirm`, "POST", {})
  ).json();
  expect(same.idempotent).toBe(true);
  expect(same.result_ids).toEqual(result.result_ids);
  await page.getByRole("link", { name: "返回导入中心", exact: true }).click();
  const repeated = page.waitForResponse(
    (r) => r.url().endsWith("/api/import") && r.request().method() === "POST",
  );
  await page
    .getByLabel("上传资料")
    .setInputFiles({
      name: "native.pdf",
      mimeType: "application/pdf",
      buffer: native,
    });
  const duplicate = await (await repeated).json();
  expect(duplicate.duplicate).toBe(true);
  expect(duplicate.id).toBe(job.id);
  expect(duplicate.result_ids).toEqual(result.result_ids);
  const search = await (
    await page.request.get(
      "/api/content?kind=question&q=" + encodeURIComponent(title),
    )
  ).json();
  expect(search.total).toBe(1);
});

test("D2 @ocr · real image/scan cancellation, retry, page results and failed-file recovery", async ({
  page,
}) => {
  test.setTimeout(240_000);
  await login(page);
  for (const filename of ["mixed-questions.png", "scan.pdf"]) {
    await page.goto("/workspace/import");
    const uploaded = page.waitForResponse(
      (r) => r.url().endsWith("/api/import") && r.request().method() === "POST",
    );
    await page
      .getByLabel("上传资料")
      .setInputFiles(path.resolve("../tests/fixtures/generated", filename));
    const response = await uploaded;
    expect(response.ok()).toBeTruthy();
    let job = await response.json();
    // The visual tests may already have recognized this identical image. Start
    // a genuine retry from its ready screen, then cancel using the actual UI.
    await expect.poll(async () =>
      (await (await page.request.get(`/api/import/${job.id}`)).json()).status,
      { timeout: 90_000 },
    ).toBe("ready");
    await page.goto(`/workspace/import/${job.id}`);
    const jobHeader = page.locator(".page-head");
    const requeued = page.waitForResponse(r => r.url().endsWith(`/api/import/${job.id}/retry`) && r.request().method() === "POST");
    const before = await (await page.request.get(`/api/import/${job.id}`)).json();
    await jobHeader.getByRole("button", { name: before.retry_as_new ? "新建识别任务" : "重新识别", exact: true }).click();
    const responseRetry = await requeued;
    expect(responseRetry.ok()).toBeTruthy();
    job = await responseRetry.json();
    if (before.retry_as_new) {
      expect(job.id).not.toBe(before.id);
      expect((await (await page.request.get(`/api/import/${before.id}`)).json()).drafts).toEqual(before.drafts);
    }
    await expect(page.locator(".import-detail .intake-status").filter({ hasText: /等待识别|正在识别/ })).toBeVisible();
    const cancelled = page.waitForResponse(r => r.url().endsWith(`/api/import/${job.id}/cancel`) && r.request().method() === "POST");
    await jobHeader.getByRole("button", { name: "取消任务", exact: true }).click();
    expect((await cancelled).ok()).toBeTruthy();
    await expect(page.locator(".import-detail .intake-status").filter({ hasText: "已取消" })).toBeVisible();
    await jobHeader.getByRole("button", { name: "重新识别", exact: true }).click();
    await expect
      .poll(
        async () =>
          (await (await page.request.get(`/api/import/${job.id}`)).json())
            .status,
        { timeout: 90_000 },
      )
      .toBe("ready");
    const result = await (
      await page.request.get(`/api/import/${job.id}`)
    ).json();
    expect(result.raw_text).toContain("TCP");
    expect(result.options.retry_count).toBeGreaterThan(0);
    expect(result.pages).toHaveLength(1);
    expect(result.pages[0].method).toBe("rapidocr-cpu");
    expect(result.pages[0].blocks.length).toBeGreaterThan(0);
    expect(result.pages[0].blocks[0].box).toHaveLength(4);
    expect(result.pages[0].blocks[0].confidence).toBeGreaterThanOrEqual(0);
    expect(result.pages[0].blocks[0].confidence).toBeLessThanOrEqual(1);
    await page.getByRole("button", { name: "文字校对", exact: true }).click();
    await expect(
      page.locator(".import-original").getByRole("img", { name: "原始资料第 1 页", exact: true }),
    ).toBeVisible({ timeout: 90_000 });
    await page.locator(".import-original summary").filter({ hasText: /^查看原文块位置与置信度$/ }).click();
    await expect(page.locator(".ocr-block-list")).toBeVisible();
    await page.getByRole("button", { name: "放大原图", exact: true }).click();
    await expect(page.locator(".import-preview-toolbar").getByText("120%", { exact: true })).toBeVisible();
    await page
      .getByRole("button", { name: "重新识别本页", exact: true })
      .click();
    await expect
      .poll(
        async () => {
          const current = await (
            await page.request.get(`/api/import/${job.id}`)
          ).json();
          return (
            current.status === "ready" &&
            current.options.retry_count > result.options.retry_count
          );
        },
        { timeout: 90_000 },
      )
      .toBe(true);
  }

  // This original PDF has a genuinely truncated stream. Its internal parser
  // detail stays out of the UI; retry keeps the original for manual correction.
  await page.goto("/workspace/import");
  const failedUpload = page.waitForResponse(
    (r) => r.url().endsWith("/api/import") && r.request().method() === "POST",
  );
  await page
    .getByLabel("上传资料")
    .setInputFiles(
      path.resolve("../tests/fixtures/generated/damaged-content.pdf"),
    );
  const broken = await (await failedUpload).json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/import/${broken.id}`)).json())
          .status,
    )
    .toBe("failed");
  await page.goto(`/workspace/import/${broken.id}`);
  await expect(page.locator(".inline-error")).toContainText("页识别失败");
  const failed = await (await page.request.get(`/api/import/${broken.id}`)).json();
  await page
    .getByRole("button", {
      name: failed.retriable_failed_pages?.length ? "重试失败页" : "重新识别",
      exact: true,
    })
    .click();
  await expect
    .poll(async () => {
      const current = await (
        await page.request.get(`/api/import/${broken.id}`)
      ).json();
      return current.status === "failed" && current.options.retry_count === 1;
    })
    .toBe(true);
  await expect(page.locator(".cm-content").first()).toBeVisible();
  const recovery = `# ${unique("手工恢复损坏资料")}\n\n这是对原始资料人工校对后保存的文本。`;
  await fillEditor(page, recovery);
  await page.getByLabel("拆分方式", { exact: true }).selectOption("note");
  await page.getByRole("button", { name: "拆分预览", exact: true }).click();
  await page.getByRole("button", { name: "确认入库", exact: true }).click();
  const recovered = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/api/import/${broken.id}/confirm`) &&
      r.request().method() === "POST",
  );
  await page
    .getByRole("dialog", { name: "确认导入这些内容？", exact: true })
    .getByRole("button", { name: "确认保存到知识库", exact: true })
    .click();
  const recoveredResult = await (await recovered).json();
  expect(recoveredResult.result_ids).toHaveLength(1);
  const note = await (
    await page.request.get(`/api/content/${recoveredResult.result_ids[0]}`)
  ).json();
  expect(note.kind).toBe("note");
  expect(note.body).toBe(recovery);
  expect(note.visibility).toBe("private");
});

test("E · active recall, self rating, session resume and FSRS due date", async ({
  page,
}) => {
  await login(page);
  const q = await create(page, "question", {
    title: unique("主动回忆"),
    answer: "这是隐藏的标准答案。",
    status: "published",
  });
  await page.goto(`/workspace/practice?question=${q.id}`);
  await page.getByRole("button", { name: "创建练习", exact: true }).click();
  await expect(page.getByRole("button", { name: /^显示答案/ })).toBeVisible();
  await page.getByRole("button", { name: /^显示答案/ }).click();
  await expect(page.getByRole("button", { name: /^完全忘记/ })).toBeVisible();
  await page.getByRole("button", { name: /^完全忘记/ }).click();
  await page.reload();
  const sessions = await (await page.request.get("/api/practice")).json();
  expect(sessions.total).toBeGreaterThan(0);
  const review = await (
    await mutate(page, `/reviews/${q.id}`, "POST", {
      rating: 1,
      answer: "需要复习",
      request_id: unique("feedback"),
    })
  ).json();
  expect(new Date(review.due).getTime()).toBeGreaterThan(Date.now() - 60000);
  expect(review.wrong).toBe(true);
  const history = await (
    await page.request.get(`/api/reviews/${q.id}/history`)
  ).json();
  expect(history.total).toBeGreaterThan(0);
  await page.goto("/workspace/reviews");
  await expect(page.getByRole("heading").first()).toBeVisible();
});

test("F · real plan/task linkage, completion and calendar", async ({
  page,
}) => {
  await login(page);
  const long = await (
    await mutate(page, "/plans", "POST", {
      title: unique("长期路线"),
      kind: "long",
    })
  ).json();
  const short = await (
    await mutate(page, "/plans", "POST", {
      title: unique("本周计划"),
      kind: "short",
      parent_id: long.id,
    })
  ).json();
  await page.goto("/workspace/tasks");
  await page.getByRole("button", { name: "新建任务", exact: true }).click();
  await page.getByLabel("任务标题", { exact: true }).fill(unique("学习任务"));
  await page.getByRole("button", { name: "保存任务", exact: true }).click();
  const task = await (
    await mutate(page, "/tasks", "POST", {
      title: unique("关联任务"),
      plan_id: short.id,
      due_date: new Date().toISOString().slice(0, 10),
    })
  ).json();
  await mutate(page, `/tasks/${task.id}`, "PATCH", { status: "done" });
  const progress = await (
    await page.request.get(`/api/plans/${long.id}`)
  ).json();
  expect(progress.completed_tasks).toBeGreaterThan(0);
  expect(progress.progress).toBe(100);
  await page.goto("/workspace/calendar");
  await expect(page.getByRole("heading").first()).toBeVisible();
});

test("G · algorithm note multiple solutions, edit and export", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/new/algorithm");
  await page.getByLabel("标题", { exact: true }).fill(unique("二分查找"));
  await page.getByRole("button",{name:"Markdown 源码",exact:true}).click();
  await fillEditor(page, "# 二分查找\n\n边界与不变量。");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/editor\/\d+/);
  const id = Number(new URL(page.url()).pathname.split("/").pop());
  await mutate(page, `/content/${id}`, "PATCH", {
    extra: {
      problem_number: "原创练习",
      solutions: [
        {
          title: "闭区间",
          language: "cpp",
          code: "while (l <= r) {}",
          time_complexity: "O(log n)",
          space_complexity: "O(1)",
        },
        {
          title: "半开区间",
          language: "python",
          code: "while left < right: pass",
        },
      ],
      insights: "先写出循环不变量。",
    },
  });
  await page.reload();
  const saved = await (await page.request.get(`/api/content/${id}`)).json();
  expect(saved.extra.solutions).toHaveLength(2);
  expect(
    (await page.request.get(`/api/content/${id}/export`)).ok(),
  ).toBeTruthy();
});

test("H · interview conversion preserves source privacy and relations", async ({
  page,
}) => {
  await login(page);
  const record = await create(page, "interview", {
    title: unique("面试复盘"),
    extra: {
      company: "原创示例公司",
      position: "C++ 学习岗位",
      questions: "解释 epoll",
      weaknesses: "I/O 多路复用",
    },
  });
  await page.goto(`/workspace/editor/${record.id}`);
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(
    record.title,
  );
  const q = await (
    await mutate(page, `/interviews/${record.id}/convert-question`, "POST", {
      title: unique("epoll 原理"),
    })
  ).json();
  const task = await (
    await mutate(page, `/interviews/${record.id}/create-task`, "POST", {
      title: unique("复习 epoll"),
    })
  ).json();
  expect(q.id).toBeGreaterThan(0);
  expect(task.id).toBeGreaterThan(0);
  const current = await (
    await page.request.get(`/api/content/${record.id}`)
  ).json();
  expect(current.extra.related_question_ids).toContain(q.id);
  expect(current.extra.related_task_ids).toContain(task.id);
});

test("I · anonymous browser, original attachment and module privacy agree", async ({
  page,
  browser,
}) => {
  await login(page);
  const settings = await (await page.request.get("/api/settings")).json();
  async function setModuleVisibility(articles: boolean, questions: boolean) {
    await page.goto("/workspace/settings");
    await page.getByRole("tab", { name: "公开权限", exact: true }).click();
    await page.getByRole("checkbox", { name: "公开博客文章", exact: true }).setChecked(articles);
    await page.getByRole("checkbox", { name: "公开八股知识库", exact: true }).setChecked(questions);
    const saved = page.waitForResponse(r => r.url().endsWith("/api/settings") && r.request().method() === "PATCH");
    await page.getByRole("button", { name: "保存设置", exact: true }).click();
    expect((await saved).ok()).toBeTruthy();
  }
  await setModuleVisibility(true, true);
  const attachmentText = unique("原创附件私有内容");
  const upload = await page.request.post("/api/files", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: `privacy-${randomBytes(12).toString("hex")}.txt`,
        mimeType: "text/plain",
        buffer: Buffer.from(attachmentText),
      },
    },
  });
  expect(upload.ok()).toBeTruthy();
  const attachment = await upload.json();
  const publicNote = await create(page, "article", {
    title: unique("允许公开"),
    visibility: "public",
    status: "published",
    body: `公开文字与原始附件分别授权。\n\n[原始资料](${attachment.url})`,
    attachment_ids: [attachment.id],
  });
  const privateNote = await create(page, "note", {
    title: unique("必须私有"),
    visibility: "private",
    status: "published",
  });
  const question = await create(page, "question", {
    title: unique("公开题私有记录"),
    visibility: "public",
    status: "published",
    personal_notes: "PRIVATE_SENTINEL",
    oral_answer: "公开口述答案",
  });
  const privateQuestion = await create(page, "question", {
    title: unique("私有八股"),
    visibility: "private",
    status: "published",
  });
  await mutate(page, `/reviews/${question.id}`, "POST", {
    rating: 1,
    answer: "PRIVATE_REVIEW_SENTINEL",
    request_id: unique("private-review"),
  });
  const anon = await browser.newContext();
  const visitor = await anon.newPage();
  const origin = new URL(page.url()).origin;
  try {
    await visitor.goto(origin + `/content/${publicNote.id}`);
    await expect(
      visitor.getByRole("heading", { name: publicNote.title, level: 1, exact: true }),
    ).toBeVisible();
    expect(
      (
        await visitor.request.get(
          origin + `/api/public/content/${privateNote.id}`,
        )
      ).status(),
    ).toBe(404);
    expect(
      (
        await visitor.request.get(
          origin + `/api/public/content/${privateQuestion.id}`,
        )
      ).status(),
    ).toBe(404);
    expect((await visitor.request.get(origin + "/api/content")).status()).toBe(
      401,
    );
    expect(
      (
        await visitor.request.get(
          origin + `/api/reviews/${question.id}/history`,
        )
      ).status(),
    ).toBe(401);
    expect((await visitor.request.get(origin + attachment.url)).status()).toBe(
      404,
    );
    const publicQ = await visitor.request.get(
      origin + `/api/public/content/${question.id}`,
    );
    expect(await publicQ.text()).not.toContain("PRIVATE_SENTINEL");
    expect(await publicQ.text()).not.toContain("PRIVATE_REVIEW_SENTINEL");
    const search = await visitor.request.get(
      origin + "/api/public/search?q=" + encodeURIComponent(privateNote.title),
    );
    expect((await search.json()).total).toBe(0);

    // The real file-management checkbox authorizes this individual attachment.
    await page.goto("/workspace/files");
    const permissionSaved = page.waitForResponse(
      (r) =>
        r.url().endsWith(`/api/files/${attachment.id}`) &&
        r.request().method() === "PATCH",
    );
    const attachmentPermission = page.getByRole("checkbox", {
        name: `公开附件${attachment.name}`,
        exact: true,
      });
    // This checkbox follows the persisted query, so wait for its asynchronous
    // save/refetch instead of check()'s immediate native-state assertion.
    await attachmentPermission.click();
    expect((await permissionSaved).ok()).toBeTruthy();
    await expect(attachmentPermission).toBeChecked();
    const available = await visitor.request.get(origin + attachment.url);
    expect(available.ok()).toBeTruthy();
    expect(await available.text()).toBe(attachmentText);

    await setModuleVisibility(false, true);
    expect(
      (
        await visitor.request.get(
          origin + `/api/public/content/${publicNote.id}`,
        )
      ).status(),
    ).toBe(404);
    expect((await visitor.request.get(origin + attachment.url)).status()).toBe(
      404,
    );
    const closedSearch = await visitor.request.get(
      origin + "/api/public/search?q=" + encodeURIComponent(publicNote.title),
    );
    expect((await closedSearch.json()).total).toBe(0);
    const publicSettings = await (
      await visitor.request.get(origin + "/api/public/settings")
    ).json();
    expect(publicSettings.nav_order).not.toContain("blog");
    await visitor.goto(origin + "/");
    await expect(visitor.locator('a[href="/blog"]')).toHaveCount(0);
  } finally {
    await setModuleVisibility(Boolean(settings.modules.articles), Boolean(settings.modules.questions));
    await anon.close();
  }
});

test("J · settings persist and propagate to anonymous public appearance", async ({
  page,
  browser,
}) => {
  await login(page);
  await page.goto("/workspace/settings");
  const name = unique("Margin");
  await page.getByLabel("网站名称", { exact: true }).fill(name);
  await page.getByRole("button", { name: "保存设置", exact: true }).click();
  await page.reload();
  await expect(page.getByLabel("网站名称", { exact: true })).toHaveValue(name);
  const anon = await browser.newContext();
  const visitor = await anon.newPage();
  await visitor.goto(new URL(page.url()).origin + "/");
  await expect(visitor.locator(".brand").first()).toContainText(name);
  await anon.close();
  await mutate(page, "/settings", "PATCH", { site_name: "Margin" });
});

test("search · Chinese/English/C++ fields and Ctrl+K ArrowDown Enter navigation", async ({
  page,
}) => {
  await login(page);
  const doc = await create(page, "note", {
    title: unique("锁与 C++"),
    body: "这里解释智能指针和 Linux epoll 的原理。",
    tags: ["事务"],
  });
  const other = await create(page, "note", {
    title: `${doc.title} · 深入说明`,
    body: "用于验证两个真实搜索结果之间的键盘选择。",
  });
  for (const term of ["锁", "指针", "C++", "Linux", "事务"]) {
    const result = await (
      await page.request.get("/api/search?q=" + encodeURIComponent(term))
    ).json();
    expect(
      result.items.some((r: { id: number }) => r.id === doc.id),
      term,
    ).toBeTruthy();
  }
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog", {
    name: "搜索与快捷操作",
    exact: true,
  });
  await expect(dialog).toBeVisible();
  const input = dialog.getByRole("combobox", { name: "全局搜索", exact: true });
  await input.fill(doc.title);
  const options = dialog.getByRole("option");
  await expect(options).toHaveCount(2);
  await expect(options.first()).toHaveAttribute("aria-selected", "true");
  await expect(dialog.getByRole("listbox")).toHaveAttribute(
    "aria-busy",
    "false",
  );
  const secondTitle = await options.nth(1).locator("strong").innerText();
  const selected = [doc, other].find((item) => item.title === secondTitle);
  expect(selected).toBeTruthy();
  await input.press("ArrowDown");
  await expect(options.nth(1)).toHaveAttribute("aria-selected", "true");
  await expect(input).toHaveAttribute(
    "aria-activedescendant",
    (await options.nth(1).getAttribute("id")) as string,
  );
  await input.press("Enter");
  await expect(page).toHaveURL((url) => url.pathname === `/workspace/editor/${selected.id}`);
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(
    selected.title,
  );
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.keyboard.press("Control+k");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("timer · pause/resume survives reload and updates real analytics", async ({
  page,
}) => {
  await login(page);
  const running = await (
    await mutate(page, "/study/start", "POST", { title: unique("专注") })
  ).json();
  await page.reload();
  const active = await (await page.request.get("/api/study/active")).json();
  expect(active.id).toBe(running.id);
  await mutate(page, `/study/${running.id}/pause`, "POST");
  await mutate(page, `/study/${running.id}/resume`, "POST");
  await mutate(page, `/study/${running.id}/stop`, "POST");
  await mutate(page, `/study/${running.id}`, "PATCH", {
    started_at: new Date(Date.now() - 180000).toISOString(),
    elapsed_seconds: 120,
  });
  const stats = await (await page.request.get("/api/analytics")).json();
  expect(stats.summary.today_seconds).toBeGreaterThanOrEqual(120);
  const exported = await page.request.get("/api/study/export");
  expect(await exported.text()).toContain("专注");
});

// Keep restoration last: it deliberately invalidates every browser session.
// The Playwright launcher/CI provides a disposable, real application database.
test("K · browser backup, integrity validation, actual restore and reauthentication", async ({
  page,
}) => {
  test.setTimeout(180_000);
  await login(page);
  const originalSettings = await (
    await page.request.get("/api/settings")
  ).json();
  const snapshotName = unique("备份配置");
  const attachmentText = unique("备份附件原文");
  const upload = await page.request.post("/api/files", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: `snapshot-${randomBytes(12).toString("hex")}.txt`,
        mimeType: "text/plain",
        buffer: Buffer.from(attachmentText),
      },
    },
  });
  expect(upload.ok()).toBeTruthy();
  const attachment = await upload.json();
  const category = await (
    await mutate(page, "/categories", "POST", { name: unique("备份关联分类") })
  ).json();
  const note = await create(page, "note", {
    title: unique("备份笔记"),
    body: "备份前的原始笔记。",
    category_id: category.id,
    attachment_ids: [attachment.id],
  });
  const question = await create(page, "question", {
    title: unique("备份八股"),
    answer: "备份前的标准答案。",
    category_id: category.id,
    tags: ["恢复验收"],
  });
  const plan = await (
    await mutate(page, "/plans", "POST", {
      title: unique("备份计划"),
      kind: "long",
    })
  ).json();
  const task = await (
    await mutate(page, "/tasks", "POST", {
      title: unique("备份任务"),
      plan_id: plan.id,
      status: "done",
    })
  ).json();
  await mutate(page, "/settings", "PATCH", { site_name: snapshotName });

  await page.goto("/workspace/settings");
  await page.getByRole("tab", { name: "备份恢复", exact: true }).click();
  const generated = page.waitForResponse(
    (r) => r.url().endsWith("/api/backup") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "创建完整备份", exact: true }).click();
  const backupResponse = await generated;
  expect(backupResponse.ok()).toBeTruthy();
  const backup = await backupResponse.json();
  expect(backup.size).toBeGreaterThan(1000);
  const download = await page.request.get(backup.url);
  expect(download.ok()).toBeTruthy();
  const archive = await download.body();

  // Create genuine post-snapshot changes; restoration must undo them.
  await mutate(page, `/content/${note.id}`, "PATCH", {
    body: "恢复后不应保留的笔记修改。",
  });
  await mutate(page, `/content/${question.id}`, "PATCH", {
    answer: "恢复后不应保留的答案。",
    category_id: null,
  });
  await mutate(page, `/files/${attachment.id}`, "PATCH", {
    name: `changed-${randomBytes(12).toString("hex")}.txt`,
  });
  await mutate(page, `/tasks/${task.id}`, "PATCH", { status: "todo" });
  await mutate(page, "/settings", "PATCH", {
    site_name: unique("备份后的配置"),
  });
  const afterSnapshot = await create(page, "note", {
    title: unique("备份后新建内容"),
  });

  await page.getByLabel("备份 ZIP 文件", { exact: true }).setInputFiles({
    name: backup.filename,
    mimeType: "application/zip",
    buffer: archive,
  });
  const validated = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/backup/validate") &&
      r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "校验备份", exact: true }).click();
  const validationResponse = await validated;
  expect(validationResponse.ok()).toBeTruthy();
  const validation = await validationResponse.json();
  expect(validation.valid).toBe(true);
  expect(
    validation.manifest.files.some(
      (file: { path: string }) => file.path === "database.sqlite3",
    ),
  ).toBe(true);
  expect(
    validation.manifest.files.some((file: { path: string }) =>
      file.path.startsWith("uploads/"),
    ),
  ).toBe(true);
  await page
    .locator(".backup-validation")
    .getByRole("textbox", { name: "输入 RESTORE 确认恢复", exact: true })
    .fill("RESTORE");
  const restored = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/backup/restore") &&
      r.request().method() === "POST",
  );
  await page.locator(".backup-validation").getByRole("button", { name: "恢复此备份", exact: true }).click();
  const restoreResponse = await restored;
  expect(restoreResponse.ok()).toBeTruthy();
  const restoration = await restoreResponse.json();
  expect(restoration.ok).toBe(true);
  expect(restoration.previous_backup).toMatch(/^folio-.*\.zip$/);
  await expect(page).toHaveURL(/\/login$/);
  expect((await page.request.get("/api/content")).status()).toBe(401);
  await login(page);

  const restoredNote = await (
    await page.request.get(`/api/content/${note.id}`)
  ).json();
  expect(restoredNote.body).toBe("备份前的原始笔记。");
  expect(restoredNote.category_id).toBe(category.id);
  expect(restoredNote.attachment_ids).toContain(attachment.id);
  const restoredQuestion = await (
    await page.request.get(`/api/content/${question.id}`)
  ).json();
  expect(restoredQuestion.answer).toBe("备份前的标准答案。");
  expect(restoredQuestion.category_id).toBe(category.id);
  expect(restoredQuestion.tags).toContain("恢复验收");
  expect(
    (await (await page.request.get(`/api/files/${attachment.id}`)).json()).name,
  ).toBe(attachment.name);
  expect(await (await page.request.get(attachment.url)).text()).toBe(
    attachmentText,
  );
  const restoredTask = await (
    await page.request.get(`/api/tasks/${task.id}`)
  ).json();
  expect(restoredTask.status).toBe("done");
  expect(restoredTask.plan_id).toBe(plan.id);
  expect(
    (await (await page.request.get("/api/settings")).json()).site_name,
  ).toBe(snapshotName);
  expect(
    (await page.request.get(`/api/content/${afterSnapshot.id}`)).status(),
  ).toBe(404);
  const backups = await (await page.request.get("/api/backup")).json();
  expect(
    backups.items.some(
      (item: { filename: string }) =>
        item.filename === restoration.previous_backup,
    ),
  ).toBe(true);
  await page.goto(`/workspace/editor/${note.id}`);
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(
    note.title,
  );
  await expect(page.locator(".v3-document,.cm-content").first()).toContainText(
    "备份前的原始笔记",
  );
  await mutate(page, "/settings", "PATCH", {
    site_name: originalSettings.site_name,
  });
});
