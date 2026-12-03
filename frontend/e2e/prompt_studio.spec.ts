import { expect, test } from "@playwright/test";
import { createServer } from "node:http";
import { login, mutate } from "./helpers";

test("saving a prompt preserves later edits, switches protect drafts, and research is editable", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/models?studio=prompts");
  const editor = page.locator(".cm-content");
  const examples = page.getByLabel("Few-shot 示例（JSON 数组）");
  const save = page.getByRole("button", { name: "保存新版本" });
  const versions = page.getByLabel("已保存版本");
  const original = await versions.inputValue();
  await page.locator(".prompt-examples summary").click();
  await editor.fill("First instruction");
  await examples.fill('[{"case":"A"}]');
  const path = "/api/ai/prompts/qa_extraction";
  let release!: () => void;
  let stored!: () => void;
  const resume = new Promise<void>((resolve) => {
    release = resolve;
  });
  const committed = new Promise<void>((resolve) => {
    stored = resolve;
  });
  // Delay only delivery of the real committed response, keeping the editor interactive.
  await page.route("**" + path, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    stored();
    await resume;
    await route.fulfill({ response });
  });
  await save.click();
  try {
    await committed;
    await editor.fill("Later instruction");
    await examples.fill('[{"case":"B"}]');
  } finally {
    release();
  }
  await expect(versions).not.toHaveValue(original);
  await expect(editor).toHaveText("Later instruction");
  await expect(examples).toHaveValue('[{"case":"B"}]');
  await expect(save).toBeEnabled();
  await versions.selectOption(original);
  await page.getByRole("button", { name: "继续编辑" }).click();
  await expect(editor).toHaveText("Later instruction");
  await page.getByRole("button", { name: "证据研究" }).click();
  await page.getByRole("button", { name: "保留草稿并离开" }).click();
  await expect(page.getByRole("heading", { name: "证据研究" })).toBeVisible();
  await expect(editor).toContainText("研究");
  await page.getByRole("button", { name: "题目提取", exact: true }).click();
  await expect(editor).toHaveText("Later instruction");
  page.once("dialog", (d) => d.accept());
  await page.reload();
  await expect(editor).toHaveText("Later instruction");
  await page.locator(".prompt-examples summary").click();
  await expect(examples).toHaveValue('[{"case":"B"}]');
  await save.click();
  await expect(save).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "发布所选版本" }),
  ).toBeEnabled();
  const catalog = await (await page.request.get(path)).json();
  expect(catalog.versions[0]).toMatchObject({
    system_prompt: "Later instruction",
    examples: [{ case: "B" }],
  });
  expect(catalog.versions[1]).toMatchObject({
    system_prompt: "First instruction",
    examples: [{ case: "A" }],
  });
  expect(String(catalog.active_id)).toBe(original);
  await versions.selectOption(original);
  await expect(editor).toHaveText(
    catalog.versions.find((v: { id: number }) => String(v.id) === original)
      .system_prompt,
  );
});

test("an exhausted probe starts one new check and opens its persisted result", async ({
  page,
}) => {
  let attempts = 0;
  const server = createServer((req, res) => {
    req.resume();
    req.on("end", () => {
      attempts++;
      res.setHeader("Content-Type", "application/json");
      if (attempts === 1) return res.writeHead(503).end("{}");
      res.end(
        JSON.stringify({
          id: "sample",
          model: "demo",
          object: "chat.completion",
          created: 1,
          choices: [
            {
              index: 0,
              finish_reason: "stop",
              message: { role: "assistant", content: '{"ok":true}' },
            },
          ],
        }),
      );
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const address = server.address();
    if (!address || typeof address === "string")
      throw new Error("Expected TCP port");
    await login(page);
    const id = "repeat-probe-" + Date.now();
    const input = {
      source: "json",
      text: JSON.stringify({
        providers: [
          {
            id,
            name: id,
            protocol: "openai_compatible",
            base_url: `http://127.0.0.1:${address.port}/v1`,
            credential_ref: "none",
          },
        ],
        models: [{ id, model_id: "demo", provider_id: id }],
      }),
    };
    const preview = await (
      await mutate(page, "/ai/config/preview", "POST", input)
    ).json();
    await mutate(page, "/ai/config/confirm", "POST", {
      ...input,
      preview_hash: preview.preview_hash,
    });
    const {
      job_ids: [original],
    } = await (
      await mutate(page, "/ai/probe", "POST", { models: [id], tests: ["text"] })
    ).json();
    await page.goto("/workspace/models?studio=jobs");
    const row = page
      .locator(".ai-row")
      .filter({ hasText: "#" + original + " " });
    await expect(row).toContainText("失败");
    await expect(row.getByRole("button", { name: "继续" })).toHaveCount(0);
    const [created] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith("/repeat-probe")),
      row.getByRole("button", { name: "重新检测" }).click(),
    ]);
    expect(created.ok()).toBeTruthy();
    const replacement = (await created.json()).id;
    expect(replacement).not.toBe(original);
    const dialog = page.getByRole("dialog", {
      name: new RegExp("#" + replacement + " "),
    });
    await expect(dialog).toContainText("已完成", { timeout: 20000 });
    await page.keyboard.press("Escape");
    await row.getByRole("button", { name: "重新检测" }).click();
    await expect(dialog).toContainText("已完成");
    expect(attempts).toBe(2);
  } finally {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});
