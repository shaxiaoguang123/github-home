import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { csrf, login } from "./helpers";
import { evidencePath } from "./evidence";

for (const width of [390, 1440]) {
  for (const theme of ["light", "dark"] as const) {
    test(`review, trace and confirm document blocks at ${width} in ${theme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.addInitScript(
        (t) => localStorage.setItem("margin-theme", t),
        theme,
      );
      await login(page);
      const title = `Explain a unique invariant ${Date.now()}`;
      const second = "Why check the condition twice? " + Date.now();
      const up = await page.request.post("/api/import", {
        headers: { "X-CSRF-Token": await csrf(page) },
        multipart: {
          file: {
            name: "workbench.txt",
            mimeType: "text/plain",
            buffer: Buffer.from(
              title + "\nThe operation preserves the count.\n" + second,
            ),
          },
        },
      });
      expect(up.ok()).toBeTruthy();
      const { id } = await up.json();
      await expect
        .poll(
          async () =>
            (await (await page.request.get(`/api/import/${id}`)).json()).status,
        )
        .toBe("ready");
      await page.goto(`/workspace/import/${id}`);
      await page.getByRole("button", { name: "智能拆题与复核" }).click();
      await page.getByRole("button", { name: "手动分配原文" }).click();
      const unknown = page.getByRole("combobox", { name: /未归属原文/ });
      await unknown.selectOption({ index: 1 });
      await page.getByRole("button", { name: "以此块拆出新题" }).click();
      await unknown.selectOption({ index: 1 });
      await page.getByText("调整原文归属", { exact: true }).click();
      await page
        .getByLabel("目标草稿", { exact: true })
        .selectOption({ index: 1 });
      await page.getByRole("button", { name: "将选中块移为目标答案" }).click();
      await unknown.selectOption({ index: 1 });
      await page.getByRole("button", { name: "以此块拆出新题" }).click();
      await page.getByRole("button", { name: "保存复核修改" }).click();
      const first = page.getByRole("checkbox", { name: `选择草稿 ${title}` });
      await first.check();
      await page
        .locator(".sr-item")
        .getByRole("button", { name: title, exact: true })
        .click();
      await page.getByRole("button", { name: "定位答案", exact: true }).click();
      await expect(page.locator(".document-selection")).toContainText(
        "preserves the count",
      );
      await mkdir(evidencePath("screenshots", "v2-ingestion"), {
        recursive: true,
      });
      await page.locator(".smart-review").screenshot({
        path: evidencePath("screenshots", "v2-ingestion", `${width}-${theme}.png`),
      });
      await page.getByRole("button", { name: "确认入库（1）" }).click();
      await page.getByRole("button", { name: "确认处理所选草稿" }).click();
      await expect(first).toHaveCount(0);
      await page.reload();
      await page.getByRole("button", { name: "智能拆题与复核" }).click();
      await page.getByLabel("选择草稿 " + second).check();
      await page.getByRole("button", { name: "确认入库（1）" }).click();
      await page.getByRole("button", { name: "确认处理所选草稿" }).click();
      await expect(
        page.getByText("这份资料已经整理入库", { exact: true }),
      ).toBeVisible();
      const record = await (await page.request.get(`/api/import/${id}`)).json();
      expect(record.result_ids).toHaveLength(2);
      const library = await (
        await page.request.get(`/api/answers/${record.result_ids[0]}`)
      ).json();
      expect(JSON.stringify(library)).toContain(
        "The operation preserves the count.",
      );
      expect(JSON.stringify(library)).toContain("p001-b002");
    });
  }
}
