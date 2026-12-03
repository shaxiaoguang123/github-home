import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { create, login } from "./helpers";

for (const [width, theme] of [
  [1440, "light"],
  [390, "dark"],
] as const) {
  test(`private answers and Prompt Studio · ${width} ${theme}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.addInitScript(
      (t) => localStorage.setItem("margin-theme", t),
      theme,
    );
    const output = "../tmp/v2-evidence/library-studio";
    await mkdir(output, { recursive: true });
    await login(page);
    const question = await create(page, "question", {
      answer: "Original explanation",
    });
    await page.goto("/workspace/content/question");
    await page.getByLabel("搜索内容", { exact: true }).fill(question.title);
    await page
      .getByRole("button", { name: new RegExp(question.title) })
      .click();
    await page.getByRole("tab", { name: "我的答案" }).click();
    await page.getByRole("button", { name: "撰写我的答案" }).click();
    await page.locator(".cm-content").fill("My independent revision");
    await page.getByRole("button", { name: "保存新版本" }).click();
    await expect(
      page.getByText("My independent revision", { exact: true }),
    ).toBeVisible();
    await page.locator(".answer-reflections summary").click();
    await page.getByLabel("本次学习感悟").fill("What I learned");
    await page.getByRole("button", { name: "保存感悟" }).click();
    await expect(
      page.getByText("What I learned", { exact: false }).last(),
    ).toBeVisible();
    await page.screenshot({ path: `${output}/answers-${width}-${theme}.png` });
    await page.goto("/workspace/settings");
    await page.getByRole("tab", { name: "AI 与提示词" }).click();
    await page.getByRole("tab", { name: "Prompt Studio" }).click();
    const version = page.getByLabel("已保存版本");
    const original = await version.inputValue();
    await page
      .locator(".cm-content")
      .fill("Return JSON with verifiable evidence.");
    await page.getByRole("button", { name: "保存新版本" }).click();
    const publish = page.getByRole("button", { name: "发布所选版本" });
    await expect(publish).toBeEnabled();
    await publish.click();
    await expect(publish).toBeDisabled();
    await version.selectOption(original);
    await publish.click();
    await expect(publish).toBeDisabled();
    await page.screenshot({ path: `${output}/prompts-${width}-${theme}.png` });
  });
}

test("import two model profiles and compare saved prompt outputs", async ({
  page,
}) => {
  const { createServer } = await import("node:http");
  const server = createServer((req, res) => {
    req.resume();
    req.on("end", () => {
      res.setHeader("Content-Type", "application/json");
      res.end(
        JSON.stringify({
          id: "chatcmpl-sample",
          object: "chat.completion",
          created: 1,
          model: "sample",
          choices: [
            {
              index: 0,
              finish_reason: "stop",
              message: { role: "assistant", content: '{"answer":2}' },
            },
          ],
          usage: { prompt_tokens: 5, completion_tokens: 3, total_tokens: 8 },
        }),
      );
    });
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  try {
    const address = server.address();
    if (!address || typeof address === "string")
      throw new Error("loopback port unavailable");
    await login(page);
    await page.goto("/workspace/settings");
    await page.getByRole("tab", { name: "AI 与提示词" }).click();
    await page.getByRole("button", { name: "导入配置" }).click();
    await page.getByLabel("配置来源").selectOption("json");
    const providers = ["sample-a", "sample-b"].map((id) => ({
      id,
      name: id,
      protocol: "openai_compatible",
      base_url: `http://127.0.0.1:${address.port}`,
      credential_ref: "none",
    }));
    const models = providers.map((p) => ({
      id: p.id,
      provider_id: p.id,
      model_id: "sample",
    }));
    await page
      .getByLabel("配置内容")
      .fill(
        JSON.stringify({
          schema_version: 1,
          providers,
          models,
          roles: { text: "sample-a", review: "sample-b" },
        }),
      );
    await page.getByLabel("相同 ID").selectOption("update");
    await page.getByRole("button", { name: "预览配置" }).click();
    await expect(page.getByText("确认导入", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "确认保存" }).click();
    await expect(
      page.getByText("模型配置已保存", { exact: true }),
    ).toBeVisible();
    await page.getByRole("tab", { name: "Prompt Studio" }).click();
    const examples = JSON.parse(
      await page.getByLabel("测试样本（JSON 数组）").inputValue(),
    );
    expect(examples[0].inputs.blocks).toHaveLength(4);
    expect(examples[0].inputs).not.toHaveProperty("expected");
    expect(examples[0].expected.questions[1].answers).toEqual([]);
    const version = page
      .getByRole("group", { name: "测试版本" })
      .getByRole("checkbox")
      .first();
    await version.check();
    const modelGroup = page.getByRole("group", { name: "比较模型" });
    for (const id of ["sample-a", "sample-b"])
      await modelGroup.getByRole("checkbox", { name: new RegExp(id) }).check();
    await page.getByLabel("测试样本（JSON 数组）").fill(
      JSON.stringify([
        {
          inputs: {
            question: "1+1",
            output_contract:
              "Return the result as a number in the answer field.",
          },
          expected: { answer: 2 },
        },
      ]),
    );
    const sent = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/ai/evaluation") &&
        r.request().method() === "POST",
    );
    await page.getByRole("button", { name: "开始评估" }).click();
    const ids = (await (await sent).json()).job_ids;
    expect(ids).toHaveLength(2);
    for (const id of ids) {
      const row = page
        .locator(".ai-row")
        .filter({
          has: page.locator("strong", { hasText: new RegExp(`^#${id} `) }),
        });
      await expect(row).toContainText("1/1", { timeout: 25000 });
      const job = await (await page.request.get(`/api/ai/jobs/${id}`)).json();
      expect(job.status).toBe("completed");
      expect(job.runs[0].passed).toBe(true);
    }
    await page.reload();
    const results = page.locator(".evaluation-comparison .evaluation-result");
    await expect(results).toHaveCount(2);
    await expect(results.first()).toContainText("1/1 匹配");
    await results.first().getByText("样本 1 · 匹配").click();
    await expect(results.first().getByText("预期字段")).toBeVisible();
    await expect(results.first().getByText("实际输出")).toBeVisible();
  } finally {
    await new Promise<void>((resolve, reject) =>
      server.close((err) => (err ? reject(err) : resolve())),
    );
  }
});
