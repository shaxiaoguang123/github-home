import { expect, test } from "@playwright/test";
import { create, login, mutate, unique } from "./helpers";

for (const [width, theme] of [
  [1440, "light"],
  [1440, "dark"],
  [390, "light"],
  [390, "dark"],
] as const) {
  test(`knowledge references retain identity through rename, trash and restore ${width} ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ colorScheme: theme });
    await page.addInitScript(
      (mode) => localStorage.setItem("margin-theme", mode),
      theme,
    );
    await login(page);
    const source = await create(page, "note", { title: unique("控温箱记录") });
    const target = await create(page, "note", { title: unique("标定样本") });
    const open = async (id: number) => {
      await page.goto("/workspace/editor/" + id);
      await page.locator("summary", { hasText: "知识引用与反向引用" }).click();
    };
    await open(source.id);
    const links = page.locator(".knowledge-links");
    await links.getByRole("searchbox").fill(target.title);
    await links
      .getByRole("button", { name: "引用 " + target.title, exact: true })
      .click();
    await expect(links.getByRole("link", { name: target.title })).toBeVisible();
    await expect(
      links.getByText(`引用时 v${target.version}`, { exact: true }),
    ).toBeVisible();
    await links.getByRole("link", { name: target.title }).click();
    await page.locator("summary", { hasText: "知识引用与反向引用" }).click();
    await expect(links.getByRole("link", { name: source.title })).toBeVisible();
    await expect(links.getByRole("button", { name: /移除引用/ })).toHaveCount(
      0,
    );
    const renamed = unique("新版标定样本");
    await mutate(page, "/content/" + target.id, "PATCH", {
      title: renamed,
      version: target.version,
    });
    await open(source.id);
    await expect(links.getByRole("link", { name: renamed })).toBeVisible();
    await expect(links.getByText(/资料已更新/)).toBeVisible();
    await mutate(page, "/content/" + target.id, "DELETE");
    await open(source.id);
    await expect(links.getByText(renamed + " · 已在回收站")).toBeVisible();
    await expect(links.getByRole("link", { name: renamed })).toHaveCount(0);
    await mutate(page, "/content/" + target.id + "/restore-trash", "POST");
    await open(source.id);
    await expect(links.getByRole("link", { name: renamed })).toBeVisible();
    await links.scrollIntoViewIfNeeded();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBeTruthy();
    const capture = test.info().outputPath("knowledge-links.png");
    await links.screenshot({ path: capture });
    await test
      .info()
      .attach("knowledge-links", { path: capture, contentType: "image/png" });
    await links.getByRole("button", { name: "移除引用 " + renamed }).click();
    await expect(links.getByText("尚未引用其他资料。")).toBeVisible();
    await open(target.id);
    await expect(links.getByText("尚无反向引用。")).toBeVisible();
  });
}
