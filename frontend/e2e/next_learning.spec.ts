import { test, expect } from "@playwright/test";
import { login, create, mutate, unique } from "./helpers";
import { mkdir } from "node:fs/promises";
import path from "node:path";

test("retrying a lost rating response preserves the original intent", async ({
  page,
}) => {
  await login(page);
  const q = await create(page, "question", { title: unique("复习请求交付") });
  await page.goto("/workspace/reviews");
  await page.getByRole("tab", { name: "全部卡片" }).click();
  await page
    .locator(".review-row")
    .filter({ hasText: q.title })
    .getByRole("button", { name: "开始复习" })
    .click();
  await page.getByLabel("我的回答").fill("first recall");
  await page.getByRole("button", { name: "显示答案" }).click();
  const ids: string[] = [];
  await page.route("**/api/reviews/" + q.id, async (route) => {
    const payload = route.request().postDataJSON();
    ids.push(payload.request_id);
    if (ids.length === 1) {
      const result = await route.fetch();
      expect(result.ok()).toBeTruthy();
      await route.abort("failed");
    } else await route.continue();
  });
  const rate = page.getByRole("button", { name: /基本掌握.*更新下次复习时间/ });
  await rate.click();
  await expect(
    page.getByRole("status").filter({ hasText: "尚未确认" }),
  ).toBeVisible();
  await page.reload();
  await page.getByRole("tab", { name: "全部卡片" }).click();
  await page
    .locator(".review-row")
    .filter({ hasText: q.title })
    .getByRole("button", { name: "开始复习" })
    .click();
  await expect(page.getByLabel("我的回答")).toHaveValue("first recall");
  await expect(
    page.getByRole("status").filter({ hasText: "尚未确认" }),
  ).toBeVisible();
  await rate.click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(ids).toHaveLength(2);
  expect(ids[0]).toBe(ids[1]);
  const history = await (
    await page.request.get("/api/reviews/" + q.id + "/history")
  ).json();
  expect(history.items).toHaveLength(1);
});

for (const [width, theme] of [
  [1440, "light"],
  [390, "dark"],
] as const) {
  test(`reading anchors, metadata and keyboard overlays ${width} ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await login(page);
    const settings = await (await page.request.get("/api/settings")).json();
    await mutate(page, "/settings", "PATCH", {
      modules: { ...settings.modules, articles: true },
    });
    const a = await create(page, "article", {
      title: unique("阅读定位"),
      visibility: "public",
      status: "published",
      body: "## [Heading](https://example.com)\n\n```text\n# false\n```\n\n# Heading\n\nSetext\n-----\n\n合成文本。",
    });
    await page.goto("/blog/" + a.id + "#heading-2");
    await expect(page).toHaveTitle(new RegExp(a.title));
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute(
      "href",
      new RegExp("/blog/" + a.id + "$"),
    );
    const links = page.locator(".article-toc a");
    await expect(links).toHaveCount(3);
    expect(
      await links.evaluateAll((nodes) =>
        nodes.every((n) =>
          document.getElementById(
            decodeURIComponent((n as HTMLAnchorElement).hash.slice(1)),
          ),
        ),
      ),
    ).toBe(true);
    await mkdir(path.resolve("../tmp/learning-check/screens"), {
      recursive: true,
    });
    await page.screenshot({
      path: path.resolve(
        `../tmp/learning-check/screens/public-${width}-${theme}.png`,
      ),
    });
    if (width > 800) {
      await links.last().click();
      await expect(page).toHaveURL(/#setext$/);
    }
    await page.goto("/workspace/editor/" + a.id);
    if (width === 390) {
      const opener = page.getByRole("button", { name: "展开侧栏" });
      await opener.click();
      const drawer = page.getByRole("dialog", { name: "工作台导航" });
      await expect(drawer).toBeVisible();
      await page.keyboard.press("Shift+Tab");
      await expect
        .poll(() =>
          drawer.evaluate((node) => node.contains(document.activeElement)),
        )
        .toBe(true);
      await page.keyboard.press("Escape");
      await expect(opener).toBeFocused();
    }
    const fullscreen = page.getByRole("button", { name: "全屏编辑" }).first();
    await fullscreen.click();
    const dialog = page.locator("dialog:modal");
    await expect(dialog).toBeVisible();
    await expect
      .poll(() => dialog.evaluate((el) => el.contains(document.activeElement)))
      .toBe(true);
    await dialog.locator(".cm-content").first().press("End");
    await page.keyboard.type("abc");
    await expect(dialog.locator(".cm-content").first()).toContainText("abc");
    await page.screenshot({
      path: path.resolve(
        `../tmp/learning-check/screens/editor-${width}-${theme}.png`,
      ),
    });
    await page.keyboard.press("Escape");
    await expect(page.locator("dialog:modal")).toHaveCount(0);
    await expect(fullscreen).toBeFocused();
  });
}

test("system appearance, chart lifecycle, tab panels and calendar range", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await login(page);
  const item = await create(page, "note", {
    title: unique("系统主题"),
    body: "alpha",
  });
  await page.goto("/workspace/editor/" + item.id);
  await page.getByRole("button",{name:"Markdown 源码",exact:true}).click();
  const cm = page.locator(".cm-content").first();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await cm.focus();
  await cm.press("End");
  await page.keyboard.type("beta");
  const initialClass = await page
    .locator(".cm-editor")
    .first()
    .getAttribute("class");
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect
    .poll(() => page.locator(".cm-editor").first().getAttribute("class"))
    .not.toBe(initialClass);
  await expect(cm).toContainText("alphabeta");
  await expect(cm).toBeFocused();
  await cm.press(process.platform === "darwin" ? "Meta+z" : "Control+z");
  await expect(cm).toHaveText("alpha");
  await page.goto("/workspace/analytics");
  const chart = page.getByRole("img", { name: "每日学习分钟趋势" });
  await expect(chart).toBeVisible();
  const canvas = chart.locator("canvas").first();
  const token = await canvas.evaluate((el) => {
    el.dataset.testInstance = "existing";
    return el.dataset.testInstance;
  });
  const week = page.getByRole("tab", { name: "按周汇总" });
  await week.click();
  await expect(week).toHaveAttribute("tabindex", "0");
  await expect(page.getByRole("tab", { name: "按日观察" })).toHaveAttribute(
    "tabindex",
    "-1",
  );
  const panel = page.locator(
    "[id='" + (await week.getAttribute("aria-controls")) + "']",
  );
  await expect(panel).toHaveAttribute("role", "tabpanel");
  await expect(panel).toHaveAttribute(
    "aria-labelledby",
    (await week.getAttribute("id")) || "",
  );
  await expect(canvas).toHaveAttribute("data-test-instance", token);
  const dates = page.waitForRequest(
    (r) =>
      r.url().includes("/api/analytics/study-days?") && r.method() === "GET",
  );
  await page.goto("/workspace/calendar");
  const req = new URL((await dates).url());
  const start = req.searchParams.get("start")!;
  const end = req.searchParams.get("end")!;
  expect((Date.parse(end) - Date.parse(start)) / 86400000).toBe(41);
  await expect(page.locator(".calendar-day")).toHaveCount(42);
});

test("a long draft previews the final edit after typing settles", async ({
  page,
}) => {
  await login(page);
  const body = "脚注中的细节值得记录。\n\n".repeat(4000);
  const q = await create(page, "note", { title: unique("长篇时序"), body });
  await page.goto("/workspace/editor/" + q.id);
  const cm = page.locator(".cm-content").first();
  await cm.focus();
  await cm.press("Control+Home");
  await page.keyboard.type("xyz");
  await expect(page.locator(".editor-preview .prose").first()).toContainText(
    "xyz",
  );
});

test("an algorithm card reveals its recorded solutions", async ({ page }) => {
  await login(page);
  const a = await create(page, "algorithm", {
    title: unique("算法复习"),
    extra: { solutions: [{ title: "两端扫描", approach: "按需收缩区间" }] },
  });
  await page.goto("/workspace/reviews");
  await page.getByRole("tab", { name: "全部卡片" }).click();
  await page
    .locator(".review-row")
    .filter({ hasText: a.title })
    .getByRole("button", { name: "开始复习" })
    .click();
  await page.getByRole("button", { name: "显示答案" }).click();
  await expect(
    page.getByRole("dialog").getByText("按需收缩区间"),
  ).toBeVisible();
});
