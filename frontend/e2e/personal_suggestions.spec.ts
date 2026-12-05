import { expect, test } from "@playwright/test";
import { createServer } from "node:http";
import { create, login, mutate } from "./helpers";

test("personal suggestions survive reload and remain independently reviewable", async ({
  page,
}) => {
  // The provider is the only test double. The real worker writes the suggestions.
  let calls = 0;
  const provider = createServer((req, res) => {
    req.resume();
    res.setHeader("Content-Type", "application/json");
    const content = JSON.stringify({ body_md: "个人建议 " + ++calls });
    res.end(
      JSON.stringify({
        id: "sample",
        object: "chat.completion",
        created: 1,
        model: "sample",
        choices: [
          {
            index: 0,
            finish_reason: "stop",
            message: { role: "assistant", content },
          },
        ],
      }),
    );
  });
  await new Promise<void>((resolve) =>
    provider.listen(0, "127.0.0.1", resolve),
  );
  try {
    await login(page);
    const address = provider.address();
    if (!address || typeof address === "string")
      throw new Error("Expected a TCP port");
    const config = await (await page.request.get("/api/ai/config")).json();
    const id = "suggestions-" + Date.now();
    const request = {
      source: "json",
      conflict: "update",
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
        models: [{ id, provider_id: id, model_id: "sample" }],
        roles: { review: id },
      }),
    };
    const preview = await (
      await mutate(page, "/ai/config/preview", "POST", request)
    ).json();
    await mutate(page, "/ai/config/confirm", "POST", {
      ...request,
      preview_hash: preview.preview_hash,
    });
    try {
      const q = await create(page, "question");
      const base = "/answers/" + q.id;
      await mutate(page, base + "/personal", "POST", {
        body_md: "初始个人答案",
      });
      await mutate(page, base + "/reflections", "POST", {
        body_md: "整理我的思路",
      });
      await page.goto(
        "/workspace/content/question?item=" +
          q.id +
          "&q=" +
          encodeURIComponent(q.title),
      );
      await page.getByRole("tab",{name:"我的答案"}).click();
      await page.locator(".answer-reflections summary").click();
      await page.getByLabel(/整理我的思路/).check();
      const generate = page.getByRole("button", {
        name: "根据所选感悟整理建议",
      });
      const suggestions = page.getByRole("region", {
        name: "个人答案整理建议",
      });
      await generate.click();
      await expect(suggestions).toContainText("个人建议 1");
      await generate.click();
      await expect(suggestions).toContainText("个人建议 2");
      await page.reload();
      await page.getByRole("tab",{name:"我的答案"}).click();
      await expect(suggestions).toContainText("个人建议 2");
      await suggestions.getByRole("button", { name: "较早建议" }).click();
      await expect(suggestions).toContainText("个人建议 1");
      await suggestions.getByRole("button", { name: "拒绝建议" }).click();
      await expect(suggestions).toContainText("个人建议 2");
      await suggestions.getByRole("button", { name: "采纳为新版本" }).click();
      await expect(suggestions).toHaveCount(0);
      await page.reload();
      await page.getByRole("tab",{name:"我的答案"}).click();
      await expect(page.getByText("个人建议 2", { exact: true })).toBeVisible();
      await expect(suggestions).toHaveCount(0);
      const library = await (await page.request.get("/api" + base)).json();
      expect(library.entries[0].current_revision).toBe(2);
      expect(library.reflections[0].incorporated_into_revision_id).toBe(
        library.entries[0].current.id,
      );
      expect(calls).toBe(2);
    } finally {
      await mutate(page, "/ai/config/roles", "PUT", { roles: config.roles });
    }
  } finally {
    provider.closeAllConnections();
    await new Promise<void>((resolve) => provider.close(() => resolve()));
  }
});
