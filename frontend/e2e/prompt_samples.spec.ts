import { expect, test, type Page } from "@playwright/test";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { csrf, login, mutate, unique } from "./helpers";

async function confirmedSpread(page: Page) {
  const name = unique("prompt-source") + ".pdf";
  const uploaded = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name,
        mimeType: "application/pdf",
        buffer: Buffer.concat([
          await readFile("../tests/fixtures/generated/review-spread.pdf"),
          Buffer.from("\n% run " + Date.now()),
        ]),
      },
    },
  });
  expect(uploaded.ok()).toBeTruthy();
  const { id } = await uploaded.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).status,
      { timeout: 45000 },
    )
    .toBe("ready");
  const ir = await (await page.request.get(`/api/import/${id}/ir`)).json();
  const path = `/v2/import/${id}/review`;
  const review = await (
    await mutate(page, path, "POST", { document_version: ir.document_version })
  ).json();
  const [q, stem, a, next] = ir.blocks;
  const drafts = [
    {
      id: q.id,
      title: unique("Recovery"),
      question_block_ids: [q.id, stem.id],
      answer_block_ids: [a.id],
      answer: a.raw_text,
    },
    {
      id: next.id,
      title: unique("Search"),
      question_block_ids: [next.id],
      answer_block_ids: [],
    },
  ];
  const saved = await (
    await mutate(page, path, "PATCH", {
      expected_draft_revision: review.version,
      drafts,
    })
  ).json();
  await mutate(page, `/import/${id}/confirm`, "POST", {
    expected_draft_revision: saved.version,
    idempotency_key: "sample-" + id,
    items: drafts.map((d) => ({
      draft_id: d.id,
      action: "create_question",
      expected_duplicate_id: null,
    })),
  });
  return { id, name, version: ir.document_version, q, stem, a, next };
}

test("confirmed PDF questions can be sampled privately before comparing cross-page ownership", async ({
  page,
}) => {
  await login(page);
  const { id, name, version, q, stem, a, next } = await confirmedSpread(page);
  const inputs: unknown[] = [];
  const upstream = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = JSON.parse(Buffer.concat(chunks).toString());
    inputs.push(JSON.parse(body.messages.at(-1).content[0].text));
    // A deliberately misplaced answer must affect the score and remain visible in the comparison.
    const result = {
      questions: [
        { question: q.id, answers: [] },
        { question: next.id, answers: [a.id] },
      ],
    };
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "sample-score",
        object: "chat.completion",
        created: 1,
        model: "sample",
        choices: [
          {
            index: 0,
            finish_reason: "stop",
            message: { role: "assistant", content: JSON.stringify(result) },
          },
        ],
      }),
    );
  });
  await new Promise<void>((resolve) =>
    upstream.listen(0, "127.0.0.1", resolve),
  );
  try {
    const address = upstream.address();
    if (!address || typeof address === "string")
      throw new Error("Expected TCP port");
    const provider = "source-score-" + id;
    const req = {
      source: "json",
      text: JSON.stringify({
        providers: [
          {
            id: provider,
            name: provider,
            protocol: "openai_compatible",
            base_url: `http://127.0.0.1:${address.port}/v1`,
            credential_ref: "none",
          },
        ],
        models: [{ id: provider, provider_id: provider, model_id: "sample" }],
      }),
    };
    const preview = await (
      await mutate(page, "/ai/config/preview", "POST", req)
    ).json();
    await mutate(page, "/ai/config/confirm", "POST", {
      ...req,
      preview_hash: preview.preview_hash,
    });
    await page.goto("/workspace/models?studio=prompts");
    await page.getByRole("checkbox", { name: new RegExp(provider) }).check();
    const editor = page.getByLabel("测试样本（JSON 数组）");
    await editor.fill('[{"inputs":{"note":"saved edit"},"expected":{"x":1}}]');
    await page.getByText("从已确认资料取样", { exact: true }).click();
    const picker = page.getByLabel("已确认资料");
    await expect(picker).toContainText(name);
    await picker.selectOption(id + ":" + version);
    await page.getByLabel("起始题").fill("2");
    await page.getByLabel("取样题数").fill("1");
    await page.getByRole("button", { name: "预览原文" }).click();
    const raw = page.getByRole("list", { name: "待取样的原文块" });
    await expect(raw.getByRole("listitem")).toHaveCount(1);
    await expect(raw).toContainText(next.raw_text);
    await page.getByLabel("起始题").fill("1");
    await expect(raw).toHaveCount(0);
    await page.getByLabel("取样题数").fill("2");
    await page.getByRole("button", { name: "预览原文" }).click();
    await expect(raw).toContainText(stem.raw_text);
    await page.getByRole("button", { name: "替换当前样本" }).click();
    await page.getByRole("button", { name: "保留原样" }).click();
    await expect(editor).toHaveValue(/saved edit/);
    await page.getByRole("button", { name: "替换当前样本" }).click();
    await page.getByRole("button", { name: "确认替换" }).click();
    const [sample] = JSON.parse(await editor.inputValue());
    expect(sample.expected.questions).toEqual([
      { question: q.id, answers: [a.id] },
      { question: next.id, answers: [] },
    ]);
    await page.getByText("查看将发送的样本内容", { exact: true }).click();
    const outgoing = page
      .locator("details")
      .filter({ has: page.getByText("查看将发送的样本内容", { exact: true }) });
    await expect(outgoing).toContainText(a.raw_text);
    await expect(outgoing).not.toContainText('"expected"');
    expect(inputs).toEqual([]);
    await page.getByRole("button", { name: "开始评估" }).click();
    const comparison = page.locator(".evaluation-comparison");
    await comparison.getByText("样本 1 · 有差异", { exact: true }).click();
    expect(inputs).toEqual([sample.inputs]);
    const score = comparison.locator(".sample-score");
    await expect(score).toContainText("2 / 2");
    await expect(score).toContainText("0 / 1");
    const diff = score.getByRole("list", { name: "逐题差异" });
    await expect(diff).toContainText("漏收 " + a.id);
    await expect(diff).toContainText("应归入 " + q.id);
    await expect(diff).toContainText(a.raw_text);
    await expect(score).toContainText("无答案保持为空 0 / 1");
    await expect(score.locator("dd")).toHaveText([
      "2 / 2",
      "0 / 1",
      "0",
      "1",
      "1",
      "1",
    ]);
    await expect(
      comparison.getByText("实际输出", { exact: true }),
    ).toBeVisible();
  } finally {
    upstream.closeAllConnections();
    await new Promise<void>((resolve) => upstream.close(() => resolve()));
  }
});
