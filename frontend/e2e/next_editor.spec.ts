import { test, expect } from "@playwright/test";
import { login, unique, create, mutate } from "./helpers";

test("unsaved new draft survives command navigation and reload", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/new/note");
  const title = unique("编辑中");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await page.locator(".v3-document, .cm-content").first().fill("草稿尚未入库");
  await page.getByRole("button", { name: "全局搜索", exact: true }).click();
  await page.getByRole("combobox", { name: "全局搜索" }).fill("工作台概览");
  await page.getByRole("option", { name: /工作台概览/ }).click();
  await expect(
    page.getByRole("dialog", { name: "离开编辑页面？" }),
  ).toBeVisible({ timeout: 3000 });
  await page.getByRole("button", { name: "保留草稿并离开" }).click();
  await expect(page).toHaveURL(/\/workspace$/);
  await page.goto("/workspace/new/note");
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(title);
  page.once("dialog", (d) => d.accept());
  await page.reload();
  await expect(page.locator(".v3-document, .cm-content").first()).toContainText(
    "草稿尚未入库",
  );
});

test("first save retains edits made after the real database commit", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/new/note");
  const title = unique("首次保存");
  await page.getByLabel("标题", { exact: true }).fill(title);
  const editor = page.locator(".v3-document, .cm-content").first();
  await editor.fill("first snapshot");
  let posted!: () => void, release!: () => void;
  const accepted = new Promise<void>((resolve) => {
    posted = resolve;
  });
  const hold = new Promise<void>((resolve) => {
    release = resolve;
  });
  let postCount = 0;
  await page.route("**/api/content", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    ++postCount;
    const response = await route.fetch();
    posted();
    await hold;
    await route.fulfill({ response });
  });
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await accepted;
  await editor.fill("typed while server reply was delayed");
  release();
  await expect(page).toHaveURL(/\/workspace\/editor\/\d+(?:\?|$)/);
  const id = new URL(page.url()).pathname.split("/").pop();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/content/" + id)).json()).body,
      { timeout: 6500 },
    )
    .toBe("typed while server reply was delayed");
  expect(postCount).toBe(1);
});

test("conflicts preserve the server version and let the user keep a private copy", async ({
  page,
}) => {
  await login(page);
  const q = await create(page, "article", {
    visibility: "public",
    status: "published",
  });
  await page.goto("/workspace/editor/" + q.id);
  const editor = page.locator(".v3-document, .cm-content").first();
  await expect(editor).toContainText("原创验收内容");
  await mutate(page, "/content/" + q.id, "PATCH", {
    version: q.version,
    body: "other window",
  });
  await editor.fill("my preserved changes");
  const writes: number[] = [];
  page.on("response", (r) => {
    if (
      r.url().endsWith("/api/content/" + q.id) &&
      r.request().method() === "PATCH"
    )
      writes.push(r.status());
  });
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "有更新的服务器版本" }),
  ).toBeVisible();
  await expect(editor).toContainText("my preserved changes");
  await page.waitForTimeout(2700);
  expect(writes).toEqual([409]);
  await page.getByRole("button", { name: "另存为私有草稿" }).click();
  await expect(page).toHaveURL(
    (url) => url.pathname === `/workspace/new/${q.kind}`,
  );
  await expect(editor).toContainText("my preserved changes");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace\/editor\/\d+(?:\?|$)/);
  const copy = await (
    await page.request.get("/api/content/" + new URL(page.url()).pathname.split("/").pop())
  ).json();
  expect(copy.id).not.toBe(q.id);
  expect(copy.kind).toBe(q.kind);
  expect(copy.status).toBe("draft");
  expect(copy.visibility).toBe("private");
  expect(copy.body).toBe("my preserved changes");
  expect(
    (await (await page.request.get("/api/content/" + q.id)).json()).body,
  ).toBe("other window");
});

test("retry after an unseen create acknowledgement reuses the created identity", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/new/note");
  const title = unique("断线重试");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await page.locator(".v3-document, .cm-content").first().fill("A");
  const headers: string[] = [];
  await page.route("**/api/content", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    headers.push(route.request().headers()["x-margin-draft-id"]);
    const r = await route.fetch();
    return headers.length === 1
      ? route.abort("failed")
      : route.fulfill({ response: r });
  });
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByText("保存失败，可重试")).toBeVisible();
  await page.locator(".v3-document, .cm-content").first().fill("B");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace\/editor\/\d+(?:\?|$)/);
  expect(headers.length).toBe(2);
  expect(headers[0]).toBe(headers[1]);
  const found = await (
    await page.request.get("/api/content?q=" + encodeURIComponent(title))
  ).json();
  expect(found.total).toBe(1);
  expect(found.items[0].body).toBe("B");
});

test("a corrected draft can retry after a real create validation error", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/new/note");
  const title = unique("修正");
  await page.getByLabel("标题", { exact: true }).fill(title);
  const source = page.getByLabel("资料来源");
  await source.fill("x".repeat(2001));
  const invalid = page.waitForResponse(
    (r) => r.url().endsWith("/api/content") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "保存", exact: true }).click();
  expect((await invalid).status()).toBe(422);
  await expect(page.getByText("保存失败，可重试")).toBeVisible();
  await source.fill("corrected");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace\/editor\/\d+(?:\?|$)/);
  const saved = await (
    await page.request.get("/api/content/" + new URL(page.url()).pathname.split("/").pop())
  ).json();
  expect(saved.source).toBe("corrected");
});

test("settings keep edits typed after a PATCH commits", async ({ page }) => {
  await login(page);
  await page.goto("/workspace/settings");
  const input = page.getByLabel("网站名称", { exact: true });
  const initial = await input.inputValue();
  await input.fill("旧请求中的网站名称");
  let committed!: () => void, release!: () => void;
  const accepted = new Promise<void>((r) => (committed = r)),
    hold = new Promise<void>((r) => (release = r));
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    const response = await route.fetch();
    committed();
    await hold;
    await route.fulfill({ response });
  });
  await page.getByRole("button", { name: "保存设置", exact: true }).click();
  await accepted;
  await input.fill("更晚的设置编辑");
  release();
  await expect(page.getByText("此前修改已保存，新输入仍待保存")).toBeVisible();
  await expect(input).toHaveValue("更晚的设置编辑");
  await page.getByRole("button", { name: "保存设置", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/settings")).json()).site_name,
    )
    .toBe("更晚的设置编辑");
  await mutate(page, "/settings", "PATCH", { site_name: initial });
});

test("OCR corrections and rule drafts restore after leaving the document", async ({
  page,
}) => {
  await login(page);
  const { csrf } = await import("./helpers");
  const title = unique("校对");
  const upload = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "original.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("1. " + title + "\nAnswer: first answer"),
      },
    },
  });
  const { id } = await upload.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).status,
    )
    .toBe("ready");
  await page.goto("/workspace/import/" + id);
  await page.getByRole("button", {name: "文字校对", exact: true}).click();
  const edit = page.locator(".v3-document, .cm-content").first();
  await edit.fill("1. " + title + "\nAnswer: revised answer");
  page.once("dialog", (d) => d.accept());
  await page.reload();
  await expect(edit).toContainText("revised answer");
  await page.getByRole("button", { name: "拆分预览", exact: true }).click();
  const question = page.getByLabel("题目 1 标题");
  await question.fill(title + " 待保存");
  page.once("dialog", (d) => d.accept());
  await page.reload();
  await expect(question).toHaveValue(title + " 待保存");
  await page.getByRole("button", { name: "保存预览草稿" }).click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).drafts[0]
          ?.title,
    )
    .toBe(title + " 待保存");
});

test("server expiry clears previously persisted recovery on a cold reload", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/new/note");
  await page.getByLabel("标题", { exact: true }).fill("expired recovery");
  await expect
    .poll(() =>
      page.evaluate(() =>
        Object.keys(sessionStorage).some((k) => k.startsWith("margin:draft:")),
      ),
    )
    .toBe(true);
  await mutate(page, "/auth/logout", "POST");
  page.once("dialog", (dialog) => dialog.accept());
  await page.reload();
  await expect(page).toHaveURL(/\/login$/);
  expect(
    await page.evaluate(() =>
      Object.keys(sessionStorage).some((k) => k.startsWith("margin:draft:")),
    ),
  ).toBe(false);
});

test("a transient auth failure keeps private recovery while logout clears it", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/new/note");
  await page.getByLabel("标题", { exact: true }).fill("temporarily offline");
  let failure = true;
  await page.route("**/api/auth/me", (route) =>
    failure
      ? route.fulfill({
          status: 503,
          contentType: "application/json",
          body: '{"detail":"test outage"}',
        })
      : route.continue(),
  );
  page.once("dialog", (d) => d.accept());
  await page.reload();
  await expect(page.getByText("test outage")).toBeVisible();
  await expect(page).toHaveURL(/\/workspace\/new\/note/);
  failure = false;
  await page.getByRole("button", { name: "重新加载" }).first().click();
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(
    "temporarily offline",
  );
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "退出登录" }).click();
  await expect(page).toHaveURL(/\/login/);
  expect(
    await page.evaluate(() =>
      Object.keys(sessionStorage).some((k) => k.startsWith("margin:draft:")),
    ),
  ).toBe(false);
});

for (const [width, height, theme] of [
  [1440, 900, "light"],
  [1440, 900, "dark"],
  [390, 844, "light"],
  [390, 844, "dark"],
] as const) {
  test(`draft exit dialog at ${width} in ${theme}`, async ({ page }, info) => {
    await page.setViewportSize({ width, height });
    await page.addInitScript(
      (t) => localStorage.setItem("margin-theme", t),
      theme,
    );
    await login(page);
    await page.goto("/workspace/new/note");
    await page
      .getByLabel("标题", { exact: true })
      .fill("原创草稿：异常退出时如何保存文字");
    await page
      .locator(".v3-document, .cm-content")
      .first()
      .fill("这是一份用来验证恢复与放弃操作的原创资料。");
    await page.locator("a.back-link").click();
    const dialog = page.getByRole("dialog", { name: "离开编辑页面？" });
    await expect(dialog).toBeVisible();
    await expect
      .poll(async () => {
        const outer = (await dialog.boundingBox())!;
        return await dialog.getByRole("button").evaluateAll(
          (buttons, box) =>
            buttons.every((b) => {
              const rect = b.getBoundingClientRect();
              return (
                rect.left >= box.x - 1 && rect.right <= box.x + box.width + 1
              );
            }),
          outer,
        );
      })
      .toBe(true);
    await page.screenshot({
      path: info.outputPath("draft-guard.png"),
      animations: "disabled",
    });
    await dialog.getByRole("button", { name: "放弃更改" }).click();
    await expect(page).toHaveURL(/\/content\/note$/);
    await page.goto("/workspace/new/note");
    await expect(page.getByLabel("标题", { exact: true })).toHaveValue("");
  });
}
