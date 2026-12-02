import { test, expect } from "@playwright/test";
import { createServer } from "node:http";
import { login, mutate } from "./helpers";

test("Responses stream probe reports first delta and local close while skipping other protocols", async ({
  page,
}, info) => {
  let count = 0;
  const server = createServer((req, res) => {
    req.resume();
    req.on("end", () => {
      count++;
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      const event = {
        type: "response.output_text.delta",
        delta: "synthetic diagnostic only",
        item_id: "msg",
        output_index: 0,
        content_index: 0,
        sequence_number: 1,
        logprobs: [],
      };
      res.write(
        "event: response.output_text.delta\ndata: " +
          JSON.stringify(event) +
          "\n\n",
      );
    });
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  try {
    const addr = server.address();
    if (!addr || typeof addr === "string") throw new Error("Expected TCP port");
    await login(page);
    const modelIds = ["stream-fixture", "chat-fixture"];
    const config = {
      source: "json",
      conflict: "update",
      text: JSON.stringify({
        schema_version: 1,
        providers: modelIds.map((id, i) => ({
          id,
          name: id,
          protocol: i ? "openai_compatible" : "openai_responses",
          base_url: `http://127.0.0.1:${addr.port}`,
          credential_ref: "none",
        })),
        models: modelIds.map((id) => ({ id, model_id: id, provider_id: id })),
        roles: {},
      }),
    };
    const setup = await (
      await mutate(page, "/ai/config/preview", "POST", config)
    ).json();
    await mutate(page, "/ai/config/confirm", "POST", {
      ...config,
      preview_hash: setup.preview_hash,
    });
    await page.goto("/workspace/settings");
    await page.getByRole("tab", { name: "AI 与提示词" }).click();
    await page.getByText("高级能力检测", { exact: true }).click();
    const choices = page.getByRole("group", { name: "测试项" });
    await choices
      .getByRole("checkbox", { name: "文本", exact: true })
      .uncheck();
    await choices
      .getByRole("checkbox", { name: "Responses 流式首段与关流" })
      .check();
    const models = page.getByRole("group", { name: "选择模型" });
    await models.getByLabel(/stream-fixture/).check();
    await models.getByLabel(/chat-fixture.*首段探针不适用/).check();
    const submitted = page.waitForResponse(
      (r) => r.url().endsWith("/api/ai/probe") && r.status() === 200,
    );
    await page.getByRole("button", { name: "运行所选检测" }).click();
    const batch = await (await submitted).json();
    expect(batch.skipped).toEqual([
      {
        model_id: "chat-fixture",
        test: "stream_close",
        status: "not_applicable",
      },
    ]);
    await expect(
      page
        .locator(".ai-row")
        .filter({ hasText: "#" + batch.job_ids[0] })
        .first(),
    ).toContainText("已完成");
    await page.getByRole("tab", { name: "AI 模型", exact: true }).click();
    await page.getByText("高级能力检测", { exact: true }).click();
    const result = page
      .locator(".ai-stack p")
      .filter({
        hasText: /stream-fixture.*首段 \d+ ms，客户端已关闭/,
        hasNotText: "历史配置",
      })
      .first();
    await expect(result).toBeVisible();
    await expect(
      page.getByText("synthetic diagnostic only", { exact: true }),
    ).toHaveCount(0);
    expect(count).toBe(1);
    await result.screenshot({
      path: info.outputPath("stream-observation.png"),
    });
  } finally {
    server.closeAllConnections();
    await new Promise<void>((r) => server.close(() => r()));
  }
});
