import { test, expect } from "@playwright/test";
import { create, login } from "./helpers";
import path from "node:path";

test("document outline, image order, caption and source survive a real save", async ({
  page,
}, info) => {
  await login(page);
  const note = await create(page, "note", {
    body: "## 第一节\n\n第一段\n\n## 第二节\n\n第二段",
  });
  await page.goto("/workspace/editor/" + note.id);
  const editor = page.locator(".v3-document");
  await expect(editor).toContainText("第二段");
  const collapse = page.getByRole("button", { name: "折叠第一节" });
  await collapse.click();
  await expect(editor.getByText("第一段")).toBeHidden();
  await page.getByRole("button", { name: "展开第一节" }).click();
  await editor.getByText("第二段").click();
  await page.keyboard.press("End");
  await page
    .locator('.v3-toolbar input[type="file"]')
    .setInputFiles(path.resolve("../tests/fixtures/generated/chinese.png"));
  const image = editor.locator("img");
  await image.click();
  await page.getByLabel("图注", { exact: true }).fill("原始图片");
  await page.getByLabel("图片对齐").selectOption("left");
  await image.click();
  await page.getByLabel("移动当前块到").selectOption("0");
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
  await expect
    .poll(async () => {
      const n = await (
        await page.request.get("/api/content/" + note.id)
      ).json();
      return (
        n.body.startsWith("![") &&
        Object.values(n.extra.image_layout || {}).some(
          (x: any) => x.caption === "原始图片",
        )
      );
    })
    .toBeTruthy();
  await page.reload();
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
  await page.screenshot({ path: info.outputPath("document.png") });
  await page.getByRole("button", { name: "预览内容" }).click();
  await expect(page.getByText("原始图片", { exact: true })).toBeVisible();
});
test("source fallback preserves unsupported syntax and never contacts external image hosts", async ({
  page,
}) => {
  await login(page);
  const body =
    "$$x^2$$\n\n![external](https://tracking.invalid/p.png)\n\n<!-- keep -->";
  const note = await create(page, "note", { body });
  const requests: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("tracking.invalid")) requests.push(r.url());
  });
  await page.goto("/workspace/editor/" + note.id);
  await expect(page.locator(".cm-content").first()).toContainText("keep");
  await expect(page.getByText(/外部图片未自动加载/)).toBeVisible();
  expect(requests).toEqual([]);
  expect(
    (await (await page.request.get("/api/content/" + note.id)).json()).body,
  ).toBe(body);
});

test("a non-round-tripping Markdown suffix stays in source mode", async ({
  page,
}) => {
  await login(page);
  const body = "保留末尾空格  \n\n";
  const note = await create(page, "note", { body });
  await page.goto("/workspace/editor/" + note.id);
  await expect(page.locator(".cm-content").first()).toContainText(
    "保留末尾空格",
  );
  await expect(page.getByText(/为保留原始语法/)).toBeVisible();
  expect(
    (await (await page.request.get("/api/content/" + note.id)).json()).body,
  ).toBe(body);
});
