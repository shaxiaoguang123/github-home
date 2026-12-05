import { test, expect } from "@playwright/test";
import { createServer } from "node:http";
import { login, mutate, unique } from "./helpers";

// Only the vendor boundary is synthetic. Files, model requests, jobs, and storage use the application.
test("one authorization imports a file, audits it, generates only missing answers and protects references", async ({
  page,
  browserName,
}) => {
  const calls: string[] = [];
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const input = JSON.parse(
      JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1).content[0]
        .text,
    );
    let output: unknown;
    if (input.blocks) {
      calls.push("extract");
      const ids = input.blocks.map((b: string[]) => b[0]);
      output = {
        questions: [
          { question: ids[0], answers: [{ start: ids[1], end: ids[1] }] },
          { question: ids[2] },
        ].map((q) => ({
          ...q,
          certainty: "high",
          category_id: null,
          new_category: "数据库",
          tags: ["事务"],
          rationale: "考查事务",
        })),
      };
    } else if (input.candidates) {
      calls.push("audit");
      output = {
        verdicts: input.candidates.map((c: { id: string }) => ({
          id: c.id,
          decision: "accept",
          reason: "原文对应",
        })),
      };
    } else {
      calls.push("answer");
      output = { body_md: "模型生成的独立草稿" };
    }
    res.setHeader("Content-Type", "application/json");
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
            message: { role: "assistant", content: JSON.stringify(output) },
          },
        ],
      }),
    );
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
  const address = server.address();
  if (!address || typeof address === "string")
    throw Error("missing provider port");
  await login(page);
  const original = await (await page.request.get("/api/ai/config")).json();
  const id = "import-" + Date.now(),
    title = unique("事务回滚"),
    missing =
      browserName === "webkit"
        ? "事务隔离级别有哪些"
        : "如何解释数据库中的幻读现象";
  try {
    const request = {
      source: "json",
      conflict: "update",
      text: JSON.stringify({
        providers: [
          {
            id,
            name: id,
            protocol: "openai_compatible",
            base_url: "http://127.0.0.1:" + address.port + "/v1",
            credential_ref: "none",
          },
        ],
        models: [{ id, provider_id: id, model_id: "sample" }],
        roles: { text: id, review: id, answer: id },
      }),
    };
    const preview = await (
      await mutate(page, "/ai/config/preview", "POST", request)
    ).json();
    await mutate(page, "/ai/config/confirm", "POST", {
      ...request,
      preview_hash: preview.preview_hash,
    });
    await page.goto("/workspace/import");
    await page.getByRole("button", { name: /AI 自动整理/ }).click();
    await expect(page.getByLabel("拆题模型")).toContainText(id);
    await page.getByRole("checkbox", { name: /独立复核/ }).check();
    await page.getByRole("checkbox", { name: /只为缺失答案/ }).check();
    page.once("dialog", (d) => d.accept());
    const sent = page.waitForResponse((r) =>
      r.url().includes("/api/v3/imports?"),
    );
    await page.getByLabel("上传资料", { exact: true }).setInputFiles({
      name: "questions.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(title + "\n撤销修改\n" + missing),
    });
    const upload = await (await sent).json();
    await page.goto("/workspace");
    await expect
      .poll(() => calls.join(","), { timeout: 40000 })
      .toBe("extract,audit,answer");
    const path = "/api/import/" + upload.id;
    const result = await (await page.request.get(path)).json();
    expect(result.result_ids).toHaveLength(2);
    const second = result.result_ids[1];
    await expect
      .poll(
        async () =>
          (await (await page.request.get("/api/answers/" + second)).json())
            .entries[0]?.current.body_md,
      )
      .toBe("模型生成的独立草稿");
    await page.goto("/workspace/import/" + upload.id);
    await expect(
      page.getByText("答案草稿已生成 1 份，处理中 0 份。"),
    ).toBeVisible();
    page.once("dialog", (d) => d.accept());
    await page.getByRole("button", { name: "撤回未使用的题目" }).click();
    await expect
      .poll(async () =>
        (await (await page.request.get(path)).json()).result_items.map(
          (r: { id: number }) => r.id,
        ),
      )
      .toEqual([second]);
  } finally {
    await mutate(page, "/ai/config/roles", "PUT", { roles: original.roles });
    server.closeAllConnections();
    server.close();
  }
});

test("category aliases survive reload and find their canonical category", async ({
  page,
}) => {
  await login(page);
  const name = unique("语言"),
    alias = "lang-" + Date.now();
  await page.goto("/workspace/categories");
  await page.getByRole("button", { name: "新建分类", exact: true }).click();
  await page.getByLabel("分类名称", { exact: true }).fill(name);
  await page.getByLabel("分类别名").fill(alias);
  await page.getByRole("button", { name: "保存分类" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.reload();
  await page.getByLabel("搜索分类或标签").fill(alias.toUpperCase());
  await expect(
    page.getByRole("button", { name: "编辑" + name, exact: true }),
  ).toBeVisible();
  await expect(page.locator(".taxonomy-row")).toHaveCount(1);
});
