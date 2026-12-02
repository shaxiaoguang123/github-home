import { expect, test } from "@playwright/test";
import { create, login, mutate } from "./helpers";

test("api2 opt-in · selected Markdown proposals survive reload and require explicit application", async ({
  page,
}) => {
  test.skip(
    process.env.MARGIN_READING_LIVE_API2 !== "1",
    "Explicit api2 opt-in, original acceptance text only",
  );
  test.setTimeout(240000);
  await login(page);
  const parsed = await (
    await mutate(page, "/ai/config/preview", "POST", { source: "local" })
  ).json();
  const registry = await (
    await mutate(page, "/ai/config/confirm", "POST", {
      source: "local",
      preview_hash: parsed.preview_hash,
    })
  ).json();
  const model = registry.models.find(
    (m: { provider_id: string; model_id: string }) =>
      m.provider_id === "local-api2" && m.model_id === "gpt-6-luna",
  );
  expect(model).toBeTruthy();
  const quote = "演示试验中，索引保留 17 天；查询延迟没有测量。";
  const body = "🍃 独立上下文\r\n" + quote + "\r\n另行记录的段落。";
  const results: object[] = [];
  for (const action of ["rewrite", "extract"]) {
    const note = await create(page, "note", { title: "演示 · 选区验收", body });
    const base = "/v2/notes/" + note.id + "/selection-suggestions";
    let currentBody = body;
    await page.goto("/workspace/editor/" + note.id);
    const editor = page.locator(".cm-content").first();
    await expect(editor).toContainText("独立上下文");
    await editor.getByText(quote, { exact: true }).click({ clickCount: 3 });
    await page.getByRole("button", { name: "AI 选区助手" }).click();
    const panel = page.getByRole("region", { name: "AI 选区助手" });
    const selected = await panel.getByLabel("将发送的选区").textContent();
    expect(selected?.trim()).toBe(quote);
    expect(selected).not.toContain("独立上下文");
    await panel.getByLabel("发送至模型").selectOption(model.id);
    await panel.getByLabel("处理方式").selectOption(action);
    const receipt = page.waitForResponse(
      (r) => r.url().endsWith(base) && r.request().method() === "POST",
    );
    await panel.getByRole("button", { name: "发送所选文字" }).click();
    const response = await receipt;
    expect(response.status()).toBe(201);
    const job = await response.json();
    expect(job.provider_id).toBe("local-api2");
    await page.reload();
    await page.getByRole("button", { name: "AI 选区助手" }).click();
    const getJob = async () =>
      await (await page.request.get("/api/ai/jobs/" + job.id)).json();
    await expect
      .poll(async () => (await getJob()).status, {
        timeout: 90000,
        intervals: [2500, 5000, 7500],
      })
      .toBe("completed");
    const done = await getJob();
    const draft: string = done.results[0].body_md;
    expect(draft.trim()).toBeTruthy();
    expect(draft).toContain("17");
    const item = async () =>
      await (await page.request.get("/api/content/" + note.id)).json();
    expect((await item()).body).toBe(currentBody);
    await panel
      .getByRole("button", {
        name: action === "rewrite" ? "接受并替换选区" : "将要点插入选区后",
      })
      .click();
    const output = draft.trimEnd().replace(/\r?\n/g, "\r\n");
    currentBody = body.replace(quote, () =>
      action === "rewrite" ? output : quote + "\r\n\r\n" + output + "\r\n",
    );
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect.poll(async () => (await item()).body).toBe(currentBody);
    results.push({
      action,
      provider: job.provider_id,
      model: done.model,
      prompt_version: job.prompt_version,
      calls: done.calls,
      tokens: done.tokens,
      latency_ms: done.latency_ms,
      preserves_value: draft.includes("17"),
      output: draft,
    });
  }
  await test.info().attach("original-fixture-live-results", {
    body: JSON.stringify(results, null, 2),
    contentType: "application/json",
  });
});
