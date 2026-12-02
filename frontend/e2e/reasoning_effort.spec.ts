import { expect, test } from "@playwright/test";
import { createServer } from "node:http";
import { login } from "./helpers";

test("reasoning effort persists per model, reaches the worker, and can return to provider defaults", async ({
  page,
}) => {
  const model = "gpt-6-luna";
  const provider = `推理档位验收 ${Date.now()}`;
  const requests: Record<string, unknown>[] = [];
  // Only the external model transport is a fixture; the web app, DB and worker are real.
  const upstream = createServer(async (req, res) => {
    if (req.method !== "POST" || req.url !== "/v1/chat/completions") {
      res.writeHead(404).end();
      return;
    }
    const parts = [];
    for await (const part of req) parts.push(part);
    requests.push(JSON.parse(Buffer.concat(parts).toString("utf8")));
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "fixture-effort",
        object: "chat.completion",
        created: 1,
        model,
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
  await new Promise<void>((ready) => upstream.listen(0, "127.0.0.1", ready));
  try {
    const address = upstream.address();
    if (!address || typeof address === "string")
      throw new Error("Expected a loopback port");
    const base = `http://127.0.0.1:${address.port}/v1`;
    await login(page);
    await page.goto("/workspace/models?view=add");
    await page
      .getByRole("button", { name: "本机兼容服务", exact: true })
      .click();
    await page.getByText("高级设置", { exact: true }).click();
    await page.getByLabel("服务名称", { exact: true }).fill(provider);
    await page.getByLabel("Base URL", { exact: true }).fill(base);
    const modelId = page.getByLabel("模型 ID", { exact: true });
    const choice = (name: string) =>
      page.getByRole("radio", {
        name: name === "服务商默认" ? name : new RegExp(`\\b${name}$`),
        exact: true,
      });
    await modelId.fill(model);
    for (const effort of ["none", "low", "medium", "high", "xhigh", "max"])
      await expect(choice(effort)).toBeVisible();
    await expect(choice("minimal")).toHaveCount(0);
    await choice("high").check();
    await modelId.fill("unlisted-local-model");
    await expect(choice("high")).toHaveCount(0);
    await modelId.fill(model);
    await expect(choice("服务商默认")).toBeChecked();
    await choice("high").check();
    await page.getByRole("button", { name: "保存模型", exact: true }).click();
    const row = page
      .getByRole("region", { name: provider, exact: true })
      .getByRole("listitem")
      .filter({ hasText: model });
    await expect(row).toBeVisible();
    await page.reload();

    const textTest = async (level: string | null) => {
      const count = requests.length;
      const job = page.waitForResponse(
        (r) =>
          r.url().endsWith("/api/ai/probe") && r.request().method() === "POST",
      );
      await row.getByRole("button", { name: "测试文本" }).click();
      const created = await job;
      expect(created.ok()).toBeTruthy();
      const {
        job_ids: [jobId],
      } = await created.json();
      await expect
        .poll(
          async () =>
            (await (await page.request.get(`/api/ai/jobs/${jobId}`)).json())
              .status,
          { timeout: 30000 },
        )
        .toBe("completed");
      expect(requests).toHaveLength(count + 1);
      expect(requests[count].model).toBe(model);
      if (level === null)
        expect(requests[count]).not.toHaveProperty("reasoning_effort");
      else expect(requests[count].reasoning_effort).toBe(level);
    };
    await textTest("high");
    const edit = row.getByRole("button", { name: /推理强度/ });
    await edit.click();
    await expect(choice("high")).toBeChecked();
    await choice("none").check();
    await page.getByRole("button", { name: "保存强度" }).click();
    await expect(choice("none")).toHaveCount(0);
    await textTest("none");

    await edit.click();
    await expect(choice("none")).toBeChecked();
    await choice("服务商默认").check();
    await page.getByRole("button", { name: "保存强度" }).click();
    await expect(choice("服务商默认")).toHaveCount(0);
    await page.reload();
    await textTest(null);
    await edit.click();
    await expect(choice("服务商默认")).toBeChecked();
  } finally {
    upstream.closeAllConnections();
    await new Promise<void>((closed) => upstream.close(() => closed()));
  }
});
