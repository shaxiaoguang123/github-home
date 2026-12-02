import { expect, test } from "@playwright/test";
import { createServer } from "node:http";
import { login } from "./helpers";

test("add models by discovery and by hand using a loopback provider", async ({
  page,
}) => {
  const suffix = Date.now();
  const providerName = `验收服务 ${suffix}`;
  const catalogModel = `catalog-${suffix}`;
  const manualModel = `lab/manual-${suffix}`;
  const providerOnly = `upstream-private-marker-${suffix}`;
  const key = `fixture-accepted-${suffix}`;
  const wrongKey = `fixture-rejected-${suffix}`;
  const requestedModels: string[] = [];
  let catalogAvailable = true;
  const upstream = createServer(async (req, res) => {
    res.setHeader("content-type", "application/json");
    if (req.headers.authorization !== `Bearer ${key}`) {
      res
        .writeHead(401)
        .end(JSON.stringify({ error: { message: providerOnly } }));
      return;
    }
    if (req.method === "GET" && req.url === "/v1/models" && catalogAvailable) {
      res.end(
        JSON.stringify({
          object: "list",
          data: [
            {
              id: catalogModel,
              object: "model",
              created: 1,
              owned_by: providerOnly,
            },
          ],
        }),
      );
      return;
    }
    if (req.method === "POST" && req.url === "/v1/chat/completions") {
      const chunks: Buffer[] = [];
      for await (const chunk of req) chunks.push(chunk);
      const { model } = JSON.parse(Buffer.concat(chunks).toString());
      requestedModels.push(model);
      res.end(
        JSON.stringify({
          id: "fixture-chat",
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
      return;
    }
    res
      .writeHead(404)
      .end(JSON.stringify({ error: { message: providerOnly } }));
  });
  await new Promise<void>((resolve) =>
    upstream.listen(0, "127.0.0.1", resolve),
  );
  try {
    const addr = upstream.address();
    if (!addr || typeof addr === "string")
      throw new Error("Expected a TCP port");
    const endpoint = `http://127.0.0.1:${addr.port}/v1`;
    const browserUpstreamRequests: string[] = [];
    const repeatedSecrets: string[] = [];
    let keySaved = false;
    page.on("request", (request) => {
      if (request.url().startsWith(endpoint + "/"))
        browserUpstreamRequests.push(request.url());
      if (keySaved && (request.postData() || "").includes(key))
        repeatedSecrets.push(new URL(request.url()).pathname);
    });
    await login(page);
    await page.goto("/workspace/models?view=add");
    const apiKey = page.getByLabel("API Key", { exact: true });
    const url = page.getByLabel("Base URL", { exact: true });
    const modelID = page.getByLabel("模型 ID", { exact: true });
    const getCatalog = page.getByRole("button", { name: "获取模型列表" });
    const save = page.getByRole("button", { name: "保存模型", exact: true });
    const discoverResponse = () =>
      page.waitForResponse((r) => r.url().endsWith("/api/ai/config/discover"));

    await page
      .getByRole("button", { name: "本机兼容服务", exact: true })
      .click();
    await page.getByText("高级设置", { exact: true }).click();
    await page.getByLabel("服务名称", { exact: true }).fill(providerName);
    await url.fill(endpoint);
    await expect(apiKey).toHaveAttribute("type", "password");
    await apiKey.fill(wrongKey);
    await modelID.fill("kept-on-error");
    const [rejected] = await Promise.all([
      discoverResponse(),
      getCatalog.click(),
    ]);
    expect(rejected.ok()).toBe(false);
    expect(rejected.headers()["cache-control"]).toContain("no-store");
    const { detail: rejectedMessage } = await rejected.json();
    expect(rejectedMessage).not.toContain(wrongKey);
    expect(rejectedMessage).not.toContain(providerOnly);
    await expect(
      page.getByRole("alert").filter({ hasText: rejectedMessage }),
    ).toBeVisible();
    await expect(apiKey).toHaveValue(wrongKey);
    await expect(modelID).toHaveValue("kept-on-error");
    await expect(url).toHaveValue(endpoint);
    await apiKey.fill(key);
    const [catalog] = await Promise.all([
      discoverResponse(),
      getCatalog.click(),
    ]);
    expect(catalog.ok()).toBe(true);
    expect(catalog.headers()["cache-control"]).toContain("no-store");
    expect(await catalog.json()).toEqual({ models: [catalogModel] });
    await page.getByLabel("服务商模型目录").selectOption(catalogModel);
    await expect(modelID).toHaveValue(catalogModel);
    const [saved] = await Promise.all([
      page.waitForResponse((r) => r.url().endsWith("/api/ai/config/models")),
      save.click(),
    ]);
    expect(saved.ok()).toBe(true);
    expect(saved.headers()["cache-control"]).toContain("no-store");
    expect(await saved.text()).not.toContain(key);
    keySaved = true;
    const first = page.locator(".model-row").filter({ hasText: catalogModel });
    await first.getByRole("button", { name: "测试文本" }).click();
    await expect(first).toContainText("文本已通过", { timeout: 30000 });
    expect(requestedModels).toEqual([catalogModel]);

    await page.goto("/workspace/models?view=add");
    await page.getByRole("button", { name: providerName, exact: true }).click();
    await expect(
      page.getByText("已保存在此设备", { exact: false }),
    ).toBeVisible();
    expect(
      await page
        .locator("input")
        .evaluateAll((inputs) => inputs.map((i) => i.value)),
    ).not.toContain(key);
    await modelID.fill(manualModel);
    catalogAvailable = false;
    const [unlisted] = await Promise.all([
      discoverResponse(),
      getCatalog.click(),
    ]);
    expect(unlisted.status()).toBe(502);
    expect(unlisted.headers()["cache-control"]).toContain("no-store");
    const { detail } = await unlisted.json();
    expect(detail).toContain("手动填写模型 ID");
    expect(detail).not.toContain(providerOnly);
    await expect(
      page.getByText(detail, { exact: false }).first(),
    ).toBeVisible();
    await expect(modelID).toHaveValue(manualModel);
    await save.click();
    await expect(
      page.locator(".model-row").filter({ hasText: manualModel }),
    ).toBeVisible();
    await page.reload();
    await expect(
      page.locator(".model-row").filter({ hasText: manualModel }),
    ).toBeVisible();
    await expect(first).toContainText("文本已通过");
    const registry = await page.request.get("/api/ai/config");
    expect(registry.ok()).toBe(true);
    const config = await registry.json();
    const providers = config.providers.filter(
      (p: { name: string }) => p.name === providerName,
    );
    expect(providers).toHaveLength(1);
    expect(providers[0]).toMatchObject({
      base_url: endpoint,
    });
    const models = config.models.filter(
      (m: { provider_id: string }) => m.provider_id === providers[0].id,
    );
    expect(models.map((m: { model_id: string }) => m.model_id).sort()).toEqual(
      [catalogModel, manualModel].sort(),
    );
    expect(JSON.stringify(config)).not.toContain(providerOnly);
    expect(JSON.stringify(config)).not.toContain(key);
    const browserStorage = await page.evaluate(() =>
      JSON.stringify([localStorage, sessionStorage]),
    );
    expect(browserStorage).not.toContain(key);
    expect(browserStorage).not.toContain(wrongKey);
    await expect(page.locator("body")).not.toContainText(key);
    expect(repeatedSecrets).toEqual([]);
    expect(browserUpstreamRequests).toEqual([]);
  } finally {
    upstream.closeAllConnections();
    await new Promise<void>((resolve) => upstream.close(() => resolve()));
  }
});
