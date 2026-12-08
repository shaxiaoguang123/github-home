import { test, expect, type Page } from "@playwright/test";
import path from "node:path";
import { login, mutate, create, fillEditor, unique } from "./helpers";

async function addCategory(page: Page, name: string) {
  await page.goto("/workspace/categories");
  await page.getByRole("button", { name: "新建分类", exact: true }).click();
  await page.getByLabel("分类名称", { exact: true }).fill(name);
  const saved = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/categories") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "保存分类", exact: true }).click();
  const result = await saved;
  expect(result.ok()).toBeTruthy();
  return result.json();
}

test("C UI · detailed question fields, natural tag typing, search and batch category move", async ({
  page,
}) => {
  await login(page);
  const first = await addCategory(page, unique("初始分类"));
  const second = await addCategory(page, unique("移动目标"));
  const title = unique("C++ 所有权与异常安全");
  await page.goto("/workspace/new/question");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await fillEditor(page, "说明 RAII 怎样保证资源释放。");
  for (const [tab, value] of [
    ["标准答案", "让资源的生命周期跟随对象。"],
    ["口述答案", "构造时获取，析构时释放。"],
    ["原理解释", "栈展开会调用已构造对象的析构函数。"],
    ["代码示例", "std::unique_ptr<int> item = std::make_unique<int>(42);"],
    ["学习笔记", "私人复习提醒：区分所有权与借用。"],
    ["易错点", "不要把裸指针的别名当作资源所有者。"],
    ["高频追问", "异常栈展开时会发生什么？"],
  ]) {
    await page.getByRole("tab", { name: tab, exact: true }).click();
    await fillEditor(page, value);
  }
  await page
    .getByLabel("所属分类", { exact: true })
    .selectOption(String(first.id));
  await page.getByLabel("标签", { exact: true }).pressSequentially("C++, RAII");
  await page.getByLabel("难度", { exact: true }).selectOption("hard");
  await page.getByLabel("面试频率", { exact: true }).selectOption("5");
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/content") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const response = await saved;
  expect(response.ok()).toBeTruthy();
  const question = await response.json();
  expect(question).toMatchObject({
    answer: "让资源的生命周期跟随对象。",
    oral_answer: "构造时获取，析构时释放。",
    explanation: "栈展开会调用已构造对象的析构函数。",
    code: "std::unique_ptr<int> item = std::make_unique<int>(42);",
    personal_notes: "私人复习提醒：区分所有权与借用。",
    pitfalls: "不要把裸指针的别名当作资源所有者。",
    followups: "异常栈展开时会发生什么？",
    difficulty: "hard",
    frequency: 5,
  });
  expect(question.tags).toEqual(["C++", "RAII"]);
  await expect(page).toHaveURL((url) => url.pathname === `/workspace/editor/${question.id}`);
  await page.reload();
  await page.getByRole("tab", { name: "口述答案", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toContainText("构造时获取");
  await fillEditor(page, "对象拥有资源，异常退出也会释放。");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/content/${question.id}`)).json())
          .oral_answer,
    )
    .toBe("对象拥有资源，异常退出也会释放。");
  await page.goto("/workspace/content/question");
  await page.getByLabel("搜索内容", { exact: true }).fill(title);
  await page.getByLabel(`选择 ${title}`, { exact: true }).check();
  await page.getByRole("button", { name: "批量修改", exact: true }).click();
  await page
    .getByLabel("移动到分类", { exact: true })
    .selectOption(String(second.id));
  await page
    .getByRole("button", { name: "应用到所选内容", exact: true })
    .click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/content/${question.id}`)).json())
          .category_id,
    )
    .toBe(second.id);
  await page.reload();
  await page.getByLabel("搜索内容", { exact: true }).fill(title);
  await expect(page.getByLabel(`选择 ${title}`, { exact: true })).toBeVisible();
});

test("E UI · category/random session, autosaved answer, rating, pause/resume, wrong book and statistics", async ({
  page,
}) => {
  await login(page);
  const category = await (
    await mutate(page, "/categories", "POST", { name: unique("练习分类") })
  ).json();
  const questions = [];
  for (let i = 0; i < 2; i++)
    questions.push(
      await create(page, "question", {
        title: unique(`主动回忆题 ${i + 1}`),
        answer: `只在展开后出现的参考答案 ${i + 1}`,
        category_id: category.id,
        status: "published",
      }),
    );
  const before = await (
    await page.request.get("/api/analytics?days=365")
  ).json();
  await page.goto("/workspace/practice");
  await page.getByRole("button", { name: /^随机刷题/ }).click();
  const scope = page.getByRole("group", { name: "知识范围", exact: true });
  await expect(scope).toHaveAccessibleDescription("未选择分类时，使用全部题库。");
  await expect(
    scope.getByRole("checkbox", { name: "C++ 开发", exact: true }),
  ).toBeVisible();
  await page.getByRole("searchbox", { name: "搜索知识分类" }).fill(category.name);
  await scope.getByRole("checkbox", { name: category.name, exact: true }).check();
  await page.getByLabel("练习题量", { exact: true }).fill("2");
  const started = page.waitForResponse(
    (r) => r.url().endsWith("/api/practice") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "创建练习", exact: true }).click();
  const session = await (await started).json();
  expect(session.mode).toBe("random");
  expect(session.question_ids).toHaveLength(2);
  const firstQuestion = questions.find((q) => q.id === session.question_ids[0]);
  await expect(
    page.getByText(firstQuestion.answer, { exact: true }),
  ).toHaveCount(0);
  await fillEditor(page, "我先用自己的话说明资源生命周期。");
  await page.getByRole("button", { name: /^显示答案/ }).click();
  await expect(
    page.getByText(firstQuestion.answer, { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: /^完全忘记/ }).click();
  await expect
    .poll(
      async () =>
        (
          await (
            await page.request.get(`/api/content/${firstQuestion.id}`)
          ).json()
        ).wrong,
    )
    .toBe(true);
  await expect(page.getByRole("status").filter({ hasText: "已记录" })).toBeVisible();
  const nextQuestion = page.getByRole("button", { name: "下一题", exact: true });
  await expect(nextQuestion).toBeEnabled();
  await nextQuestion.scrollIntoViewIfNeeded();
  expect(await nextQuestion.evaluate((button) => {
    const rect = button.getBoundingClientRect();
    const target = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
    return target === button || button.contains(target);
  })).toBe(true);
  await nextQuestion.click();
  const draft = "这是一段暂停后仍然保留的独立回答。";
  await fillEditor(page, draft);
  await page.getByRole("button", { name: "稍后继续", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/practice/${session.id}`)).json())
          .status,
    )
    .toBe("paused");
  await page.reload();
  await page
    .getByRole("button", { name: "恢复练习", exact: true })
    .first()
    .click();
  await expect(page.locator(".cm-content").first()).toContainText(draft);
  await page.getByRole("button", { name: /^显示答案/ }).click();
  await page.getByRole("button", { name: /^基本掌握/ }).click();
  // Rating the final unanswered question completes the persisted session.
  await expect(
    page.getByRole("heading", {
      name: "本轮练习复盘",
      exact: true,
    }),
  ).toBeVisible();
  await page.getByRole("link", { name: "查看错题本", exact: true }).click();
  await expect(
    page.getByText(firstQuestion.title, { exact: true }).first(),
  ).toBeVisible();
  const reviewed = await (
    await page.request.get(`/api/content/${firstQuestion.id}`)
  ).json();
  expect(Date.parse(reviewed.review_due)).toBeGreaterThan(Date.now() - 60000);
  const after = await (
    await page.request.get("/api/analytics?days=365")
  ).json();
  expect(after.summary.review_count).toBe(before.summary.review_count + 2);
});

test("J UI · avatar, website name, theme/accent, navigation and home modules reach an anonymous visitor", async ({
  page,
  browser,
}) => {
  await login(page);
  const original = await (await page.request.get("/api/settings")).json();
  const name = unique("页间设置验收");
  try {
    await page.goto("/workspace/settings");
    await page.getByLabel("网站名称", { exact: true }).fill(name);
    await page
      .getByLabel("头像文件", { exact: true })
      .setInputFiles(path.resolve("../tests/fixtures/generated/chinese.png"));
    await expect(
      page.getByRole("img", { name: "头像", exact: true }),
    ).toBeVisible();
    await page.getByRole("tab", { name: "外观与导航", exact: true }).click();
    await page.getByLabel("默认主题", { exact: true }).selectOption("dark");
    await page.locator(".color-control input").nth(1).fill("#315f85");
    await page
      .getByRole("button", { name: "下移项目展示", exact: true })
      .click();
    await page.getByLabel("精选项目", { exact: true }).uncheck();
    await page.getByRole("button", { name: "保存设置", exact: true }).click();
    await expect
      .poll(
        async () =>
          (await (await page.request.get("/api/settings")).json()).site_name,
      )
      .toBe(name);
    await page.reload();
    await expect(page.getByRole("tab", {name: "外观与导航", exact: true})).toHaveAttribute("aria-selected", "true");
    await page.getByRole("tab", {name: "网站信息", exact: true}).click();
    await expect(page.getByLabel("网站名称", { exact: true })).toHaveValue(
      name,
    );
    const saved = await (await page.request.get("/api/settings")).json();
    expect(saved).toMatchObject({ theme: "dark", accent_color: "#315f85" });
    expect(saved.avatar).toMatch(/^\/api\/files\//);
    expect(saved.home_modules).not.toContain("projects");
    expect(saved.nav_order.indexOf("articles")).toBeLessThan(
      saved.nav_order.indexOf("projects"),
    );
    const context = await browser.newContext();
    try {
      const visitor = await context.newPage(),
        origin = new URL(page.url()).origin;
      await visitor.goto(origin + "/");
      await expect(visitor.locator(".brand").first()).toContainText(name);
      await expect(visitor.locator("html")).toHaveAttribute(
        "data-theme",
        "dark",
      );
      await expect(
        visitor.getByRole("heading", { name: "公开项目", exact: true }),
      ).toHaveCount(0);
      const links = await visitor
        .locator(".public-nav a")
        .evaluateAll((a) => a.map((link) => link.getAttribute("href")));
      expect(links.indexOf("/blog")).toBeLessThan(links.indexOf("/projects"));
      expect(
        await visitor
          .locator("html")
          .evaluate((el) =>
            getComputedStyle(el)
              .getPropertyValue("--custom-accent-light")
              .trim(),
          ),
      ).toBe("#315f85");
      await visitor.goto(origin + "/about");
      await expect(
        visitor.getByRole("img", { name: "个人头像", exact: true }),
      ).toBeVisible();
      expect(
        (await visitor.request.get(origin + saved.avatar)).ok(),
      ).toBeTruthy();
    } finally {
      await context.close();
    }
  } finally {
    await mutate(page, "/settings", "PATCH", original);
  }
});
