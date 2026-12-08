import { test, expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { evidencePath } from "./evidence";
import { login, mutate, create, unique } from "./helpers";

const evidence = evidencePath("screenshots");
const sizes = [
  { width: 360, height: 800 },
  { width: 375, height: 667 },
  { width: 390, height: 844 },
  { width: 393, height: 852 },
  { width: 430, height: 932 },
  { width: 768, height: 1024 },
  { width: 1024, height: 768 },
  { width: 1366, height: 768 },
  { width: 1440, height: 900 },
  { width: 1536, height: 864 },
  { width: 1920, height: 1080 },
  { width: 2560, height: 1440 },
  { width: 3440, height: 1440 },
];

async function settled(page: Page) {
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(650);
}

test("responsive categories · reachable hierarchy, real filtering and pagination reset", async ({
  page,
}) => {
  test.setTimeout(300000);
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
      for (const theme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: theme });
        await page.evaluate(
          (value) => localStorage.setItem("margin-theme", value),
          theme,
        );
        await page.goto("/workspace/content/question");
        const compact = size.width <= 1000;
        const selector = page.getByRole("combobox", {
          name: "分类筛选",
          exact: true,
        });
        if (compact) {
          await expect(selector).toBeVisible();
          await expect(
            selector.locator(`option[value="${child.id}"]`),
          ).toHaveText(`— ${childName}`);
        } else {
          await expect(page.getByText("知识分类", { exact: true })).toBeVisible();
          await expect(selector).toBeHidden();
        }
        await expect(page.locator(".filter-total")).toHaveText(`${all.total} 条`);
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
        ).toBeLessThanOrEqual(2);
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
          if (compact) {
            await selector.selectOption(String(categoryId));
          } else {
            await page
              .getByRole("button", {
                name: categoryId === parent.id ? parentName : childName,
                exact: true,
              })
              .click();
          }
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
        if (compact) {
          await selector.selectOption("");
        } else {
          await page.getByRole("button", { name: "全部内容", exact: true }).click();
        }
        await expect(page.locator(".filter-total")).toHaveText(`${all.total} 条`);
        await expect(page.getByText("第 1 页", { exact: true })).toBeVisible();
        for (const kind of ["algorithm", "interview"]) {
          await page.goto(`/workspace/content/${kind}`);
          const filter = page.getByRole("combobox", {
            name: "分类筛选",
            exact: true,
          });
          if (compact) {
            await expect(filter).toBeVisible();
            await expect(filter).toBeInViewport({ ratio: 1 });
          } else {
            await expect(page.getByText("知识分类", { exact: true })).toBeVisible();
            await expect(filter).toBeHidden();
          }
        }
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
