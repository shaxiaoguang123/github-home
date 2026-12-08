import { showImportExecution } from "./helpers";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { csrf, login, mutate, unique } from "./helpers";

async function registerProvider(page: Page, id: string, port: number) {
  const config = {
    text: JSON.stringify({
      providers: [
        {
          id,
          name: id,
          protocol: "openai_compatible",
          base_url: "http://127.0.0.1:" + port + "/v1",
          credential_ref: "none",
        },
      ],
      models: [{ id, provider_id: id, model_id: "sample" }],
    }),
    source: "json",
  };
  const preview = await (
    await mutate(page, "/ai/config/preview", "POST", config)
  ).json();
  await mutate(page, "/ai/config/confirm", "POST", {
    ...config,
    preview_hash: preview.preview_hash,
  });
  return (await (await page.request.get("/api/ai/config")).json())
    .active_profiles[id] as string;
}

async function checkGroupRecovery(
  page: Page,
  browserName: string,
  info: TestInfo,
  mode: "extract" | "review" | "overlap",
) {
  const review = mode !== "extract";
  const overlapping = mode === "overlap";
  const calls: string[] = [];
  const extractedFrom = new Map<string, number>();
  const failedGroup = mode === "review" ? "review:1" : "extract:1";
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const {
      chunk_id: index,
      source_question_ids: ids,
      candidates,
    } = JSON.parse(
      JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1).content[0]
        .text,
    );
    res.setHeader("Content-Type", "application/json");
    for (const id of ids || []) extractedFrom.set(id, index);
    const key = candidates
      ? "review:" + extractedFrom.get(candidates[0].id)
      : "extract:" + index;
    const fail = key === failedGroup && !calls.includes(key);
    calls.push(key);
    if (fail) {
      res
        .writeHead(502)
        .end(
          JSON.stringify({ error: { message: "Simulated gateway failure" } }),
        );
      return;
    }
    const answer = candidates
      ? {
          verdicts: candidates.map(({ id }: { id: string }) => ({
            id,
            decision: "accept",
            reason: "Complete",
          })),
        }
      : {
          questions: ids.map((question: string) => ({
            question,
            new_category: "Systems",
            certainty: "high",
            rationale: "Authored systems question",
          })),
        };
    res.end(
      JSON.stringify({
        id: "part-e2e",
        object: "chat.completion",
        model: "sample",
        choices: [
          {
            index: 0,
            finish_reason: "stop",
            message: {
              role: "assistant",
              content: JSON.stringify(answer),
            },
          },
        ],
      }),
    );
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const address = server.address();
    if (!address || typeof address === "string")
      throw Error("Missing provider port");
    await page.addInitScript(() =>
      localStorage.setItem("margin-theme", "system"),
    );
    await login(page);
    const model = mode + "-groups-" + browserName;
    const profile = await registerProvider(page, model, address.port);
    await mutate(page, "/v3/ai/providers/" + model + "/scheduling", "PUT", {
      expected_revision: 0,
      limit: 2,
    });
    const reviewNames =
      browserName === "webkit"
        ? [
            "How does graph coloring help register allocation",
            "What does block alignment change",
            "Why are hash seeds process specific",
            "How do monotonic clocks handle leap seconds",
          ]
        : [
            "What makes a socket descriptor reusable",
            "When are string slices backed by a buffer",
            "Why are virtual methods dispatched through a table",
            "What gives a queue backpressure",
          ];
    const names = review
      ? reviewNames.slice(overlapping ? 2 : 0, overlapping ? 4 : 2)
      : browserName === "webkit"
        ? [
            "Why do foreign keys restrict deletes",
            "What makes a late binding resolve",
          ]
        : ["What makes an index sparse", "How can a mutex prevent races"];
    const titles = names.map(
      (title, i) => `###### ${i + 1}. ${unique(`${mode} ${title} ${browserName}`)}?`,
    );
    const body = titles
      .map(
        (title) =>
          title +
          "\n\n<details><summary><b>答案</b></summary>\n<p>\n" +
          "Source explanation. ".repeat(150) +
          "\n</p>\n</details>\n",
      )
      .join("\n---\n");
    const search = new URLSearchParams({
      model,
      profile,
      parallel: "true",
      batch: randomUUID(),
    });
    if (review) {
      search.set("reviewer", model);
      search.set("reviewer_profile", profile);
    }
    const upload = await page.request.post("/api/v3/imports?" + search, {
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: {
        file: {
          name: "authored.md",
          mimeType: "text/markdown",
          buffer: Buffer.from(body),
        },
      },
    });
    expect(upload.ok(), await upload.text()).toBeTruthy();
    const { id } = await upload.json();
    await page.goto("/workspace/import/" + id);
    await expect(
      page.getByText("部分完成 · 1 条已入库 · 1 个分组待恢复", { exact: true }),
    ).toBeVisible();
    await expect(
      page
        .getByRole("list", { name: "导入进度" })
        .getByRole("listitem")
        .filter({ hasText: review ? "独立复核" : "拆题分类" }),
    ).toContainText("1 个分组已交付");
    if (overlapping) {
      const stages = page.getByRole("list", { name: "导入进度" });
      await expect(
        stages.getByRole("listitem").filter({ hasText: "拆题分类" }),
      ).toContainText("1/2 段");
      await expect(
        stages.getByRole("listitem").filter({ hasText: "独立复核" }),
      ).toContainText("等待下一组拆题");
    }
    const initialCalls = [...calls];
    expect([...initialCalls].sort()).toEqual([
      ...titles.map((_, i) => "extract:" + (i + 1)),
      ...(review
        ? overlapping
          ? ["review:2"]
          : ["review:1", "review:2"]
        : []),
    ]);
    const read = async () =>
      (await (await page.request.get("/api/import/" + id)).json()).result_ids;
    const [completed] = await read();
    await page.getByText("本次已入库 1 条", { exact: true }).click();
    await expect(
      page.getByRole("link", { name: titles.at(-1), exact: true }),
    ).toBeVisible();
    for (const [width, height] of [
      [1440, 900],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height });
      for (const theme of ["light", "dark"] as const) {
        await page.emulateMedia({
          colorScheme: theme,
          reducedMotion: "reduce",
        });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await page
          .getByRole("heading", { name: "authored.md", exact: true })
          .scrollIntoViewIfNeeded();
        await expect
          .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
          .toBeLessThanOrEqual(width);
        await page.screenshot({
          path: info.outputPath(`partial-group-${width}-${theme}.png`),
        });
      }
    }
    await page.getByRole("button", { name: "练习本次导入的 1 道题" }).click();
    await expect(page).toHaveURL(/\/workspace\/practice\?session=\d+/);
    await page.goto("/workspace/import/" + id);
    await showImportExecution(page);
    await page.getByRole("button", { name: /展开分片与执行记录/ }).click();
    await page
      .getByRole("navigation", { name: "处理阶段" })
      .getByRole("button", {
        name: mode === "review" ? /独立复核/ : /拆题与归属/,
      })
      .click();
    await page.getByRole("button", { name: /^\d+ · 已中断$/ }).click();
    const sent = page.waitForResponse((res) => res.url().endsWith("/resend"));
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "核对后重发", exact: true }).click();
    expect((await sent).ok()).toBeTruthy();
    await expect.poll(async () => (await read()).length).toBe(titles.length);
    expect((await read()).at(-1)).toBe(completed);
    expect(calls).toEqual([
      ...initialCalls,
      failedGroup,
      ...(overlapping ? ["review:1"] : []),
    ]);
  } finally {
    server.closeAllConnections();
    server.close();
  }
}

test("a completed authored group can be practiced before a failed group is resent", async ({
  page,
  browserName,
}, info) => {
  await checkGroupRecovery(page, browserName, info, "extract");
});

test("an independently reviewed group can be practiced before a failed review is resent", async ({
  page,
  browserName,
}, info) => {
  await checkGroupRecovery(page, browserName, info, "review");
});

test("an authored group reaches independent review while another extraction is interrupted", async ({
  page,
  browserName,
}, info) => {
  await checkGroupRecovery(page, browserName, info, "overlap");
});

test("a corrupt PDF page stays local while later pages and targeted recovery remain available", async ({
  page,
}, info) => {
  await login(page);
  const pdf = await readFile("../tests/fixtures/generated/failed-middle.pdf");
  const response = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "failed-middle.pdf",
        mimeType: "application/pdf",
        buffer: Buffer.concat([
          pdf,
          Buffer.from("\n% " + unique(info.project.name) + "\n"),
        ]),
      },
    },
  });
  expect(response.ok()).toBeTruthy();
  const { id } = await response.json();
  const read = async () => (await page.request.get("/api/import/" + id)).json();
  await expect.poll(async () => (await read()).status).toBe("ready");
  const before = await read();
  expect(before.failed_pages).toEqual([2]);
  expect(before.pages[2].text).toContain("mutex");
  await page.goto("/workspace/import");
  await page.getByText(/^需要处理 · /).click();
  await page.getByText(/^页面识别失败 · /).click();
  await page
    .getByRole("link", { name: new RegExp("文件 #" + id + ".*第 2 页") })
    .click();
  await expect(page).toHaveURL(/ocrPage=2/);
  const detail = page.locator(".import-detail");
  await expect(
    detail.getByText("部分页面待重识别", { exact: true }),
  ).toBeVisible();
  await expect(
    detail.getByText("2/3 页 · 1 页失败", { exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel("原始资料页码")).toHaveValue("1");
  await expect(
    page.getByText("第 2 页识别失败，可从资料详情重试。"),
  ).toBeVisible();
  await expect(page.getByAltText("原始资料第 2 页")).toBeVisible();
  await showImportExecution(page);
    await page.getByRole("button", { name: /展开分片与执行记录/ }).click();
  await expect(
    page.getByRole("link", { name: "第 2 页识别失败" }),
  ).toBeVisible();
  await expect(page.getByText(/页面识别结束.*1 页失败/)).toBeVisible();
  await page.getByRole("button", { name: /收起分片与执行记录/ }).click();
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    for (const theme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(
        page.getByRole("button", { name: "重试失败页", exact: true }),
      ).toBeVisible();
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
        .toBeLessThanOrEqual(width);
      await page.screenshot({
        path: info.outputPath(`partial-ocr-${width}-${theme}.png`),
      });
    }
  }
  await page.getByRole("button", { name: "重试失败页", exact: true }).click();
  await expect
    .poll(async () => {
      const job = await read();
      return (
        job.status === "ready" &&
        job.options.document_version !== before.options.document_version
      );
    })
    .toBe(true);
  const after = await read();
  expect(after.options.retry_count).toBe(1);
  expect(after.failed_pages).toEqual([2]);
  expect(after.pages[0]).toEqual(before.pages[0]);
  expect(after.pages[2]).toEqual(before.pages[2]);
});

async function prepare(page: Page, titles: string[], answer?: string) {
  const upload = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "questions.txt",
        mimeType: "text/plain",
        buffer: Buffer.from((answer ? [...titles, answer] : titles).join("\n")),
      },
    },
  });
  expect(upload.ok()).toBeTruthy();
  const { id } = await upload.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).status,
    )
    .toBe("ready");
  const ir = await (await page.request.get(`/api/import/${id}/ir`)).json();
  const path = `/v2/import/${id}/review`;
  const review = await (
    await mutate(page, path, "POST", { document_version: ir.document_version })
  ).json();
  await mutate(page, path, "PATCH", {
    expected_draft_revision: review.version,
    drafts: titles.map((title, i) => ({
      id: ir.blocks[i].id,
      title,
      question_block_ids: [ir.blocks[i].id],
      answer_block_ids: i === 0 && answer ? [ir.blocks[titles.length].id] : [],
      answer: i === 0 ? (answer ?? "") : "",
    })),
  });
  await page.goto("/workspace/import/" + id);
  await page.getByRole("button", { name: "智能拆题与复核" }).click();
  return id;
}

test("matching visible headings with different anchors require review", async ({ page, browserName }, info) => {
  await login(page);
  const label = unique("GIL " + browserName);
  const oldTitle = `### ${label}? {#first}`;
  const newTitle = `### ${label}? {#second}`;
  const existing = await (await mutate(page, "/content", "POST", {
    kind: "question", title: oldTitle, answer: "Original answer.",
  })).json();
  const jid = await prepare(page, [newTitle]);
  const related = page.getByRole("group", { name: "可能相似的已有题目" });
  await expect(related).toContainText(oldTitle);
  await expect(related.getByRole("radio", { name: `关联 #${existing.id} · ${oldTitle}` })).not.toBeChecked();
  expect((await (await page.request.get(`/api/import/${jid}`)).json()).result_ids).toHaveLength(0);
  expect((await (await page.request.get(`/api/content/${existing.id}`)).json()).answer).toBe("Original answer.");
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height });
    for (const theme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await related.scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath(`anchor-review-${width}-${theme}.png`) });
    }
  }
});

test("different operators remain distinct when confirming a similar question", async ({ page, browserName }) => {
  await login(page);
  const prefix = unique("Compare conditions " + browserName);
  const oldTitle = prefix + " x == 0?";
  const newTitle = prefix + " x != 0?";
  const existing = await (await mutate(page, "/content", "POST", {
    kind: "question", title: oldTitle, answer: "Original condition.",
  })).json();
  const jid = await prepare(page, [newTitle]);
  await expect(page.getByText("可能相似的已有题目")).toBeVisible();
  await expect(page.getByText("关联 #" + existing.id + " · " + oldTitle)).toBeVisible();
  await expect(page.getByLabel("入库方式")).toHaveValue("create_question");
  await page.getByLabel("选择草稿 " + newTitle).check();
  await page.getByRole("button", { name: "确认入库（1）" }).click();
  await page.getByRole("button", { name: "确认处理所选草稿" }).click();
  await expect(page.getByText("这份资料已经整理入库")).toBeVisible();
  const saved = await (await page.request.get("/api/import/" + jid)).json();
  expect(saved.result_ids).toHaveLength(1);
  expect(saved.result_ids[0]).not.toBe(existing.id);
  expect((await (await page.request.get("/api/content/" + existing.id)).json()).answer)
    .toBe("Original condition.");
  expect((await (await page.request.get("/api/content/" + saved.result_ids[0])).json()).title)
    .toBe(newTitle);
});

test("a rephrased question offers a related item without selecting it", async ({ page, browserName }) => {
  await login(page);
  const oldTitle = `Redis 缓存穿透有哪些解决方法 ${browserName}？`;
  const newTitle = `如何应对 Redis 的缓存穿透 ${browserName}？`;
  const existing = await (await mutate(page, "/content", "POST", {
    kind: "question", title: oldTitle, answer: "已有的 Redis 答案。",
  })).json();
  const jid = await prepare(page, [newTitle]);
  const related = page.getByRole("group", { name: "可能相似的已有题目" });
  await expect(related).toContainText(oldTitle);
  await expect(page.getByLabel("入库方式")).toHaveValue("create_question");
  await expect(related.getByRole("radio", { name: `关联 #${existing.id} · ${oldTitle}` })).not.toBeChecked();
  await page.getByLabel("选择草稿 " + newTitle).check();
  await page.getByRole("button", { name: "确认入库（1）" }).click();
  await page.getByRole("button", { name: "确认处理所选草稿" }).click();
  await expect(page.getByText("这份资料已经整理入库")).toBeVisible();
  const saved = await (await page.request.get(`/api/import/${jid}`)).json();
  expect(saved.result_ids).toHaveLength(1);
  expect(saved.result_ids[0]).not.toBe(existing.id);
  expect((await (await page.request.get(`/api/content/${existing.id}`)).json()).answer)
    .toBe("已有的 Redis 答案。");
});

test("overflowing similar questions stay visible and can be searched", async ({ page, browserName }, info) => {
  await page.addInitScript(() => localStorage.setItem("margin-theme", "system"));
  await login(page);
  const prefix = unique("数据库连接等待 " + browserName);
  const title = prefix + " 什么原因？";
  const existing = [];
  for (let i = 0; i < 4; i++) {
    existing.push(await (await mutate(page, "/content", "POST", {
      kind: "question", title: prefix + ` 什么原因？案例 ${i}`, answer: `原答案 ${i}`,
    })).json());
  }
  const jid = await prepare(page, [title]);
  const review = await (await page.request.get(`/api/v2/import/${jid}/review`)).json();
  const draft = review.drafts[0];
  expect(draft.similar_overflow).toBe(true);
  expect(draft.similar_questions).toHaveLength(3);
  const hidden = existing.find((q) => !draft.similar_questions.some((s: { id: number }) => s.id === q.id));
  expect(hidden).toBeTruthy();
  const related = page.getByRole("group", { name: "可能相似的已有题目" });
  await expect(related).toContainText("还有其他相似题未列出");
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height });
    for (const theme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await related.scrollIntoViewIfNeeded();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await page.screenshot({ path: info.outputPath(`similar-overflow-${width}-${theme}.png`) });
    }
  }
  await page.getByLabel("入库方式").selectOption("link_existing");
  await page.getByLabel("按标题查找已有题目").fill(hidden.title);
  const matches = page.getByLabel("匹配题目");
  await expect(matches.locator(`option[value="${hidden.id}"]`)).toHaveCount(1);
  await matches.selectOption(String(hidden.id));
  await page.getByLabel("选择草稿 " + title).check();
  await page.getByRole("button", { name: "确认入库（1）" }).click();
  await page.getByRole("button", { name: "确认处理所选草稿" }).click();
  await expect(page.getByText("这份资料已经整理入库")).toBeVisible();
  expect((await (await page.request.get(`/api/import/${jid}`)).json()).result_ids).toEqual([hidden.id]);
  expect((await (await page.request.get(`/api/content/${hidden.id}`)).json()).answer).toBe(hidden.answer);
});

test("same titles require an explicit decision before linking or creating", async ({ page, browserName }, info) => {
  await page.addInitScript(() => localStorage.setItem("margin-theme", "system"));
  await login(page);
  const title = unique("这个函数为什么会阻塞 " + browserName);
  const existing = await (await mutate(page, "/content", "POST", {
    kind: "question", title, body: "旧题：等待通道读取。", answer: "旧题的参考答案。",
  })).json();
  const jid = await prepare(page, [title], "新题：等待互斥锁。 ");
  await expect(page.getByText(`题库已有同名题 #${existing.id}`, { exact: false })).toBeVisible();
  await expect(page.getByLabel("入库方式")).toHaveValue("unselected");
  await page.getByLabel("选择草稿 " + title).check();
  let confirms = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith(`/api/import/${jid}/confirm`)) confirms++;
  });
  await page.getByRole("button", { name: "确认入库（1）" }).click();
  await expect(page.getByText("请先为同名题选择处理方式")).toBeVisible();
  await expect(page.getByRole("dialog", { name: "确认所选草稿" })).toHaveCount(0);
  expect(confirms).toBe(0);
  for (const [width, height] of [[1440, 900], [390, 844]]) {
    await page.setViewportSize({ width, height });
    for (const theme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.getByLabel("入库方式").scrollIntoViewIfNeeded();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await page.screenshot({ path: info.outputPath(`duplicate-choice-${width}-${theme}.png`) });
    }
  }
  await page.getByLabel("入库方式").selectOption("create_question");
  await page.getByRole("button", { name: "确认入库（1）" }).click();
  await page.getByRole("button", { name: "确认处理所选草稿" }).click();
  await expect(page.getByText("这份资料已经整理入库")).toBeVisible();
  const saved = await (await page.request.get(`/api/import/${jid}`)).json();
  expect(saved.result_ids).toHaveLength(1);
  expect(saved.result_ids[0]).not.toBe(existing.id);
  const old = await (await page.request.get(`/api/content/${existing.id}`)).json();
  expect(old.body).toBe("旧题：等待通道读取。");
  expect(old.answer).toBe("旧题的参考答案。");
  expect(confirms).toBe(1);
});

test("fresh OCR replays the approved cross-page question in a separate review", async ({
  page,
  browserName,
}, info) => {
  const calls: string[] = [];
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const input = JSON.parse(
      JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1).content[0]
        .text,
    );
    let output;
    if (input.candidates) {
      calls.push("review");
      output = {
        verdicts: input.candidates.map(({ id }: { id: string }) => ({
          id,
          decision: "accept",
          reason: "已核对两页的题干和答案",
        })),
      };
    } else {
      calls.push("extract");
      const [head, continuation, answer] = input.primary_block_ids;
      output = {
        questions: [
          {
            question: head,
            title_end: continuation,
            answers: [{ start: answer, end: answer }],
            certainty: "high",
            new_category: "Study tools",
            rationale: "Recover a document",
          },
        ],
      };
    }
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "ocr-replay-e2e",
        object: "chat.completion",
        model: "sample",
        choices: [
          {
            index: 0,
            finish_reason: "stop",
            message: {
              role: "assistant",
              content: JSON.stringify(output),
            },
          },
        ],
      }),
    );
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  let roles: Record<string, string> | undefined;
  try {
    await page.addInitScript(() =>
      localStorage.setItem("margin-theme", "system"),
    );
    await login(page);
    const address = server.address();
    if (!address || typeof address === "string")
      throw Error("Missing provider port");
    const model = "fresh-ocr-" + browserName;
    await registerProvider(page, model, address.port);
    roles = (await (await page.request.get("/api/ai/config")).json()).roles;
    await mutate(page, "/ai/config/roles", "PUT", {
      roles: { ...roles, text: model, review: model },
    });
    const pdf = await readFile("../tests/fixtures/generated/review-spread.pdf");
    const upload = await page.request.post("/api/import", {
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: {
        file: {
          name: "ocr-replay.pdf",
          mimeType: "application/pdf",
          buffer: Buffer.concat([
            pdf,
            Buffer.from("\n% " + unique(browserName) + "\n"),
          ]),
        },
      },
    });
    expect(upload.ok()).toBeTruthy();
    const { id } = await upload.json();
    const read = async (ident: number) =>
      await (await page.request.get("/api/import/" + ident)).json();
    await expect.poll(async () => (await read(id)).status).toBe("ready");
    const before = await read(id);
    const ir = await (
      await page.request.get("/api/import/" + id + "/ir")
    ).json();
    const review = "/v2/import/" + id + "/review";
    const created = await (
      await mutate(page, review, "POST", {
        document_version: ir.document_version,
      })
    ).json();
    const [start, continuation, answer, other] = ir.blocks;
    const title = unique("已核对的跨页题");
    const saved = await (
      await mutate(page, review, "PATCH", {
        expected_draft_revision: created.version,
        ignored_block_ids: [other.id],
        drafts: [
          {
            id: start.id,
            title,
            question_block_ids: [start.id, continuation.id],
            answer_block_ids: [answer.id],
            answer: answer.raw_text,
          },
        ],
      })
    ).json();
    const confirmed = await (
      await mutate(page, "/import/" + id + "/confirm", "POST", {
        expected_draft_revision: saved.version,
        idempotency_key: randomUUID(),
        items: [{ draft_id: start.id, action: "create_question" }],
      })
    ).json();
    const [question] = confirmed.created_question_ids;
    await page.goto(
      "/workspace/import/" + id + "?version=" + ir.document_version,
    );
    const action = page.getByRole("button", {
      name: "重识别并复核",
      exact: true,
    });
    await action.click();
    const dialog = page.getByRole("dialog", { name: "重识别并复核" });
    await expect(dialog).toContainText("重识别第 1 页，复用其余页");
    await expect(dialog).toContainText("发送第 1 至 2 页");
    await expect(dialog).toContainText("关联这段原文的 1 道题");
    for (const viewport of [
      { width: 1440, height: 900 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(viewport);
      for (const colorScheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute(
          "data-theme",
          colorScheme,
        );
        expect(
          await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true);
        await dialog.screenshot({
          path: info.outputPath(
            `ocr-replay-${viewport.width}-${colorScheme}.png`,
          ),
        });
      }
    }
    await page.keyboard.press("Escape");
    await expect(action).toBeFocused();
    expect(calls).toEqual([]);
    await action.click();
    const launch = page.waitForResponse(
      (r) =>
        r.request().method() === "POST" && r.url().endsWith("/page-replay"),
    );
    await dialog.getByRole("button", { name: "新建副本并继续" }).click();
    const receipt = await launch;
    expect(receipt.ok()).toBeTruthy();
    const { import_id: copy } = await receipt.json();
    expect(copy).not.toBe(id);
    await expect(page).toHaveURL(new RegExp("/workspace/import/" + copy + "$"));
    await expect(
      page.getByRole("region", { name: "按页重识别与复核" }),
    ).toContainText("拆题与复核第 1 至 2 页");
    await expect
      .poll(async () => {
        const record = await (
          await page.request.get("/api/v2/import/" + copy + "/review")
        ).json();
        return record.drafts?.[0]?.audit?.reason;
      })
      .toBe("已核对两页的题干和答案");
    expect(calls).toEqual(["extract", "review"]);
    const after = await read(copy);
    expect(after.pages[0].method).toBe("rapidocr-cpu");
    expect(after.pages[1]).toEqual({
      ...before.pages[1],
      preview_url: "/api/import/" + copy + "/pages/2",
    });
    expect(after.result_ids).toEqual([]);
    expect((await read(id)).result_ids).toEqual([question]);
    expect(
      (await (await page.request.get("/api/content/" + question)).json()).title,
    ).toBe(title);
  } finally {
    if (roles) await mutate(page, "/ai/config/roles", "PUT", { roles });
    server.closeAllConnections();
    server.close();
  }
});

test("a truncated result is held until the owner approves smaller question ranges", async ({
  page,
  browserName,
}, info) => {
  const requests: string[][] = [];
  const followup: string[] = [];
  let releaseFormat!: () => void;
  const holdFormat = new Promise<void>((resolve) => { releaseFormat = resolve; });
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const text = JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1)
      .content[0].text;
    const unit = JSON.parse(text);
    const blocks = (unit.blocks || []) as [string, string][];
    let output;
    if (unit.candidates) {
      followup.push("audit");
      if (followup.length === 1) {
        res
          .writeHead(502)
          .end('{"error":{"message":"Test audit interruption"}}');
        return;
      }
      output = {
        verdicts: unit.candidates.map(({ id }: { id: string }) => ({
          id,
          decision: "accept",
          reason: "题干与原文答案相符",
        })),
      };
    } else if (unit.fields) {
      followup.push("format");
      await holdFormat;
      output = { decision: "pass", edits: [], reason: "已核对行内公式" };
    } else {
      requests.push(blocks.map(([, value]) => value));
      output = {
        questions: [
          {
            question: blocks[0][0],
            answers: [{ start: blocks[1][0], end: blocks[1][0] }],
          },
        ],
      };
    }
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "truncate-e2e",
        object: "chat.completion",
        model: "sample",
        choices: [
          {
            index: 0,
            finish_reason: blocks.length === 4 ? "length" : "stop",
            message: {
              role: "assistant",
              content: JSON.stringify(output),
            },
          },
        ],
      }),
    );
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  let priorRoles: Record<string, string> | undefined;
  try {
    const address = server.address();
    if (!address || typeof address === "string")
      throw Error("Missing provider port");
    await page.addInitScript(() =>
      localStorage.setItem("margin-theme", "system"),
    );
    await login(page);
    const provider = "resize-" + browserName;
    await registerProvider(page, provider, address.port);
    priorRoles = (await (await page.request.get("/api/ai/config")).json())
      .roles;
    await mutate(page, "/ai/config/roles", "PUT", {
      roles: { ...priorRoles, review: provider },
    });
    await mutate(page, "/v3/ai/providers/" + provider + "/scheduling", "PUT", {
      limit: 2,
      expected_revision: 0,
    });
    const lines = [
      "1. How does paging work (" + browserName + ")?",
      "Maps addresses into frames using $p + o$.",
      "2. What does a mutex protect (" + browserName + ")?",
      "A critical section.",
    ];
    const upload = await page.request.post("/api/import", {
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: {
        file: {
          name: "recovery.md",
          mimeType: "text/markdown",
          buffer: Buffer.from(lines.join("\n")),
        },
      },
    });
    expect(upload.ok()).toBeTruthy();
    const { id } = await upload.json();
    const record = async () =>
      await (await page.request.get("/api/import/" + id)).json();
    await expect.poll(async () => (await record()).status).toBe("ready");
    await mutate(page, "/v2/import/" + id + "/analyze", "POST", {
      model_id: provider,
    });
    await page.setViewportSize(
      browserName === "webkit"
        ? { width: 390, height: 844 }
        : { width: 1440, height: 900 },
    );
    await page.emulateMedia({
      colorScheme: browserName === "webkit" ? "dark" : "light",
      reducedMotion: "reduce",
    });
    await page.goto("/workspace/import/" + id);
    await showImportExecution(page);
    await page.getByRole("button", { name: /展开分片与执行记录/ }).click();
    await page
      .getByRole("navigation", { name: "处理阶段" })
      .getByRole("button", { name: /拆题与归属/ })
      .click();
    const recovery = page.getByRole("region", { name: "缩小原文范围" });
    await expect(recovery.getByRole("listitem")).toHaveCount(2);
    expect((await record()).result_ids).toEqual([]);
    expect(requests).toEqual([lines]);
    expect(
      await recovery.evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBeTruthy();
    await recovery.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("smaller-ranges.png") });
    page.once("dialog", (dialog) => dialog.accept());
    const resumed = page.waitForResponse((r) => r.url().endsWith("/split"));
    await recovery.getByRole("button", { name: "拆成两段继续" }).click();
    expect((await resumed).ok()).toBeTruthy();
    await expect
      .poll(async () => {
        const review = await (
          await page.request.get("/api/v2/import/" + id + "/review")
        ).json();
        return review.drafts?.map((d: { title: string; answer: string }) => [
          d.title,
          d.answer,
        ]);
      })
      .toEqual([lines.slice(0, 2), lines.slice(2)]);
    expect(requests).toEqual([lines, lines.slice(0, 2), lines.slice(2)]);

    const path = "/v2/import/" + id + "/review";
    const before = await (await page.request.get("/api" + path)).json();
    const [left, right] = before.drafts;
    const ownerText = "复核时补充的解释";
    await mutate(page, path, "PATCH", {
      expected_draft_revision: before.version,
      drafts: [left, right].map((row, i) => ({
        id: row.id,
        title: row.title,
        question_block_ids: row.question_block_ids,
        answer_block_ids:
          i === 0 ? [...left.answer_block_ids, ...right.answer_block_ids] : [],
        answer: i === 0 ? ownerText : "",
      })),
    });
    await page.reload();
    await showImportExecution(page);
    await page.getByRole("button", { name: /展开分片与执行记录/ }).click();
    await page
      .getByRole("navigation", { name: "处理阶段" })
      .getByRole("button", { name: /拆题与归属/ })
      .click();
    await expect(page.getByText(/题干与答案涉及第 1 至 2 段/)).toBeVisible();
    const replayPanel = page.getByRole("region", { name: "重跑原文分片" });
    const chain = replayPanel.getByRole("button", { name: "重拆并复核" });
    for (const viewport of [
      { width: 1440, height: 900 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(viewport);
      for (const colorScheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute(
          "data-theme",
          colorScheme,
        );
        await chain.scrollIntoViewIfNeeded();
        expect(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        ).toBe(true);
        await replayPanel.screenshot({
          path: info.outputPath(
            `replay-chain-${viewport.width}-${colorScheme}.png`,
          ),
        });
      }
    }
    let grant = "";
    page.once("dialog", async (dialog) => {
      grant = dialog.message();
      await dialog.accept();
    });
    const replayed = page.waitForResponse((r) => r.url().endsWith("/replay"));
    await chain.click();
    const copy = (await (await replayed).json()).import_id;
    expect(copy).not.toBe(id);
    expect(grant).toContain("预计 2 次拆题调用");
    expect(grant).toContain("独立复核");
    expect(grant).toContain("由你确认入库");
    await expect(page).toHaveURL(new RegExp("/workspace/import/" + copy + "$"));
    await showImportExecution(page);
    await page.getByRole("button", { name: /展开分片与执行记录/ }).click();
    const phases = page.getByRole("navigation", { name: "处理阶段" });
    await phases.getByRole("button", { name: /独立复核/ }).click();
    await expect(
      page.getByText("上次请求可能已计费，需确认后才能重发"),
    ).toBeVisible();
    await page.locator(".trace-grid").screenshot({
      path: info.outputPath("replay-chain-audit-interrupted.png"),
    });
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "核对后重发", exact: true }).click();
    await phases.getByRole("button", { name: /格式审查/ }).click();
    await expect(page.getByText("第 1 段", { exact: true })).toBeVisible();
    await expect.poll(() => followup).toEqual(["audit", "audit", "format"]);
    await page.getByRole("button", { name: "暂停文件", exact: true }).click();
    await expect(page.locator(".intake-status")).toHaveText("暂停派发 · 已开始的模型任务仍在处理");
    const formatStage = page.getByLabel("导入进度").getByRole("listitem").filter({ hasText: "格式审查" });
    await expect(formatStage).toHaveAttribute("aria-current", "step");
    await expect(formatStage).toContainText("1 处理中");
    await page.locator(".intake-status").scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("paused-format.png") });
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "继续文件安全部分" }).click();
    releaseFormat();
    await expect
      .poll(async () => {
        const detail = await (
          await page.request.get("/api/import/" + copy)
        ).json();
        expect(detail.result_ids).toEqual([]);
        return detail.extraction?.formatting;
      })
      .toBe(0);
    const copied = await (
      await page.request.get(`/api/v2/import/${copy}/review`)
    ).json();
    expect(
      copied.drafts.map(
        (row: { audit: { reason: string } }) => row.audit.reason,
      ),
    ).toEqual(["题干与原文答案相符", "题干与原文答案相符"]);
    expect(requests).toEqual([
      lines,
      lines.slice(0, 2),
      lines.slice(2),
      lines.slice(0, 2),
      lines.slice(2),
    ]);
    expect(
      (await (await page.request.get("/api" + path)).json()).drafts[0].answer,
    ).toBe(ownerText);
  } finally {
    releaseFormat();
    if (priorRoles)
      await mutate(page, "/ai/config/roles", "PUT", { roles: priorRoles });
    server.closeAllConnections();
    server.close();
  }
});

test("open the exact failed extraction segment and replay only its source", async ({
  page,
  browserName,
}, info) => {
  const requests: number[] = [];
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const text = JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1)
      .content[0].text;
    const input = JSON.parse(text);
    requests.push(input.chunk_id);
    const invalid =
      input.chunk_id === 1 && requests.filter((id) => id === 1).length <= 2;
    const [question, answer] = input.primary_block_ids || [];
    const output = invalid
      ? { questions: [{ question: "p999-b999" }] }
      : {
          questions: [{ question, answers: [{ start: answer, end: answer }] }],
        };
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "review-e2e",
        object: "chat.completion",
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
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const address = server.address();
    if (!address || typeof address === "string")
      throw Error("Missing provider port");
    await login(page);
    const provider = "retained-" + browserName;
    const config = {
      source: "json",
      text: JSON.stringify({
        providers: [
          {
            id: provider,
            name: provider,
            protocol: "openai_compatible",
            base_url: "http://127.0.0.1:" + address.port + "/v1",
            credential_ref: "none",
          },
        ],
        models: [{ id: provider, provider_id: provider, model_id: "sample" }],
      }),
    };
    const preview = await (
      await mutate(page, "/ai/config/preview", "POST", config)
    ).json();
    await mutate(page, "/ai/config/confirm", "POST", {
      ...config,
      preview_hash: preview.preview_hash,
    });
    const titles = [
      "1. What does a cache hold (" + browserName + ")?",
      "2. Why use a stable sort (" + browserName + ")?",
    ];
    const upload = await page.request.post("/api/import", {
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: {
        file: {
          name: "retained-source.md",
          mimeType: "text/markdown",
          buffer: Buffer.from(
            [
              titles[0],
              "Indexed cache entries. ".repeat(125).trim(),
              titles[1],
              "Keep the initial order of items with equal keys.",
            ].join("\n"),
          ),
        },
      },
    });
    expect(upload.ok()).toBeTruthy();
    const { id } = await upload.json();
    await expect
      .poll(
        async () =>
          (await (await page.request.get("/api/import/" + id)).json()).status,
      )
      .toBe("ready");
    const { job_id: job } = await (
      await mutate(page, "/v2/import/" + id + "/analyze", "POST", {
        model_id: provider,
        parallel: true,
      })
    ).json();
    const review = async () =>
      await (await page.request.get("/api/v2/import/" + id + "/review")).json();
    await expect.poll(async () => (await review()).unassigned?.length).toBe(2);
    const initial = await review();
    expect(initial.drafts.map((d: { title: string }) => d.title)).toEqual([
      titles[1],
    ]);
    expect(requests.filter((part) => part === 1)).toHaveLength(2);
    expect(requests.filter((part) => part === 2)).toHaveLength(1);

    await page.setViewportSize(
      browserName === "webkit"
        ? { width: 360, height: 800 }
        : { width: 1440, height: 900 },
    );
    await page.emulateMedia({
      colorScheme: browserName === "webkit" ? "dark" : "light",
      reducedMotion: "reduce",
    });
    await page.goto("/workspace/import");
    const issues = page.locator(".intake-issues");
    await issues.locator(":scope > summary").click();
    await issues
      .locator("summary")
      .filter({ hasText: "返回结果未通过校验" })
      .click();
    const target = issues.locator(
      `a[href="/workspace/import/${id}?task=${job}&unit=1"]`,
    );
    await target.focus();
    await page.keyboard.press("Enter");
    await expect(
      page.getByRole("button", { name: "第 1 段，2 块原文待处理" }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      page.getByRole("button", { name: "第 2 段，已保存" }),
    ).toBeVisible();
    const panel = page.locator(".trace-unit");
    await expect(
      panel.getByRole("status").filter({ hasText: "返回结果未通过校验" }),
    ).toBeVisible();
    await panel.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("retained-source.png") });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);

    page.once("dialog", (d) => d.accept());
    const replayed = page.waitForResponse((r) => r.url().endsWith("/0/replay"));
    await panel.getByRole("button", { name: "仅重拆此段" }).click();
    expect((await replayed).ok()).toBeTruthy();
    await expect.poll(async () => (await review()).unassigned?.length).toBe(0);
    await expect(
      panel.getByRole("status").filter({ hasText: "本段原文已归属" }),
    ).toBeVisible();
    expect(
      (await review()).drafts.map((d: { title: string }) => d.title),
    ).toEqual(titles);
    expect((await review()).drafts[1].answer).toBe(initial.drafts[0].answer);
    expect(requests.filter((part) => part === 1)).toHaveLength(3);
    expect(requests.filter((part) => part === 2)).toHaveLength(1);
  } finally {
    server.closeAllConnections();
    server.close();
  }
});

test("replays just one completed candidate review and resumes it from a second browser session", async ({
  page,
  browser,
  baseURL,
  browserName,
}, info) => {
  const requests: { id: string; saved: { title: string } }[][] = [];
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const content = JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1)
      .content[0].text;
    const { candidates } = JSON.parse(content);
    requests.push(candidates);
    res.setHeader("Content-Type", "application/json");
    if (requests.length === 2) {
      res
        .writeHead(502)
        .end(
          JSON.stringify({ error: { message: "Test gateway interruption" } }),
        );
      return;
    }
    res.end(
      JSON.stringify({
        id: "candidate-e2e",
        object: "chat.completion",
        model: "sample",
        choices: [
          {
            index: 0,
            finish_reason: "stop",
            message: {
              role: "assistant",
              content: JSON.stringify({
                verdicts: candidates.map(({ id }: { id: string }) => ({
                  id,
                  decision: requests.length === 1 ? "review" : "accept",
                  reason:
                    requests.length === 1 ? "请核对原文范围" : "题面与来源一致",
                })),
              }),
            },
          },
        ],
      }),
    );
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string")
    throw Error("Missing provider port");
  await page.addInitScript(() =>
    localStorage.setItem("margin-theme", "system"),
  );
  await login(page);
  const provider = "single-audit-" + browserName;
  await registerProvider(page, provider, address.port);
  await mutate(page, "/v3/ai/providers/" + provider + "/scheduling", "PUT", {
    limit: 2,
    expected_revision: 0,
  });
  const config = await (await page.request.get("/api/ai/config")).json();
  await mutate(page, "/ai/config/roles", "PUT", {
    roles: { ...config.roles, review: provider },
  });
  try {
    const title = unique("要复核的题");
    const otherTitle = unique("相邻题");
    const id = await prepare(page, [title, otherTitle]);
    const url = `/api/v2/import/${id}/review`;
    const before = await (await page.request.get(url)).json();
    const [target, neighbor] = before.drafts;
    const panel = page.getByRole("region", { name: "单题独立复核" });
    page.once("dialog", (d) => d.accept());
    await panel.getByRole("button", { name: "仅独立复核本题" }).click();
    await expect(panel).toContainText("请核对原文范围");
    await page.setViewportSize({ width: 1440, height: 900 });
    await panel.scrollIntoViewIfNeeded();
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute(
        "data-theme",
        colorScheme,
      );
      await page.screenshot({
        path: info.outputPath("candidate-audit-1440-" + colorScheme + ".png"),
      });
    }

    page.once("dialog", (d) => d.accept());
    await panel.getByRole("button", { name: "重新独立复核本题" }).click();
    await expect(panel).toContainText("请求可能已计费");
    const mobile = await browser.newContext({
      baseURL,
      viewport: { width: 390, height: 844 },
      hasTouch: true,
      colorScheme: "dark",
      reducedMotion: "reduce",
      storageState: await page.context().storageState(),
    });
    try {
      await mobile.addInitScript(() =>
        localStorage.setItem("margin-theme", "system"),
      );
      const phone = await mobile.newPage();
      await phone.goto(`/workspace/import/${id}?candidate=${target.id}`);
      const phonePanel = phone.getByRole("region", { name: "单题独立复核" });
      await expect(phonePanel).toContainText("请求可能已计费");
      await phonePanel.scrollIntoViewIfNeeded();
      for (const colorScheme of ["light", "dark"] as const) {
        await phone.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await expect(phone.locator("html")).toHaveAttribute(
          "data-theme",
          colorScheme,
        );
        await phone.screenshot({
          path: info.outputPath("candidate-audit-390-" + colorScheme + ".png"),
        });
      }
      phone.once("dialog", (d) => d.accept());
      await phonePanel.getByRole("button", { name: "核对后重发复核" }).tap();
      await expect(phonePanel).toContainText("题面与来源一致");
      await phonePanel.getByText("以往复核 · 1 次", { exact: true }).tap();
      await expect(phonePanel).toContainText("请核对原文范围");
      await phonePanel.getByRole("button", { name: "采用复核意见" }).tap();
      await expect(phonePanel).toContainText("复核意见已采用");
    } finally {
      await mobile.close();
    }

    expect(
      requests.map((group) => group.map((d) => [d.id, d.saved.title])),
    ).toEqual(Array.from({ length: 3 }, () => [[target.id, title]]));
    const after = await (await page.request.get(url)).json();
    expect(after.drafts).toEqual([
      expect.objectContaining({
        id: target.id,
        title,
        question_block_ids: target.question_block_ids,
        audit: expect.objectContaining({ decision: "accept" }),
      }),
      neighbor,
    ]);
    expect(
      (await (await page.request.get("/api/import/" + id)).json()).result_ids,
    ).toEqual([]);
  } finally {
    await mutate(page, "/ai/config/roles", "PUT", { roles: config.roles });
    server.closeAllConnections();
    server.close();
  }
});

test("rechecks one confirmed source against its current answer revision", async ({
  page,
  browser,
  browserName,
  baseURL,
}, info) => {
  const sent: { saved: { answer: string }; blocks: [string, string][] }[][] =
    [];
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const content = JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1)
      .content[0].text;
    const { candidates } = JSON.parse(content);
    sent.push(candidates);
    res.setHeader("Content-Type", "application/json");
    if (sent.length === 2) {
      res
        .writeHead(502)
        .end(
          JSON.stringify({ error: { message: "Test gateway interruption" } }),
        );
      return;
    }
    res.end(
      JSON.stringify({
        id: "confirmed-source-e2e",
        object: "chat.completion",
        model: "sample",
        choices: [
          {
            index: 0,
            finish_reason: "stop",
            message: {
              role: "assistant",
              content: JSON.stringify({
                verdicts: candidates.map(({ id }: { id: string }) => ({
                  id,
                  decision: "accept",
                  reason:
                    sent.length === 1
                      ? "已核对第一版来源答案"
                      : "已核对当前来源答案",
                })),
              }),
            },
          },
        ],
      }),
    );
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string")
    throw Error("Missing provider port");
  await page.addInitScript(() =>
    localStorage.setItem("margin-theme", "system"),
  );
  await login(page);
  const model = "confirmed-audit-" + browserName;
  await registerProvider(page, model, address.port);
  await mutate(page, "/v3/ai/providers/" + model + "/scheduling", "PUT", {
    limit: 2,
    expected_revision: 0,
  });
  const config = await (await page.request.get("/api/ai/config")).json();
  await mutate(page, "/ai/config/roles", "PUT", {
    roles: { ...config.roles, review: model },
  });
  try {
    const title = unique("复核已入库题");
    const source = "原文答案使用环形索引。";
    const revised = "使用固定容量的环形索引并进行取模。";
    const alternative = "这条来源讨论另一种接口。";
    const secret = "私人练习表达，供自己复习。";
    const jid = await prepare(page, [title], source);
    const review = await (
      await page.request.get(`/api/v2/import/${jid}/review`)
    ).json();
    const saved = await (
      await mutate(page, `/import/${jid}/confirm`, "POST", {
        expected_draft_revision: review.version,
        idempotency_key: randomUUID(),
        items: [
          {
            draft_id: review.drafts[0].id,
            action: "create_question",
            expected_duplicate_id: null,
          },
        ],
      })
    ).json();
    const [qid] = saved.created_question_ids;
    const other = await prepare(page, [title], alternative);
    const otherReview = await (
      await page.request.get(`/api/v2/import/${other}/review`)
    ).json();
    await mutate(page, `/import/${other}/confirm`, "POST", {
      expected_draft_revision: otherReview.version,
      idempotency_key: randomUUID(),
      items: [
        {
          draft_id: otherReview.drafts[0].id,
          action: "append_source_answer",
          target_question_id: qid,
          expected_duplicate_id: qid,
        },
      ],
    });
    await mutate(page, `/v3/answers/${qid}`, "POST", {
      kind: "personal",
      label: "个人答案",
      body_md: secret,
    });

    async function openSelectedSource(
      tab: Page,
      url = `/workspace/questions/${qid}`,
    ) {
      await tab.goto(url);
      await tab.getByText("题目来源", { exact: true }).click();
      const row = tab.locator(".question-source-entry").filter({
        has: tab
          .locator('a[href*="/workspace/import/' + jid + '?"]')
          .filter({ hasText: "答案原文" }),
      });
      await expect(row).toContainText(/来源 #\d+/);
      await row.getByRole("button", { name: "复核这条来源" }).click();
      return row.getByRole("region", { name: "已入库来源复核" });
    }
    const desktop = await openSelectedSource(page);
    await expect(desktop).toContainText(/来源答案 #\d+ v1/);
    page.once("dialog", (d) => d.accept());
    await desktop.getByRole("button", { name: "开始复核此来源" }).click();
    await expect(desktop).toContainText("已核对第一版来源答案");
    await page.setViewportSize({ width: 1440, height: 900 });
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute(
        "data-theme",
        colorScheme,
      );
      await desktop.scrollIntoViewIfNeeded();
      await page.screenshot({
        path: info.outputPath(`recorded-source-1440-${colorScheme}.png`),
      });
    }

    const library = await (
      await page.request.get(`/api/answers/${qid}`)
    ).json();
    const entry = library.entries.find(
      (e: { current: { body_md: string } }) => e.current.body_md === source,
    );
    await mutate(
      page,
      `/answers/${qid}/entries/${entry.id}/revisions`,
      "POST",
      {
        expected_revision: 1,
        body_md: revised,
      },
    );
    const phone = await browser.newContext({
      baseURL,
      viewport: { width: 390, height: 844 },
      hasTouch: true,
      reducedMotion: "reduce",
      storageState: await page.context().storageState(),
    });
    try {
      await phone.addInitScript(() =>
        localStorage.setItem("margin-theme", "system"),
      );
      const tab = await phone.newPage();
      const panel = await openSelectedSource(tab);
      await expect(panel).toContainText("此次结果留档");
      await expect(panel).toContainText(/当前 · 题目 v\d+ · 来源答案 #\d+ v2/);
      await expect(panel).toContainText(
        /该次复核 · 题目 v\d+ · 来源答案 #\d+ v1/,
      );
      tab.once("dialog", (d) => d.accept());
      await panel.getByRole("button", { name: "重新复核此来源" }).tap();
      await expect(panel).toContainText("请求可能已计费");
      tab.once("dialog", (d) => d.accept());
      await panel.getByRole("button", { name: "核对后重发复核" }).tap();
      await expect(panel).toContainText("已核对当前来源答案");
      for (const colorScheme of ["light", "dark"] as const) {
        await tab.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await expect(tab.locator("html")).toHaveAttribute(
          "data-theme",
          colorScheme,
        );
        await panel.scrollIntoViewIfNeeded();
        await tab.screenshot({
          path: info.outputPath(`recorded-source-390-${colorScheme}.png`),
        });
      }
      await panel.getByText("以往复核 · 1 次", { exact: true }).tap();
      await expect(panel).toContainText("已核对第一版来源答案");
    } finally {
      await phone.close();
    }

    expect(sent.map((r) => r.map((q) => q.saved.answer))).toEqual([
      [source],
      [revised],
      [revised],
    ]);
    expect(JSON.stringify(sent)).not.toContain(alternative);
    expect(JSON.stringify(sent)).not.toContain(secret);
    const drawer = await openSelectedSource(
      page,
      `/workspace/content/question?item=${qid}`,
    );
    await expect(drawer).toContainText("已核对当前来源答案");
    const finalAnswers = await (
      await page.request.get(`/api/answers/${qid}`)
    ).json();
    expect(
      finalAnswers.entries
        .map((e: { current: { body_md: string } }) => e.current.body_md)
        .sort(),
    ).toEqual([revised, alternative, secret].sort());
  } finally {
    await mutate(page, "/ai/config/roles", "PUT", { roles: config.roles });
    server.closeAllConnections();
    server.close();
  }
});

test("recheck matches before committing and reparse a partially confirmed document separately", async ({
  page,
}, info) => {
  await login(page);
  const title = unique("求解约束");
  const full = title + "，输入范围 n ≤ 20，内存限制 16 MB。";
  const other = await prepare(page, [title]);
  await page.getByLabel("选择草稿 " + title).check();
  const first = await page.context().newPage();
  const sourceAnswer = "逐个枚举状态，计算最小值。";
  const original = await prepare(first, [full, unique("下一题")], sourceAnswer);
  await first.getByLabel("题目", { exact: true }).fill(title);
  await first.getByLabel("选择草稿 " + title).check();
  await first.getByRole("button", { name: "确认入库（1）" }).click();
  await first.getByRole("button", { name: "确认处理所选草稿" }).click();
  const fork = first.getByRole("button", { name: "新建识别任务" });
  await expect(fork).toBeVisible();
  const originalData = await (
    await first.request.get("/api/import/" + original)
  ).json();
  const [qid] = originalData.result_ids;
  expect(
    (await (await first.request.get("/api/content/" + qid)).json()).body,
  ).toBe(full);
  await fork.click();
  await first
    .getByRole("link", { name: `查看原任务 #${original} 的校对与入库记录` })
    .click();
  await expect(first).toHaveURL(
    new RegExp("/workspace/import/" + original + "$"),
  );
  await expect(
    first.getByRole("link", { name: "打开新识别任务" }),
  ).toBeVisible();
  await first.close();

  const confirm = page.getByRole("button", { name: "确认处理所选草稿" });
  await page.getByRole("button", { name: "确认入库（1）" }).click();
  const conflict = page.waitForResponse((r) =>
    r.url().endsWith(`/api/import/${other}/confirm`),
  );
  await confirm.click();
  expect((await conflict).status()).toBe(409);
  await expect(
    page.getByText(`题库已有同名题 #${qid}`, { exact: false }),
  ).toBeVisible();
  const compare = page.getByRole("button", { name: "对照题目条件" });
  await compare.click();
  const comparison = page.getByRole("dialog", { name: "对照题目" });
  await expect(
    comparison.getByRole("region", { name: "导入候选题" }),
  ).toContainText(title);
  const existing = comparison.getByRole("region", { name: "题库已有题" });
  await expect(existing).toContainText("内存限制 16 MB");
  await expect(existing).toContainText(sourceAnswer);
  await existing.getByText("题目来源", { exact: true }).click();
  await expect(existing.getByRole("link", { name: "题干原文" })).toBeVisible();
  for (const [width, height, colorScheme] of [
    [1440, 900, "light"],
    [390, 844, "dark"],
  ] as const) {
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await expect(comparison).toBeVisible();
    expect(
      await comparison.evaluate((e) => e.scrollWidth <= e.clientWidth),
    ).toBeTruthy();
    await page.screenshot({
      path: info.outputPath("question-comparison-" + width + ".png"),
    });
  }
  await page.keyboard.press("Escape");
  await expect(comparison).not.toBeVisible();
  await expect(compare).toBeFocused();
  await expect(page.getByLabel("入库方式")).toHaveValue("unselected");
  await page.getByLabel("入库方式").selectOption("link_existing");
  await page.getByRole("button", { name: "确认入库（1）" }).click();
  await confirm.click();
  await expect(page.getByText("这份资料已经整理入库")).toBeVisible();
  const sources = await (
    await page.request.get(`/api/answers/${qid}/document-sources`)
  ).json();
  expect(
    sources.items.map((s: { document_id: number }) => s.document_id),
  ).toEqual([other, original]);
});

test("replay one completed review group and compare opinions against current versions", async ({
  page,
  browserName,
}, info) => {
  const [first, second] =
    browserName === "webkit"
      ? [
          [
            "How do sparse files store holes?",
            "Reads from unallocated regions return zeros.",
          ],
          [
            "What makes a monotonic clock useful for timing?",
            "It can measure intervals without wall-clock changes.",
          ],
        ]
      : [
          [
            "When can a process reap a child with waitpid?",
            "It can collect an exited child's status and release the remaining kernel record.",
          ],
          [
            "Why does a circular buffer sometimes leave a slot unused?",
            "The empty slot distinguishes full storage from an empty buffer.",
          ],
        ];
  const [firstTitle, firstAnswer] = first;
  const [secondTitle, secondAnswer] = second;
  const storedAnswer = "A: " + firstAnswer;
  const draftAnswer = "A: " + secondAnswer;
  const revisedAnswer = "Do not overwrite this owner revision.";
  const calls: string[] = [];
  const received: { kind: string; saved: { title: string; answer: string } }[] =
    [];
  let release!: () => void;
  const hold = new Promise<void>((done) => {
    release = done;
  });
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const parts = JSON.parse(Buffer.concat(chunks).toString()).messages.at(
      -1,
    ).content;
    const input = JSON.parse(
      parts.find((part: { type: string }) => part.type === "text").text,
    );
    let output: unknown;
    if (input.candidates) {
      const replay = input.candidates.some(
        (item: { saved?: object }) => item.saved,
      );
      calls.push(replay ? "replay" : "review");
      if (replay) {
        received.push(...input.candidates);
        await hold;
      }
      output = {
        verdicts: input.candidates.map(
          (item: { id: string }, index: number) => ({
            id: item.id,
            decision: replay || index === 0 ? "accept" : "review",
            reason: replay ? "本次模型意见" : "初次复核意见",
          }),
        ),
      };
    } else {
      calls.push("extract");
      const [q1, a1, q2, a2] = input.blocks.map(([id]: [string]) => id);
      output = {
        questions: [
          [q1, a1],
          [q2, a2],
        ].map(([question, answer]) => ({
          question,
          answers: [{ start: answer, end: answer }],
          new_category: "Operating Systems",
          certainty: "high",
          rationale: "Matches the explicitly labelled source",
        })),
      };
    }
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "replay-review",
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
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  let roles: Record<string, string> | undefined;
  try {
    const address = server.address();
    if (!address || typeof address === "string")
      throw Error("Missing provider port");
    await page.addInitScript(() =>
      localStorage.setItem("margin-theme", "system"),
    );
    await login(page);
    const model = "replay-audit-" + browserName;
    const profile = await registerProvider(page, model, address.port);
    roles = (await (await page.request.get("/api/ai/config")).json()).roles;
    await mutate(page, "/ai/config/roles", "PUT", {
      roles: { ...roles, review: model },
    });
    const search = new URLSearchParams({
      batch: randomUUID(),
      model,
      profile,
      reviewer: model,
      reviewer_profile: profile,
    });
    const uploaded = await page.request.post("/api/v3/imports?" + search, {
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: {
        file: {
          name: "review-history.md",
          mimeType: "text/markdown",
          buffer: Buffer.from(
            `1. ${firstTitle}\n\n${storedAnswer}\n\n2. ${secondTitle}\n\n${draftAnswer}\n`,
          ),
        },
      },
    });
    expect(uploaded.ok()).toBeTruthy();
    const { id } = await uploaded.json();
    const detail = async () =>
      (await page.request.get("/api/import/" + id)).json();
    const reviewPath = "/api/v2/import/" + id + "/review";
    const review = async () => (await page.request.get(reviewPath)).json();
    await expect
      .poll(async () => (await detail()).result_ids, { timeout: 30000 })
      .toHaveLength(1);
    const before = await detail();
    const [question] = before.result_ids;
    const saved = await review();
    expect(saved.drafts).toHaveLength(1);
    const stages = await (
      await page.request.get("/api/v3/imports/" + id + "/stages")
    ).json();
    const original = stages.jobs.find(
      (job: { kind: string }) => job.kind === "import_audit",
    ).id;
    const record = "/workspace/import/" + id;
    await page.goto(record + "?task=" + original + "&unit=1");
    await showImportExecution(page);
    const trigger = page.getByRole("button", { name: "仅重跑此段复核" });
    const dialog = page.getByRole("dialog", { name: "重跑独立复核" });
    await trigger.click();
    await expect(dialog).toContainText("2 道题");
    await expect(dialog).toContainText(
      "http://127.0.0.1:" + address.port + "/v1",
    );
    await expect(dialog).toContainText("已入库");
    await expect(dialog).toContainText("校对稿");
    await page.keyboard.press("Escape");
    await expect(trigger).toBeFocused();
    await trigger.click();

    async function capture(surface: typeof dialog, name: string) {
      for (const [width, height] of [
        [1440, 900],
        [390, 844],
      ]) {
        for (const colorScheme of ["light", "dark"] as const) {
          await page.setViewportSize({ width, height });
          await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
          await expect(page.locator("html")).toHaveAttribute(
            "data-theme",
            colorScheme,
          );
          await surface.scrollIntoViewIfNeeded();
          expect(
            await surface.evaluate((el) => el.scrollWidth <= el.clientWidth),
          ).toBe(true);
          await page.screenshot({
            path: info.outputPath(
              name + "-" + width + "-" + colorScheme + ".png",
            ),
          });
        }
      }
    }
    await capture(dialog, "replay-approval");
    const queued = page.waitForResponse(
      (r) =>
        r.request().method() === "POST" && r.url().endsWith("/audit-replay"),
    );
    await dialog.getByRole("button", { name: "确认重跑复核" }).click();
    expect((await queued).ok()).toBeTruthy();
    const { job_id } = await (await queued).json();
    await expect(page).toHaveURL(record + "?task=" + job_id + "&unit=1");
    await expect.poll(() => calls).toEqual(["extract", "review", "replay"]);
    expect(received.map((item) => [item.kind, item.saved.answer])).toEqual([
      ["stored", storedAnswer],
      ["draft", draftAnswer],
    ]);
    const answers = "/answers/" + question;
    const entry = (await (await page.request.get("/api" + answers)).json())
      .entries[0];
    await mutate(
      page,
      answers + "/entries/" + entry.id + "/revisions",
      "POST",
      {
        expected_revision: 1,
        body_md: revisedAnswer,
      },
    );
    release();

    const comparison = page.getByRole("region", { name: "复核意见对照" });
    await expect(comparison.getByText("通过 · 本次模型意见")).toHaveCount(2);
    await expect(comparison.getByText("需要核对 · 初次复核意见")).toHaveCount(
      1,
    );
    await expect(
      comparison.getByText("该题已修改，这份意见基于旧版本。"),
    ).toHaveCount(1);
    await capture(comparison.getByRole("article").first(), "replay-diff");
    await comparison.getByRole("link", { name: "原复核 · 第 1 段" }).click();
    await expect(page).toHaveURL(record + "?task=" + original + "&unit=1");
    await page
      .getByRole("link", { name: new RegExp("重跑 #" + job_id) })
      .click();
    await expect(page).toHaveURL(record + "?task=" + job_id + "&unit=1");
    await page.reload();
    await expect(comparison.getByText("通过 · 本次模型意见")).toHaveCount(2);
    expect(await review()).toEqual(saved);
    expect((await detail()).result_ids).toEqual(before.result_ids);
    const final = await (await page.request.get("/api" + answers)).json();
    expect(
      final.entries.map(
        (item: { current: { body_md: string } }) => item.current.body_md,
      ),
    ).toEqual([revisedAnswer]);
    expect(calls).toEqual(["extract", "review", "replay"]);
  } finally {
    release();
    if (roles) await mutate(page, "/ai/config/roles", "PUT", { roles });
    server.closeAllConnections();
    server.close();
  }
});
