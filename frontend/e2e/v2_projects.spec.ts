import { test, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { create, login } from "./helpers";

for (const [width, theme] of [
  [1440, "light"],
  [390, "dark"],
] as const) {
  test(`private project dossier and practice at ${width} ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.addInitScript(
      (t) => localStorage.setItem("margin-theme", t),
      theme,
    );
    await login(page);
    const project = await create(page, "project"),
      q = await create(page, "question");
    await page.goto("/workspace/settings");
    await page.getByRole("tab", { name: "项目档案" }).click();
    await page
      .getByLabel("选择项目", { exact: true })
      .selectOption(String(project.id));
    await page.getByLabel("我确认的个人贡献").fill("实现资源回收测试");
    await page.getByRole("button", { name: "保存档案" }).click();
    await page
      .getByLabel("文本或源码 ZIP")
      .setInputFiles({
        name: "pool.py",
        mimeType: "text/plain",
        buffer: Buffer.from("def close_pool():\n    return True\n"),
      });
    await page.getByRole("button", { name: "建立资料快照" }).click();
    await page.getByText("pool.py · 行 1–2").click();
    await page.getByLabel("选择知识点").selectOption(String(q.id));
    await page.getByLabel(/引用证据 #/).check();
    await page.getByLabel("计入覆盖目标").check();
    await page.getByRole("button", { name: "保存题目关联" }).click();
    await expect(page.getByText(/目标覆盖率 100%/)).toBeVisible();
    await mkdir("../tmp/v2-evidence/project-screens", { recursive: true });
    await page.screenshot({
      path: `../tmp/v2-evidence/project-screens/${width}-${theme}.png`,
      fullPage: true,
    });
    await page.getByRole("link", { name: "开始项目专项练习" }).click();
    await expect(page.getByLabel("专项项目")).toHaveValue(String(project.id));
    await page.getByRole("button", { name: "创建练习", exact: true }).click();
    await expect(page).toHaveURL(/session=/);
    await expect(
      page.getByText(q.title, { exact: true }).first(),
    ).toBeVisible();
  });
}
