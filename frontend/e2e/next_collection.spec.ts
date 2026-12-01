import { test, expect, type Page } from "@playwright/test";
import { writeFile } from "node:fs/promises";
import { csrf, login, mutate, unique } from "./helpers";

async function searchFor(page: Page, title: string) {
  await page.getByRole("button", { name: "全局搜索", exact: true }).click();
  await page.getByRole("combobox", { name: "全局搜索" }).fill(title);
  await page.getByRole("option", { name: new RegExp(title) }).click();
}

test("search opens the exact category, tag and task even after reload", async ({
  page,
}) => {
  await login(page);
  const name = unique("定位");
  const parent = await (
    await mutate(page, "/categories", "POST", { name })
  ).json();
  const category = await (
    await mutate(page, "/categories", "POST", {
      name: name + "子类",
      parent_id: parent.id,
    })
  ).json();
  const tag = await (
    await mutate(page, "/tags", "POST", { name: name + "标签" })
  ).json();
  const task = await (
    await mutate(page, "/tasks", "POST", { title: name + "任务" })
  ).json();
  await page.goto("/workspace/categories");
  await page
    .locator(".taxonomy-row")
    .filter({ hasText: name })
    .first()
    .getByRole("button", { name: "收起分类" })
    .click();
  await page.getByLabel("搜索分类或标签").fill("隐藏当前分类");
  for (const [path, record] of [
    ["categories", category],
    ["tags", tag],
  ] as const) {
    await searchFor(page, record.name);
    await expect(page).toHaveURL(
      new RegExp("/workspace/" + path + "\\?selected=" + record.id + "$"),
    );
    const row = page
      .locator('[aria-current="true"]')
      .filter({ hasText: record.name });
    await expect(row).toBeVisible();
    await expect(row).toBeFocused();
    await page.reload();
    await expect(row).toBeFocused();
  }
  await searchFor(page, task.title);
  await expect(page).toHaveURL(
    new RegExp("/workspace/tasks\\?task=" + task.id + "$"),
  );
  await expect(
    page.getByRole("dialog", { name: "编辑学习任务" }).getByLabel("任务标题"),
  ).toHaveValue(task.title);
  await page.reload();
  await expect(page.getByLabel("任务标题")).toHaveValue(task.title);
  await page.getByRole("dialog").getByRole("button", { name: "取消" }).click();
  await expect(page).toHaveURL(/\/workspace\/tasks$/);
  const taskRequests: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "GET") taskRequests.push(new URL(r.url()).pathname);
  });
  await page.getByRole("button", { name: "完成任务 " + task.title }).click();
  await expect(page.getByLabel("任务状态 " + task.title)).toHaveValue("done");
  expect(taskRequests).toContain("/api/tasks");
  expect(taskRequests).not.toContain("/api/settings");
  await page.goto("/workspace/tasks?task=99999999");
  await page.getByRole("button", { name: "返回任务列表" }).click();
  await expect(page).toHaveURL(/\/workspace\/tasks$/);
  await page.goto("/workspace/tags?selected=99999999");
  await expect(page.getByText("此项已不存在。")).toBeVisible();
  await page.getByRole("button", { name: "返回全部" }).click();
  await expect(page).toHaveURL(/\/workspace\/tags$/);
});

test("filtered page and reading position return from an editor; favorite refresh stays scoped", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1360, height: 660 });
  await login(page);
  const term = "Collection" + Date.now();
  const headers = { "X-CSRF-Token": await csrf(page) };
  for (let i = 1; i <= 60; i++) {
    const result = await page.request.post("/api/content", {
      headers,
      data: { kind: "note", title: term + "-" + String(i).padStart(2, "0") },
    });
    expect(result.status()).toBe(201);
  }
  await page.goto("/workspace/content/note");
  const pageTwoSearchTerms: (string | null)[] = [];
  page.on("request", (request) => {
    const { pathname, searchParams } = new URL(request.url());
    if (pathname === "/api/content" && searchParams.get("page") === "2")
      pageTwoSearchTerms.push(searchParams.get("q"));
  });
  await page.getByLabel("搜索内容").fill(term);
  await page.getByLabel("发布状态筛选").selectOption("draft");
  await page.getByLabel("排序方式").selectOption("title");
  const filteredPage = page.waitForResponse((response) => {
    const { pathname, searchParams } = new URL(response.url());
    return (
      pathname === "/api/content" &&
      searchParams.get("q") === term &&
      searchParams.get("page") === "2" &&
      searchParams.get("status") === "draft" &&
      searchParams.get("sort") === "title"
    );
  });
  await page.getByRole("button", { name: "下一页" }).click();
  const response = await filteredPage;
  expect(response.ok()).toBe(true);
  const result = await response.json();
  const titles = Array.from({ length: 30 }, (_, i) => term + "-" + (i + 31));
  expect(result.total).toBe(60);
  expect(result.items.map((entry: { title: string }) => entry.title)).toEqual(
    titles,
  );
  await expect(
    page.locator(".data-table tbody .content-title-cell strong"),
  ).toHaveText(titles);
  expect(new Set(pageTwoSearchTerms)).toEqual(new Set([term]));
  const lastRow = page.getByRole("row").filter({ hasText: term + "-60" });
  await expect(lastRow).toBeVisible();
  const listUrl = page.url();
  expect(new URL(listUrl).searchParams.get("page")).toBe("2");
  type Position = { scrollY: number; rowTop: number; height: number };
  const positions: { how: string; before: Position; after: Position }[] = [];
  for (const how of ["back-link", "history"] as const) {
    await lastRow.evaluate(
      (row, block) => row.scrollIntoView({ block, behavior: "instant" }),
      how === "back-link" ? "center" : "end",
    );
    // The browser can still scroll the button during click actionability checks.
    // Capture the reading position in the actual click, before React opens the editor.
    const leaving = await lastRow.evaluateHandle((row) => ({
      position: new Promise<Position>((resolve) =>
        row.addEventListener(
          "click",
          () =>
            resolve({
              scrollY: window.scrollY,
              rowTop: row.getBoundingClientRect().top,
              height: document.documentElement.scrollHeight,
            }),
          { capture: true, once: true },
        ),
      ),
    }));
    await lastRow.getByRole("button", { name: /技术笔记/ }).click();
    const before = await leaving.evaluate((capture) => capture.position);
    await leaving.dispose();
    expect(before.scrollY).toBeGreaterThan(300);
    await expect(page.getByLabel("标题", { exact: true })).toHaveValue(
      term + "-60",
    );
    if (how === "back-link") await page.locator(".back-link").click();
    else await page.goBack();
    await expect(page).toHaveURL(listUrl);
    await expect(page.getByLabel("排序方式")).toHaveValue("title");
    await expect(page.getByText("第 2 页", { exact: true })).toBeVisible();
    await expect(lastRow).toBeInViewport();
    await expect
      .poll(async () =>
        Math.abs((await page.evaluate(() => window.scrollY)) - before.scrollY),
      )
      .toBeLessThan(40);
    await expect
      .poll(async () =>
        Math.abs((await lastRow.boundingBox())!.y - before.rowTop),
      )
      .toBeLessThan(8);
    positions.push({
      how,
      before,
      after: await lastRow.evaluate((row) => ({
        scrollY: window.scrollY,
        rowTop: row.getBoundingClientRect().top,
        height: document.documentElement.scrollHeight,
      })),
    });
  }
  const positionFile = info.outputPath("collection-positions.json");
  await writeFile(positionFile, JSON.stringify(positions, null, 2));
  await info.attach("collection-positions", {
    path: positionFile,
    contentType: "application/json",
  });
  const paths: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "GET") paths.push(new URL(req.url()).pathname);
  });
  const acknowledged = page.waitForResponse(
    (r) => r.request().method() === "PATCH" && r.url().endsWith("/personal"),
  );
  await lastRow.getByRole("button", { name: "收藏", exact: true }).click();
  expect((await acknowledged).ok()).toBe(true);
  await expect(lastRow.getByRole("button", { name: "取消收藏" })).toBeVisible();
  expect(paths).toContain("/api/content");
  expect(paths).not.toContain("/api/settings");
  expect(paths).not.toContain("/api/auth/me");
  await page.reload();
  await expect(lastRow.getByRole("button", { name: "取消收藏" })).toBeVisible();
  await expect(page.getByLabel("搜索内容")).toHaveValue(term);
});
