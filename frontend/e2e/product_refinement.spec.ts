import { expect, test, type Page } from "@playwright/test";
import { login, fillEditor, mutate, unique } from "./helpers";

async function saveNew(page: Page) {
  const response = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === "/api/content" &&
      r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const saved = await response;
  expect(saved.ok(), await saved.text()).toBeTruthy();
  const item = await saved.json();
  await expect(page).toHaveURL(
    (url) => url.pathname === `/workspace/editor/${item.id}`,
  );
  return item;
}

test("refinement A · UI trash search and restore retain question fields and collection context", async ({
  page,
}) => {
  await login(page);
  const title = unique("线程池 thread RAII 回收检索");
  await page.goto("/workspace/new/question");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await fillEditor(page, "说明线程池怎样在取消后释放资源。");
  await page.getByRole("tab", { name: "学习笔记", exact: true }).click();
  await fillEditor(page, "PRIVATE_REFINEMENT_NOTE");
  const item = await saveNew(page);
  await page.getByRole("button", { name: "移至回收站", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "确认移至回收站" })
    .click();
  await page.goto(
    "/workspace/content/question?deleted=true&q=" +
      encodeURIComponent(title) +
      "&sort=title",
  );
  const selected = page.getByLabel(`选择 ${title}`, { exact: true });
  await expect(selected).toBeVisible();
  await selected.check();
  await page.getByRole("button", { name: "恢复所选", exact: true }).click();
  const restore = page.getByRole("dialog", { name: "恢复内容" });
  await expect(restore).toContainText("默认恢复为私有草稿");
  await restore.getByRole("button", { name: "恢复为私有草稿" }).click();
  await expect(restore).not.toBeVisible();
  await expect(selected).toHaveCount(0);
  await page.getByRole("button", { name: "回收站", exact: true }).click();
  await expect(page.getByLabel("搜索内容")).toHaveValue(title);
  await expect(selected).toBeVisible();
  await page.getByRole("button", { name: new RegExp(title) }).click();
  await page.getByRole("link", { name: "全屏查看" }).click();
  await expect(
    page.getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  await page.getByText("我的笔记", { exact: true }).click();
  await expect(
    page.getByText("PRIVATE_REFINEMENT_NOTE", { exact: true }),
  ).toBeVisible();
  await page.reload();
  await page.getByRole("link", { name: /返回题库/ }).click();
  await expect(page.getByLabel("搜索内容")).toHaveValue(title);
  expect(new URL(page.url()).searchParams.get("sort")).toBe("title");
  const persisted = await (
    await page.request.get(`/api/content/${item.id}`)
  ).json();
  expect(persisted).toMatchObject({
    visibility: "private",
    status: "draft",
    deleted_at: null,
    personal_notes: "PRIVATE_REFINEMENT_NOTE",
  });
});

test("refinement E–F · project image authorization, genuine visitor preview and public return context", async ({
  page,
  browser,
}, info) => {
  await login(page);
  const before = await (await page.request.get("/api/settings")).json();
  await mutate(page, "/settings", "PATCH", {
    modules: { ...before.modules, projects: true },
  });
  const title = unique("原创项目与匿名图片");
  const imageName = unique("项目封面") + ".png";
  const visitorContext = await browser.newContext({
    baseURL: new URL(page.url()).origin,
  });
  try {
    await page.goto("/workspace/new/project");
    await page.getByLabel("标题", { exact: true }).fill(title);
    await fillEditor(page, "## 项目目标\n\n使用独立授权的插图展示原创项目。");
    await page
      .getByLabel("项目摘要", { exact: true })
      .fill("从整理问题到回忆答案的本地学习工具。");
    // The service deduplicates files by content. A fresh name alone can reuse
    // an earlier suite's authorized image; render distinct valid PNG pixels.
    const coverPng = await page.evaluate((label) => {
      const canvas = document.createElement("canvas");
      canvas.width = 900;
      canvas.height = 240;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Canvas is unavailable");
      context.fillStyle = "#faf9f6";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.fillStyle = "#2a7560";
      context.font = "18px sans-serif";
      context.fillText(label, 24, 90);
      return canvas.toDataURL("image/png").split(",")[1];
    }, imageName);
    const uploaded = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/files" &&
        r.request().method() === "POST",
    );
    await page.getByLabel("上传项目封面", { exact: true }).setInputFiles({
      name: imageName,
      mimeType: "image/png",
      buffer: Buffer.from(coverPng, "base64"),
    });
    const fileResponse = await uploaded;
    expect(fileResponse.ok(), await fileResponse.text()).toBeTruthy();
    const file = await fileResponse.json();
    expect(file.duplicate).toBe(false);
    expect(file.is_public).toBe(false);
    await expect(page.getByAltText("当前项目封面")).toBeVisible();
    const project = await saveNew(page);
    await page.reload();
    await expect(page.getByAltText("当前项目封面")).toBeVisible();
    expect((await visitorContext.request.get(file.url)).status()).toBe(404);
    await page.getByRole("button", { name: "检查并发布", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "公开发布检查" });
    const publish = dialog.getByRole("button", {
      name: "确认公开发布",
      exact: true,
    });
    await expect(publish).toBeDisabled();
    const checkbox = dialog.getByLabel(`公开附件 ${imageName}`, {
      exact: true,
    });
    await expect(checkbox).not.toBeChecked();
    await checkbox.check();
    await dialog.getByRole("button", { name: /公开选中的 1 个附件/ }).click();
    await expect(publish).toBeEnabled();
    // A grant is tied to live content, so the unpublished file is still unavailable.
    expect((await visitorContext.request.get(file.url)).status()).toBe(404);
    await publish.click();
    await dialog.getByRole("button", { name: "访客预览", exact: true }).click();
    await expect(dialog.locator(".visitor-preview h1")).toHaveText(title);
    await expect(dialog.locator(".visitor-preview img")).toHaveAttribute(
      "src",
      /^blob:/,
    );
    await dialog.screenshot({
      path: info.outputPath("project-publication-visitor-preview.png"),
    });
    expect((await visitorContext.request.get(file.url)).status()).toBe(200);
    const visitor = await visitorContext.newPage();
    const listPath = "/projects?q=" + encodeURIComponent(title);
    await visitor.goto(listPath);
    await visitor
      .getByRole("link", { name: new RegExp(title) })
      .first()
      .click();
    await expect(
      visitor.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    await expect(visitor.locator(".project-brief img")).toBeVisible();
    await visitor.reload();
    await visitor.locator(".back-link").click();
    expect(new URL(visitor.url()).searchParams.get("q")).toBe(title);
    await visitor.reload();
    await expect(
      visitor.getByRole("link", { name: new RegExp(title) }).first(),
    ).toBeVisible();
    const persisted = await (
      await page.request.get(`/api/content/${project.id}`)
    ).json();
    expect(persisted.extra.cover).toBe(file.url);
  } finally {
    await visitorContext.close();
    await mutate(page, "/settings", "PATCH", { modules: before.modules });
  }
});
