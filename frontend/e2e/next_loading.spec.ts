import { test, expect, type Page } from "@playwright/test";
import { writeFile } from "node:fs/promises";
import { create, login, unique } from "./helpers";

async function loadedFeatures(page: Page) {
  await page.waitForLoadState("networkidle");
  return page.evaluate(() =>
    performance
      .getEntriesByType("resource")
      .map((entry) => new URL(entry.name).pathname)
      .filter((path) =>
        /\/(?:documenteditor|editor|renderer|markdown|chart)-[^/]+\.js$|\/markdown\/(?:Renderer|Editor)\.tsx$|\/(?:react-markdown|echarts|@uiw_react-codemirror)\.js$/i.test(
          path,
        ),
      )
      .map((path) => path.split("/").at(-1)!),
  );
}

test("public home and collection defer feature bundles until reading or editing", async ({
  page,
}, info) => {
  await page.goto("/");
  await expect(
    page.locator(".home, .public-container .empty-state").first(),
  ).toBeVisible();
  const home = await loadedFeatures(page);
  await login(page);
  const title = unique("分包");
  const note = await create(page, "note", { title });
  await page.goto("/workspace/content/note");
  await page.getByLabel("搜索内容").fill(title);
  const row = page.getByRole("row").filter({ hasText: title });
  await expect(row).toBeVisible();
  const collection = await loadedFeatures(page);
  const favoriteGets: string[] = [];
  page.on("request", (req) => {
    const path = new URL(req.url()).pathname;
    if (req.method() === "GET" && path.startsWith("/api/"))
      favoriteGets.push(path);
  });
  await row.getByRole("button", { name: "收藏", exact: true }).click();
  await expect(row.getByRole("button", { name: "取消收藏" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  const gets = [...favoriteGets];
  await row.getByRole("button", { name: "编辑内容" }).click();
  await expect(page).toHaveURL(
    (url) => url.pathname === "/workspace/editor/" + note.id,
  );
  await expect(page.locator(".v3-document, .cm-content").first()).toBeVisible();
  const editor = await loadedFeatures(page);
  const output = info.outputPath("feature-requests.json");
  await writeFile(
    output,
    JSON.stringify({ home, collection, editor, favoriteGets: gets }, null, 2),
  );
  await info.attach("feature-requests", {
    path: output,
    contentType: "application/json",
  });
  expect(home).toEqual([]);
  expect(collection).toEqual([]);
  expect(editor.some((p) => /editor|codemirror/i.test(p))).toBe(true);
  expect(gets).toContain("/api/content");
  expect(gets).not.toContain("/api/settings");
  expect(gets).not.toContain("/api/auth/me");
});
