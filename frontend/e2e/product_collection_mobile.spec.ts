import { test, expect } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { create, login, mutate } from "./helpers";
import { evidencePath } from "./evidence";

test("narrow collection rows expose status, permissions, date and all item actions", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await page.goto("/workspace/content/question");
  await expect(
    page.getByRole("heading", { name: "个人题库", exact: true }),
  ).toBeVisible();
  const rowTitle = "演示 · 在长标题下对照两份技术记录的原始来源";
  const note = await create(page, "note", { title: rowTitle });
  const dir = evidencePath("collection-check");
  if (process.env.MARGIN_COLLECTION_CAPTURE)
    mkdirSync(dir, { recursive: true });
  const capture = async (name: string) => {
    if (process.env.MARGIN_COLLECTION_CAPTURE)
      await page.screenshot({
        path: dir + "/" + name + ".png",
        animations: "disabled",
      });
  };
  for (const theme of ["light", "dark"] as const) {
    await page.evaluate((t) => localStorage.setItem("margin-theme", t), theme);
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.goto(
      "/workspace/content/note?q=" + encodeURIComponent(rowTitle),
    );
    const row = page
      .getByRole("row")
      .filter({ has: page.getByRole("button", { name: new RegExp(rowTitle) }) })
      .first();
    for (const name of ["收藏", "阅读内容", "编辑内容"])
      await expect(
        row.getByRole("button", { name, exact: true }),
      ).toBeInViewport();
    await expect(row.getByText("私有", { exact: true })).toBeInViewport();
    await expect(row.getByText("草稿", { exact: true })).toBeInViewport();
    expect(
      await page
        .locator(".data-table-wrap")
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true);
    await capture(theme + "-collection");
    await row.getByRole("button", { name: "阅读内容" }).click();
    await expect(page.getByRole("heading", { name: rowTitle })).toBeVisible();
    await page.goto(
      "/workspace/content/note?q=nonexistent-" + note.id + "-selection",
    );
    await page.getByRole("link", { name: "清除筛选" }).click();
    await expect(page).toHaveURL(/\/workspace\/content\/note$/);
    if (process.env.MARGIN_COLLECTION_CAPTURE) {
      for (const [list, action, url] of [
        ["favorites", "浏览题库", "/workspace/content/question"],
        ["wrong", "前往练习", "/workspace/practice"],
      ]) {
        await page.goto("/workspace/" + list);
        const link = page.getByRole("link", { name: action, exact: true });
        await expect(link).toBeVisible();
        await capture(theme + "-" + list);
        await link.click();
        await expect(page).toHaveURL(new RegExp(url + "$"));
      }
    }
  }
  await mutate(page, "/settings", "PATCH", { modules: { articles: true } });
  const blog = await create(page, "article", {
    title: "演示 · 图的阅读",
    body: "```mermaid\ngraph LR\nA[原文]-->B[校对]\nB-->C[题库]\n```",
    status: "published",
    visibility: "public",
  });
  await page.goto("/blog/" + blog.id);
  const diagram = page.locator(".mermaid-diagram");
  await expect(diagram.locator("svg")).toBeVisible();
  await expect
    .poll(() =>
      diagram
        .locator(".nodeLabel")
        .first()
        .evaluate((el) => el.getBoundingClientRect().height),
    )
    .toBeGreaterThan(10);
  const contrast = await diagram.evaluate((el) => {
    function luminance(color: string) {
      const rgb = color
        .match(/\d+/g)!
        .slice(0, 3)
        .map(Number)
        .map((n) => n / 255)
        .map((n) => (n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4));
      return rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722;
    }
    const line = el.querySelector(".flowchart-link")!;
    const tones = [
      luminance(getComputedStyle(el).backgroundColor),
      luminance(getComputedStyle(line).stroke),
    ].sort((a, b) => a - b);
    return (tones[1] + 0.05) / (tones[0] + 0.05);
  });
  expect(contrast).toBeGreaterThan(3);
  await capture("dark-mermaid");
  await mutate(page, "/settings", "PATCH", { modules: { projects: true } });
  const project = await create(page, "project", {
    title: "演示 · 自适应项目目录",
    body: "## 技术方案",
    status: "published",
    visibility: "public",
    extra: {
      summary: "用段落证据核对原始资料。",
      tech_stack: ["Python", "SQLite"],
    },
  });
  await page.setViewportSize({ width: 768, height: 1024 });
  for (const theme of ["light", "dark"] as const) {
    await page.evaluate((t) => localStorage.setItem("margin-theme", t), theme);
    await page.goto("/projects");
    const entry = page.locator(
      `.public-project-index a[href="/projects/${project.id}"], .public-project-index a[href^="/projects/${project.id}?"]`,
    );
    await expect(entry).toContainText("Python · SQLite");
    expect((await entry.boundingBox())!.width).toBeGreaterThan(600);
    await capture(theme + "-project-index");
    await entry.click();
    await expect(page).toHaveURL(new RegExp("/projects/" + project.id));
  }
});
