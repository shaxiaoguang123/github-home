import { test, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { login, csrf, mutate, unique } from "./helpers";

for (const [width, height, theme] of [
  [1440, 900, "light"],
  [390, 844, "dark"],
] as const) {
  test(`file retention and publication intentions at ${width} ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height });
    await page.addInitScript(
      (t) => localStorage.setItem("margin-theme", t),
      theme,
    );
    await login(page);
    const name = unique("资产") + ".txt";
    const file = await page.request.post("/api/files", {
      multipart: {
        file: { name, mimeType: "text/plain", buffer: Buffer.from(name) },
      },
      headers: { "X-CSRF-Token": await csrf(page) },
    });
    expect(file.ok()).toBeTruthy();
    const asset = await file.json();
    await mutate(page, "/settings", "PATCH", { logo: asset.url });
    await page.goto("/workspace/files");
    const row = page.getByRole("row").filter({ hasText: name });
    const search = page.getByRole("textbox", { name: "搜索文件" });
    const orphaned = page.getByRole("checkbox", { name: "仅显示未引用文件" });
    await orphaned.check();
    await search.fill(name + ".missing");
    await expect(page.getByRole("heading", { name: "没有匹配的文件" })).toBeVisible();
    await page.getByRole("button", { name: "清除筛选" }).click();
    await expect(search).toHaveValue("");
    await expect(search).toBeFocused();
    await expect(orphaned).not.toBeChecked();
    await expect(row).toBeVisible();
    await row
      .getByRole("button", { name: name + " text/plain", exact: true })
      .click();
    const preview = page.getByRole("dialog");
    await expect(preview.getByText("站点设置 · 标志")).toBeVisible();
    await page.keyboard.press("Escape");
    await row.getByRole("button", { name: "删除附件" + name }).click();
    const dialog = page.getByRole("dialog");
    await expect(
      dialog.getByRole("button", { name: "确认删除附件" }),
    ).toBeDisabled();
    await mkdir("../tmp/integrity-evidence/screens", { recursive: true });
    await dialog.screenshot({
      path: `../tmp/integrity-evidence/screens/${width}-${theme}.png`,
    });
    await page.keyboard.press("Escape");
    await orphaned.check();
    await expect(row).toHaveCount(0);
    await mutate(page, "/settings", "PATCH", { logo: "" });
  });
}
