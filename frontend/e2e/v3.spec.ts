import { test, expect } from "@playwright/test";
import { login, unique, create, mutate } from "./helpers";
test("V3 overview, independent folders, rich editing and archive", async ({
  page,
}) => {
  await login(page);
  await mutate(page, "/settings", "PATCH", {
    dashboard_modules: ["today"],
    dashboard_sizes: { today: "wide" },
    dashboard_range: 1,
  });
  await page.reload();
  await expect(page.getByRole("heading", { name: "学习总览" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "活动年份" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "活动类型" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "今日任务 →" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "继续学习" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "最近动态" })).toBeVisible();
  await expect(page.getByText(/模块顺序|模块大小/)).toHaveCount(0);
  await expect(page.locator(".v3-year button")).toHaveCount(365);
  await page.goto("/workspace/notebooks");
  const folder = unique("目录"),
    note = unique("文档");
  await page.getByRole("button", { name: "新建文件夹" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill(folder);
  await page.getByRole("dialog").getByRole("button", { name: "确定" }).click();
  await expect(page.getByRole("heading", { name: folder })).toBeVisible();
  await page.getByRole("button", { name: "新建文档" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill(note);
  await page.getByRole("dialog").getByRole("button", { name: "确定" }).click();
  const editor = page.locator(".v3-document");
  await editor.fill("V3 文档持久化");
  await expect(
    page.getByText(/已保存/, { exact: false }).first(),
  ).toBeVisible();
  await page.reload();
  await expect(editor).toContainText("V3 文档持久化");
  await page.goto("/workspace");
  const overview = await (await page.request.get("/api/v3/overview")).json();
  await page
    .getByRole("button", { name: new RegExp("^" + overview.today + " ") })
    .click();
  await expect(
    page.getByRole("link", { name: "笔记 · " + note, exact: true }),
  ).toBeVisible();
  await page.goto("/workspace/research");
  await expect(
    page.getByRole("heading", { name: "历史研究归档" }),
  ).toBeVisible();
});
test("overview fits requested viewports", async ({ page }, info) => {
  test.setTimeout(180000);
  await login(page);
  for (const [width, height] of [
    [360, 800],
    [375, 667],
    [390, 844],
    [393, 852],
    [430, 932],
    [768, 1024],
    [1024, 768],
    [1366, 768],
    [1440, 900],
    [1536, 864],
    [1920, 1080],
    [2560, 1440],
    [3440, 1440],
  ]) {
    for (const theme of ["light", "dark"] as const) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.goto("/workspace");
      await expect(page.locator(".v3-year")).toBeVisible();
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        String(width),
      ).toBeTruthy();
      await page.waitForFunction(() =>
        document
          .getAnimations()
          .every(
            (a) =>
              a.playState !== "running" ||
              a.effect?.getTiming().iterations === Infinity,
          ),
      );
      await page.screenshot({
        path: info.outputPath(width + "-" + theme + ".png"),
      });
    }
  }
});

test("full question switches independent answers and retains stars", async ({
  page,
}) => {
  await login(page);
  const q = await create(page, "question", { answer: "参考内容" });
  await mutate(page, "/v3/answers/" + q.id, "POST", {
    kind: "personal",
    label: "我的表达",
    body_md: "自己的话",
  });
  await page.goto("/workspace/questions/" + q.id);
  await expect(page.getByText("参考内容", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "我的答案" }).click();
  await page.getByRole("button", { name: "5 星", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "5 星", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await page.getByRole("tab", { name: "我的答案" }).click();
  await expect(page.getByText("自己的话", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "5 星", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("tab", { name: "项目答案" }).click();
  await expect(page.getByText("还没有项目答案。")).toBeVisible();
});

test("private tools fit phone and desktop", async ({ page }, info) => {
  test.setTimeout(180000);
  await login(page);
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    for (const theme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      for (const path of [
        "notebooks",
        "import",
        "practice",
        "models",
        "calendar",
      ]) {
        await page.goto("/workspace/" + path);
        await expect(page.locator("#workspace-main h1").first()).toBeVisible();
        await page.waitForFunction(() =>
          document
            .getAnimations()
            .every(
              (a) =>
                a.playState !== "running" ||
                a.effect?.getTiming().iterations === Infinity,
            ),
        );
        await page.screenshot({
          path: info.outputPath(path + "-" + width + "-" + theme + ".png"),
        });
        expect
          .soft(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            path + " " + width,
          )
          .toBeTruthy();
      }
    }
  }
});

test("practice recap groups real ratings and unanswered questions by category", async ({ page, browserName }, info) => {
  await page.setViewportSize(browserName === "webkit" ? { width: 390, height: 844 } : { width: 1440, height: 900 });
  if (browserName === "webkit") await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await login(page);
  const alpha = await (await mutate(page, "/categories", "POST", { name: unique("分类甲") })).json();
  const beta = await (await mutate(page, "/categories", "POST", { name: unique("分类乙") })).json();
  const a = await create(page, "question", { category_id: alpha.id });
  const b = await create(page, "question", { category_id: alpha.id });
  const c = await create(page, "question", { category_id: beta.id });
  const session = await (await mutate(page, "/practice", "POST", {
    question_ids: [a.id, b.id, c.id], clock: "up",
  })).json();
  await mutate(page, "/practice/" + session.id + "/answer", "POST", {
    content_id: a.id, answer: "需要复习", rating: 1, duration_seconds: 67,
  });
  await mutate(page, "/practice/" + session.id + "/answer", "POST", {
    content_id: b.id, answer: "已掌握", rating: 4, duration_seconds: 12,
  });
  await mutate(page, "/practice/" + session.id + "/answer", "POST", {
    content_id: c.id, answer: "未自评", duration_seconds: 5,
  });
  await mutate(page, "/practice/" + session.id, "PATCH", { status: "completed" });
  await page.goto("/workspace/practice?session=" + session.id);
  await expect(page.getByRole("heading", { name: "本轮练习复盘" })).toBeVisible();
  const groups = page.locator(".practice-category-summary section");
  await expect(groups).toHaveCount(2);
  await expect(groups.nth(0)).toHaveCSS("padding-top", "12px");
  await expect(groups.nth(0)).toContainText(alpha.name);
  await expect(groups.nth(0)).toContainText("2 题 · 已评价 2 · 需要再练 1 · 未评价 0 · 用时 1 分 19 秒");
  await expect(groups.nth(1)).toContainText(beta.name);
  await expect(groups.nth(1)).toContainText("1 题 · 已评价 0 · 需要再练 0 · 未评价 1 · 用时 0 分 5 秒");
  await expect(page.getByRole("link", { name: new RegExp(a.title) })).toBeVisible();
  await page.screenshot({ path: info.outputPath("practice-category-summary.png") });
  await page.reload();
  await expect(groups.nth(0)).toContainText("需要再练 1");
});

test("practice time checkpoints without saving a rating or changing another device's answer", async ({ page, browser, baseURL }) => {
  await login(page);
  const q = await create(page, "question");
  const session = await (await mutate(page, "/practice", "POST", {
    question_ids: [q.id], clock: "up",
  })).json();
  const other = await browser.newContext({ baseURL, storageState: await page.context().storageState() });
  try {
    const mobile = await other.newPage();
    await page.goto("/workspace/practice?session=" + session.id);
    await mobile.goto("/workspace/practice?session=" + session.id);
    await expect(page.locator(".cm-content").first()).toBeVisible();
    await expect(mobile.locator(".cm-content").first()).toBeVisible();
    await mobile.locator(".cm-content").first().fill("另一台设备的回答");
    await expect(mobile.getByText("已自动保存").first()).toBeVisible();
    await expect.poll(async () => {
      const data = await (await page.request.get("/api/practice/" + session.id)).json();
      return data.answers[0]?.duration_seconds || 0;
    }, { timeout: 18000 }).toBeGreaterThanOrEqual(9);
    const saved = await (await page.request.get("/api/practice/" + session.id)).json();
    expect(saved.answers[0].answer).toBe("另一台设备的回答");
    expect(saved.answers[0].rating).toBeNull();
    await page.reload();
    await expect(page.locator(".cm-content").first()).toContainText("另一台设备的回答");
    const later = await (await page.request.get("/api/practice/" + session.id)).json();
    expect(later.answers[0].duration_seconds).toBeGreaterThanOrEqual(9);
  } finally {
    await other.close();
  }
});

test("two devices resume the same practice and stale work cannot overwrite the answer", async ({
  page,
  browser,
  baseURL,
}) => {
  await login(page);
  const q = await create(page, "question");
  const s = await (
    await mutate(page, "/practice", "POST", {
      question_ids: [q.id],
      clock: "up",
    })
  ).json();
  const phone = await browser.newContext({
    baseURL,
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    storageState: await page.context().storageState(),
  });
  try {
    const other = await phone.newPage();
    await Promise.all(
      [page, other].map(async (p) => {
        await p.goto("/workspace/practice?session=" + s.id);
        await expect(p.locator(".cm-content").first()).toBeVisible();
      }),
    );
    await page.locator(".cm-content").first().fill("desktop answer");
    await expect(page.getByText(/已自动保存/).first()).toBeVisible();
    const conflict = other.waitForResponse(
      (r) => r.url().endsWith("/answer") && r.status() === 409,
    );
    await other.locator(".cm-content").first().fill("phone answer");
    await conflict;
    await expect(other.locator(".cm-content").first()).toContainText(
      "phone answer",
    );
    const saved = await (
      await page.request.get("/api/practice/" + s.id)
    ).json();
    expect(saved.answers[0].answer).toBe("desktop answer");
    expect(saved.answers[0].rating).toBeNull();
  } finally {
    await phone.close();
  }
});

test("existing question formatting is local, previewed and versioned", async ({
  page,
}, info) => {
  await login(page);
  const raw = "int* p = new int(10);\ndelete p;\ncout << *p;";
  const q = await create(page, "question", {
    body: raw,
    answer: "ReadonlyArray<T>",
  });
  await page.goto("/workspace/questions/" + q.id);
  await page.locator(".question-more > summary").click();
  await page.getByRole("button", { name: "整理排版" }).click();
  const dialog = page.getByRole("dialog", { name: "整理已有题目" });
  await expect(dialog).toContainText("仅依据现存正文");
  await expect(dialog.locator("code").first()).toContainText("cout");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.emulateMedia({
      colorScheme: width === 390 ? "dark" : "light",
      reducedMotion: "reduce",
    });
    const columns = dialog.locator(".format-columns > div");
    const left = await columns.first().boundingBox(),
      right = await columns.last().boundingBox();
    expect(
      left && right && (width > 700 ? right.x > left.x : right.y > left.y),
    ).toBeTruthy();
    await page.screenshot({
      path: info.outputPath("existing-" + width + ".png"),
    });
  }
  page.once("dialog", (d) => d.accept());
  await dialog.getByRole("button", { name: "采用排版并保存新版本" }).click();
  await expect(dialog).toBeHidden();
  const current = await (await page.request.get("/api/content/" + q.id)).json();
  expect(current.body).toContain("```cpp\n" + raw);
  expect(current.version).toBe(q.version + 1);
});
