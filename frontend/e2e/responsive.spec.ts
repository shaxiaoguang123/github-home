import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { evidencePath } from "./evidence";
import { login, mutate, create, unique } from "./helpers";

const evidence = evidencePath("screenshots");
const sizes = [
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
];

async function settled(page: Page) {
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(650);
}

test("responsive categories · reachable hierarchy, real filtering and pagination reset", async ({
  page,
}) => {
  test.setTimeout(180000);
  await login(page);
  // Baseline screenshots use existing data before the isolated filter fixtures.
  if (process.env.E2E_REFRESH_VISUAL === "1") {
    fs.mkdirSync(evidence, { recursive: true });
    for (const size of sizes) {
      await page.setViewportSize(size);
      for (const theme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: theme });
        await page.evaluate(
          (value) => localStorage.setItem("margin-theme", value),
          theme,
        );
        for (const [kind, key] of [
          ["question", "knowledge"],
          ["algorithm", "algorithms"],
          ["interview", "interviews"],
        ] as const) {
          await page.goto(`/workspace/content/${kind}`);
          await settled(page);
          await expect(
            page.getByRole("combobox", { name: "分类筛选", exact: true }),
          ).toBeVisible();
          await expect(
            page.getByRole("combobox", { name: "分类筛选", exact: true }),
          ).toBeInViewport({ ratio: 1 });
          const overflow = await page.evaluate(
            () => document.documentElement.scrollWidth - innerWidth,
          );
          expect(overflow).toBeLessThanOrEqual(2);
          await page.screenshot({
            path: path.join(
              evidence,
              `${key}-${size.width}x${size.height}-${theme}.png`,
            ),
          });
        }
      }
    }
  }

  const parentName = unique("响应式父分类");
  const childName = unique("响应式子分类");
  const parent = await (
    await mutate(page, "/categories", "POST", { name: parentName })
  ).json();
  const child = await (
    await mutate(page, "/categories", "POST", {
      name: childName,
      parent_id: parent.id,
    })
  ).json();
  const createdIds: number[] = [];
  try {
    for (let index = 0; index < 31; index++) {
      const item = await create(page, "question", {
        title: `${childName} · 题目 ${index + 1}`,
        category_id: child.id,
      });
      createdIds.push(item.id);
    }
    for (const categoryId of [parent.id, null]) {
      const item = await create(page, "question", { category_id: categoryId });
      createdIds.push(item.id);
    }
    const all = await (
      await page.request.get("/api/content?kind=question&page_size=1")
    ).json();
    for (const size of sizes) {
      await page.setViewportSize(size);
      await page.goto("/workspace/content/question");
      const selector = page.getByRole("combobox", {
        name: "分类筛选",
        exact: true,
      });
      await expect(selector).toBeVisible();
      await expect(selector.locator(`option[value="${child.id}"]`)).toHaveText(
        `— ${childName}`,
      );
      await expect(page.locator(".filter-total")).toHaveText(`${all.total} 条`);
      await page.getByRole("button", { name: "下一页", exact: true }).click();
      await expect(page.getByText("第 2 页", { exact: true })).toBeVisible();

      for (const [categoryId, count] of [
        [parent.id, 32],
        [child.id, 31],
      ]) {
        const response = page.waitForResponse((reply) => {
          const url = new URL(reply.url());
          return (
            url.pathname === "/api/content" &&
            url.searchParams.get("category_id") === String(categoryId) &&
            url.searchParams.get("page") === "1"
          );
        });
        await selector.selectOption(String(categoryId));
        const filtered = await response;
        expect(filtered.ok()).toBeTruthy();
        expect((await filtered.json()).total).toBe(count);
        await expect(page.getByText("第 1 页", { exact: true })).toBeVisible();
        await expect(page.locator(".filter-total")).toHaveText(`${count} 条`);
        if (categoryId === child.id) {
          await expect(page.locator(".question-row")).toHaveCount(30);
          for (const title of await page
            .locator(".question-title")
            .allTextContents())
            expect(title).toContain(childName);
        }
      }
      await selector.selectOption("");
      await expect(page.locator(".filter-total")).toHaveText(`${all.total} 条`);
      await expect(page.getByText("第 1 页", { exact: true })).toBeVisible();
      for (const kind of ["algorithm", "interview"]) {
        await page.goto(`/workspace/content/${kind}`);
        const filter = page.getByRole("combobox", {
          name: "分类筛选",
          exact: true,
        });
        await expect(filter).toBeVisible();
        await expect(filter).toBeInViewport({ ratio: 1 });
      }
    }
  } finally {
    // Remove only this test's synthetic records; preserve every preexisting trash entry.
    for (const id of createdIds) {
      await mutate(page, `/content/${id}`, "DELETE");
      await mutate(page, `/content/${id}/purge?confirm=true`, "DELETE");
    }
    await mutate(page, `/categories/${child.id}`, "DELETE");
    await mutate(page, `/categories/${parent.id}`, "DELETE");
  }
});
