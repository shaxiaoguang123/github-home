import { test, expect } from "@playwright/test";
import { createHash, randomUUID } from "node:crypto";
import { createServer } from "node:http";
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { csrf, login, mutate, unique, showImportExecution, showImportSource } from "./helpers";

test("uniform image keeps its preview and identifies the skipped OCR", async ({ page }, info) => {
  await page.addInitScript(() => localStorage.setItem("margin-theme", "system"));
  await login(page);
  const image = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 320;
    canvas.height = 200;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "white";
    context.fillRect(0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  const upload = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: { file: { name: "uniform.png", mimeType: "image/png", buffer: Buffer.from(image, "base64") } },
  });
  expect(upload.ok()).toBeTruthy();
  const { id } = await upload.json();
  await expect.poll(async () => (await (await page.request.get(`/api/import/${id}`)).json()).status).toBe("ready");
  const result = await (await page.request.get(`/api/import/${id}`)).json();
  expect(result.pages[0].method).toBe("blank-page");
  expect((await page.request.get(result.pages[0].preview_url)).ok()).toBeTruthy();
  await page.goto(`/workspace/import/${id}`);
  await page.getByRole("button", { name: "文字校对", exact: true }).click();
  await expect(page.getByLabel("原始资料页码").locator("option").first()).toHaveText("第 1 页 · 纯色页");
  await expect(page.getByText("纯色页，未调用 OCR", { exact: false })).toBeVisible();
  for (const theme of ["light", "dark"] as const) {
    await page.setViewportSize(theme === "light" ? { width: 1440, height: 900 } : { width: 390, height: 844 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await showImportSource(page);
    await page.getByText("纯色页，未调用 OCR", { exact: false }).scrollIntoViewIfNeeded();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      theme === "light" ? 1440 : 390,
    );
    await page.screenshot({ path: info.outputPath(`uniform-${theme}.png`) });
  }
});

test("a hybrid PDF shows the screenshot text in its original location", async ({
  page,
}, info) => {
  await page.addInitScript(() => localStorage.setItem("margin-theme", "system"));
  await login(page);
  const uploaded = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "hybrid-page.pdf",
        mimeType: "application/pdf",
        buffer: await readFile("../tests/fixtures/generated/hybrid-page.pdf"),
      },
    },
  });
  expect(uploaded.ok()).toBeTruthy();
  const { id } = await uploaded.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).status,
    )
    .toBe("ready");
  await page.goto("/workspace/import/" + id);
  await page.getByRole("button", { name: "文字校对", exact: true }).click();
  const pages = page.getByLabel("原始资料页码");
  await expect(pages.locator("option").first()).toHaveText(
    "第 1 页 · 原生文本 + OCR",
  );
  const block = page.getByLabel("原文定位");
  await block.selectOption("p001-b004");
  await expect(page.locator(".document-selection")).toContainText(
    "The receiver sends acknowledgments",
  );
  await expect(page.locator('polygon[data-source-block="p001-b004"]')).toHaveClass(
    "selected",
  );
  for (const theme of ["light", "dark"] as const) {
    await page.setViewportSize(
      theme === "light"
        ? { width: 1440, height: 900 }
        : { width: 390, height: 844 },
    );
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await showImportSource(page);
    await page.screenshot({ path: info.outputPath("hybrid-" + theme + ".png") });
  }
  await pages.selectOption("1");
  await expect(pages.locator("option").nth(1)).toHaveText("第 2 页 · OCR");
  await block.selectOption("p002-b001");
  await expect(page.locator(".document-selection")).toContainText(
    "Resume with an HTTP range request",
  );
});

test("PDF artwork renders as a private source image in Markdown", async ({ page }, info) => {
  await page.addInitScript(() => localStorage.setItem("margin-theme", "system"));
  await login(page);
  const uploaded = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "illustrated-answer.pdf",
        mimeType: "application/pdf",
        buffer: await readFile("../tests/fixtures/generated/illustrated-answer.pdf"),
      },
    },
  });
  expect(uploaded.ok()).toBeTruthy();
  const { id } = await uploaded.json();
  await expect
    .poll(
      async () => (await (await page.request.get("/api/import/" + id)).json()).status,
    )
    .toBe("ready");
  await page.goto("/workspace/import/" + id);
  await page.getByRole("button", { name: "文字校对", exact: true }).click();
  const pages = page.getByLabel("原始资料页码");
  await pages.selectOption("1");
  await expect(pages.locator("option").nth(1)).toHaveText("第 2 页 · 原生文本 + 图像");
  await expect(page.getByText(/2 个图像块/)).toBeVisible();
  await page.getByRole("button", { name: "预览模式", exact: true }).click();
  const art = page.getByRole("img", { name: "第 2 页图像 1", exact: true });
  await art.scrollIntoViewIfNeeded();
  await expect(art).toBeVisible();
  await art.evaluate((element) => (element as HTMLImageElement).decode());
  for (const theme of ["light", "dark"] as const) {
    await page.setViewportSize(
      theme === "light" ? { width: 1440, height: 900 } : { width: 390, height: 844 },
    );
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await art.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("artwork-" + theme + ".png") });
  }
});

// Only the vendor boundary is synthetic. Files, model requests, jobs, and storage use the application.
test("one authorization imports a file, audits it, generates only missing answers and protects references", async ({
  page,
  browser,
  baseURL,
  browserName,
}, info) => {
  let release!: () => void;
  const hold = new Promise<void>((resolve) => {
    release = resolve;
  });
  let releaseAnswer!: () => void;
  const holdAnswer = new Promise<void>((resolve) => {
    releaseAnswer = resolve;
  });
  const calls: string[] = [];
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const parts = JSON.parse(Buffer.concat(chunks).toString()).messages.at(
      -1,
    ).content;
    const input = JSON.parse(
      parts.find((p: { type: string }) => p.type === "text").text,
    );
    let output: unknown;
    if (input.table_crops) {
      calls.push(
        parts.some(
          (p: { type: string; image_url?: { url: string; detail?: string } }) =>
            p.type === "image_url" &&
            p.image_url?.detail === "high" &&
            p.image_url.url.startsWith("data:image/jpeg;base64,"),
        )
          ? "table-vision"
          : "table-check",
      );
      output = {
        decision: "pass",
        edits: [],
        reason: "Table crop and source lines present",
      };
    } else if (input.blocks?.[0]?.[1]?.startsWith("Table exercise")) {
      const ids = input.primary_block_ids;
      const instruction = input.blocks.find((b: string[]) =>
        b[1].startsWith("Compare the row totals"),
      );
      const note = input.footnotes?.[0];
      output = {
        questions: [
          {
            question: ids[0],
            stem: [
              { start: ids[1], end: instruction?.[0] || ids.at(-1) },
              ...(note
                ? [{ start: note.label, end: note.nearby_note_blocks.at(-1) }]
                : []),
            ],
            certainty: "high",
            category_id: null,
            new_category: "统计学",
            tags: ["数据分析"],
            rationale: "比较表格数据",
          },
        ],
      };
    } else if (input.blocks) {
      calls.push("extract");
      await hold;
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
    } else if (input.aliases && input.categories) {
      calls.push("classify");
      output = {
        category_id: null,
        new_category: "数据库",
        tags: ["事务隔离"],
        certainty: "high",
        rationale: "核对事务边界",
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
      await holdAnswer;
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
  await page.addInitScript(() => localStorage.setItem("margin-theme", "system"));
  await login(page);
  const original = await (await page.request.get("/api/ai/config")).json();
  const id = "import-" + Date.now(),
    title = unique("事务回滚") + " " + randomUUID(),
    missing = (
      browserName === "webkit"
        ? "事务隔离级别有哪些"
        : "如何解释数据库中的幻读现象"
    ) + ` (${randomUUID()})`;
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
    const runtime = page.locator(".dispatch-row").filter({ hasText: id });
    await runtime.getByRole("button", { name: "调整并发" }).click();
    await page.getByLabel("最大并发数").fill("3");
    await page.getByRole("button", { name: "应用设置" }).click();
    await expect(runtime).toContainText("设置 3");
    await page.getByRole("button", { name: /AI 自动整理/ }).click();
    await expect(page.getByLabel("拆题模型")).toContainText(id);
    await page.getByRole("checkbox", { name: /独立复核/ }).check();
    await expect(page.getByRole("checkbox", { name: /语义查重/ })).toBeChecked();
    for (const theme of ["light", "dark"] as const) {
      await page.setViewportSize(theme === "light" ? { width: 1440, height: 900 } : { width: 390, height: 844 });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.getByRole("checkbox", { name: /语义查重/ }).scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath("semantic-authorization-" + theme + ".png") });
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("checkbox", { name: /只为缺失答案/ }).check();
    page.once("dialog", (d) => {
      expect(d.message()).toContain("相似已有题的标题和题干");
      return d.accept();
    });
    const sent = page.waitForResponse((r) =>
      r.url().includes("/api/v3/imports?"),
    );
    await page.getByLabel("上传资料", { exact: true }).setInputFiles({
      name: "questions.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(title + "\n撤销修改\n" + missing),
    });
    expect(new URL((await sent).url()).searchParams.has("budget")).toBe(false);
    expect(new URL((await sent).url()).searchParams.get("semantic_duplicates")).toBe("true");
    const upload = await (await sent).json();
    const running = page
      .locator(".import-row")
      .filter({ hasText: "正在拆题" })
      .first();
    await expect(running.getByLabel("当前阶段进度")).toBeVisible({
      timeout: 25000,
    });
    await running.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("processing.png") });
    await page.goto("/workspace/import/" + upload.id);
    await expect(
      page.getByRole("button", { name: "暂停文件", exact: true }),
    ).toBeVisible();
    await page.context().setOffline(true);
    try {
      await expect(page.getByText(/暂时无法同步/)).toBeVisible();
      await expect(page.getByLabel("导入进度")).toBeVisible();
    } finally {
      await page.context().setOffline(false);
    }
    await expect(page.getByText(/暂时无法同步/)).toHaveCount(0);
    await page.getByRole("button", { name: "暂停文件", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "继续文件安全部分" }),
    ).toBeVisible();
    await expect(page.locator(".intake-status")).toHaveText(
      "暂停派发 · 已开始的模型任务仍在处理",
    );
    await expect(
      page.getByLabel("导入进度").getByRole("listitem").filter({ hasText: "拆题分类" }),
    ).toHaveAttribute("aria-current", "step");
    for (const [width, height] of [[1440, 900], [390, 844]]) {
      await page.setViewportSize({ width, height });
      for (const theme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        await page.locator(".intake-status").scrollIntoViewIfNeeded();
        await page.screenshot({ path: info.outputPath(`paused-inflight-${width}-${theme}.png`) });
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    release();
    await page.reload();
    const mobile = await browser.newContext({
      baseURL,
      viewport: { width: 390, height: 844 },
      hasTouch: true,
      storageState: await page.context().storageState(),
    });
    try {
      const phone = await mobile.newPage();
      await phone.goto("/workspace/import/" + upload.id);
      phone.once("dialog", (d) => d.accept());
      const resumed = phone.waitForResponse(
        (r) =>
          r.url().endsWith("/imports/control") &&
          r.request().method() === "POST",
      );
      const resume = phone.getByRole("button", { name: "继续文件安全部分" });
      await expect(resume).toBeVisible();
      await phone.screenshot({ path: info.outputPath("phone-resume.png") });
      await resume.tap();
      expect((await resumed).ok()).toBeTruthy();
    } finally {
      await mobile.close();
    }
    await page.goto("/workspace");
    await expect
      .poll(() => calls.join(","), { timeout: 40000 })
      .toBe("extract,audit,answer");
    const path = "/api/import/" + upload.id;
    const result = await (await page.request.get(path)).json();
    expect(result.result_ids).toHaveLength(2);
    const second = result.result_ids[1];
    await page.goto("/workspace/import/" + upload.id);
    await page.getByRole("button", { name: "暂停文件", exact: true }).click();
    await expect(page.locator(".intake-status")).toHaveText("暂停派发 · 已开始的模型任务仍在处理");
    const answerStage = page.getByLabel("导入进度").getByRole("listitem").filter({ hasText: "补充答案" });
    await expect(answerStage).toHaveAttribute("aria-current", "step");
    await expect(answerStage).toContainText("1 处理中");
    for (const [width, height, theme] of [
      [1440, 900, "light"], [1440, 900, "dark"], [390, 844, "light"], [390, 844, "dark"],
    ] as const) {
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await page.locator(".intake-status").scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath(`paused-answer-${width}-${theme}.png`) });
    }
    page.once("dialog", (d) => d.accept());
    await page.getByRole("button", { name: "继续文件安全部分" }).click();
    releaseAnswer();
    await expect
      .poll(
        async () =>
          (await (await page.request.get("/api/answers/" + second)).json())
            .entries[0]?.current.body_md,
      )
      .toBe("模型生成的独立草稿");
    await page.goto("/workspace/import/" + upload.id);
    await expect(page.getByLabel("导入进度")).toContainText("独立复核");
    await expect(page.getByLabel("导入进度")).toContainText("补充答案");
    await expect(
      page.getByText("答案草稿已生成 1 份，待完成 0 份。"),
    ).toBeVisible();
    await showImportExecution(page);
    await page.getByRole("button", { name: /展开分片与执行记录/ }).click();
    await expect(
      page.getByRole("navigation", { name: "处理阶段" }),
    ).toBeVisible();
    await page
      .getByRole("navigation", { name: "处理阶段" })
      .getByRole("button", { name: /拆题与归属/ })
      .click();
    const candidates = page.getByRole("region", { name: "本段拆题结果" });
    await candidates.locator("summary").filter({ hasText: title }).click();
    await expect(candidates).toContainText("撤销修改");
    await expect(candidates).toContainText("数据库");
    await candidates.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("extracted.png") });
    await page.getByRole("button", { name: "逐题核对" }).click();
    await page.locator(".format-item").filter({ hasText: "AI 生成 ·" }).click();
    await expect(page.getByRole("dialog")).toContainText("模型原始回答");
    await page.keyboard.press("Escape");
    await page.locator(".format-item").filter({ hasText: title }).click();
    await expect(page.getByRole("dialog")).toContainText("原始提取文本");
    await page.keyboard.press("Escape");
    await page.screenshot({ path: info.outputPath("finished.png") });
    page.once("dialog", (d) => d.accept());
    await page.getByRole("button", { name: "撤回未使用的题目" }).click();
    await expect
      .poll(async () =>
        (await (await page.request.get(path)).json()).result_items.map(
          (r: { id: number }) => r.id,
        ),
      )
      .toEqual([second]);
    page.once("dialog", (d) => d.accept());
    const replay = page.waitForResponse((r) => r.url().endsWith("/replay"));
    await page.getByRole("button", { name: "另建副本重拆此段" }).click();
    const copy = (await (await replay).json()).import_id;
    expect(copy).not.toBe(upload.id);
    await expect(page).toHaveURL(new RegExp("/workspace/import/" + copy + "$"));
    await expect(page.getByText(/这是独立校对副本/)).toBeVisible();
    await expect
      .poll(
        async () =>
          (
            await (
              await page.request.get("/api/v2/import/" + copy + "/review")
            ).json()
          ).drafts.length,
      )
      .toBe(2);
    expect(
      (await (await page.request.get("/api/import/" + copy)).json()).result_ids,
    ).toEqual([]);
    await page.getByRole("button", { name: "智能拆题与复核" }).click();
    page.once("dialog", (d) => d.accept());
    await page.getByRole("button", { name: "仅复查分类和标签" }).click();
    await expect(
      page.getByRole("region", { name: "单题分类建议" }),
    ).toContainText("核对事务边界");
    await page
      .getByRole("region", { name: "单题分类建议" })
      .scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("classification.png") });
    page.once("dialog", (d) => d.accept());
    const adopted = page.waitForResponse((r) => r.url().endsWith("/adopt"));
    await page.getByRole("button", { name: "采用分类和标签" }).click();
    expect((await adopted).ok()).toBeTruthy();
    await expect(
      page.getByRole("button", { name: "采用分类和标签" }),
    ).toBeDisabled();
    await page.getByRole("button", { name: /提取设置/ }).click();
    await page.getByRole("button", { name: "提交智能拆题" }).click();
    const confirmCopy = page.getByRole("dialog", { name: "重新拆题" });
    await expect(confirmCopy.getByRole("checkbox")).toBeChecked();
    await page.screenshot({ path: info.outputPath("page-replay.png") });
    const sentCopy = page.waitForResponse((r) =>
      r.url().endsWith("/reanalyze"),
    );
    await confirmCopy.getByRole("button", { name: "重新提交拆题" }).click();
    const copied = await sentCopy;
    expect(copied.ok()).toBeTruthy();
    const next = (await copied.json()).import_id;
    expect(next).not.toBe(copy);
    await expect(page).toHaveURL(new RegExp("/workspace/import/" + next + "$"));
    await expect
      .poll(
        async () =>
          (
            await (
              await page.request.get("/api/v2/import/" + next + "/review")
            ).json()
          ).drafts.length,
      )
      .toBe(2);
    await page.getByRole("link", { name: /查看原任务/ }).click();
    await expect(page).toHaveURL(new RegExp("/workspace/import/" + copy + "$"));
    await page.getByRole("link", { name: /查看原任务/ }).click();
    await expect(page.getByText("打开校对副本 #" + copy)).toBeAttached();
    expect(calls).toEqual([
      "extract",
      "audit",
      "answer",
      "extract",
      "classify",
      "extract",
    ]);
    const pdf = execFileSync("uv", [
      "run",
      "--directory",
      "..",
      "--locked",
      "python",
      "-c",
      `
import io,sys
from reportlab.pdfgen.canvas import Canvas
stream=io.BytesIO()
c=Canvas(stream,pagesize=(480,400))
c.setFont("Courier",12)
for i,line in enumerate(["Table exercise ${browserName === "webkit" ? "Which group has the highest score?" : "Compare the two sample sizes."}","Group     Count     Score","East      120       9.25","West      130       8.50"]):
 c.drawString(40,350-i*18,line)
reference=c.beginText(40,265)
reference.setFont("Courier",12)
reference.textOut("Compare the row totals.")
reference.setFont("Courier",8)
reference.setRise(4)
reference.textOut("1")
c.drawText(reference)
citation=c.beginText(40,42)
citation.setFont("Helvetica",7)
citation.setRise(3)
citation.textOut("1")
citation.setFont("Helvetica",10)
citation.setRise(0)
citation.textOut('A. Reader et al. "Measured data". In: Stats Methods')
citation.textLine("")
citation.setTextOrigin(40,30)
citation.textOut("(2025), p. 9.")
c.drawText(citation)
c.save()
sys.stdout.buffer.write(stream.getvalue())
`,
    ]);
    await page.goto("/workspace/import");
    await page.getByRole("button", { name: /AI 自动整理/ }).click();
    await page.getByLabel("拆题模型").selectOption(id);
    const vision = browserName === "chromium";
    const selector = page.getByLabel("表格裁图复核");
    await expect(selector).toHaveValue("");
    if (vision) await selector.selectOption(id);
    let grant = "";
    page.once("dialog", async (d) => {
      grant = d.message();
      await d.accept();
    });
    const pending = page.waitForResponse((r) =>
      r.url().includes("/api/v3/imports?"),
    );
    await page.getByLabel("上传资料", { exact: true }).setInputFiles({
      name: "table.pdf",
      mimeType: "application/pdf",
      buffer: pdf,
    });
    const uploaded = await pending;
    expect(grant.includes("本批允许将 PDF 表格裁图")).toBe(vision);
    await expect(selector).toHaveValue("");
    expect(uploaded.ok()).toBeTruthy();
    const file = (await uploaded.json()).id;
    const read = async () =>
      (await (await page.request.get("/api/import/" + file)).json()).result_ids;
    await expect.poll(read, { timeout: 35000 }).toHaveLength(1);
    expect(calls.at(-1)).toBe(vision ? "table-vision" : "table-check");
    const qid = (await read())[0];
    await page.goto("/workspace/questions/" + qid);
    const image = page.getByRole("img", { name: "第 1 页表格原图" });
    await expect(image).toBeVisible();
    await expect
      .poll(() => image.evaluate((el) => (el as HTMLImageElement).naturalWidth))
      .toBeGreaterThan(50);
    const guest = await browser.newContext({ baseURL });
    try {
      expect(
        (await guest.request.get((await image.getAttribute("src"))!)).ok(),
      ).toBeFalsy();
    } finally {
      await guest.close();
    }
    const sources = await (
      await page.request.get(`/api/answers/${qid}/document-sources`)
    ).json();
    expect(sources.items[0].citations).toHaveLength(1);
    expect(sources.items[0].citations[0].block_ids).toEqual([
      "p001-b006",
      "p001-b007",
    ]);
    expect(sources.items[0].answer_block_ids).toEqual([]);
    const article = page.locator(".question-source-entry");
    await page.getByText("题目来源", { exact: true }).click();
    await expect(article).toContainText("Measured data");
    const zip = await page.request.get("/api/v3/questions/" + qid + "/export");
    expect(zip.ok()).toBeTruthy();
    execFileSync(
      "uv",
      [
        "run",
        "--directory",
        "..",
        "--locked",
        "python",
        "-c",
        `
import zipfile,io,sys
z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))
asset,=[n for n in z.namelist() if n.endswith(".png")]
md,=[n for n in z.namelist() if n.endswith(".md")]
assert asset.encode() in z.read(md) and b"9.25" in z.read(md)
assert b"Measured data" not in z.read(md)
`,
      ],
      { input: await zip.body() },
    );
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.emulateMedia({
        colorScheme: width === 390 ? "dark" : "light",
        reducedMotion: "reduce",
      });
      await page.screenshot({
        path: info.outputPath("table-" + width + ".png"),
      });
      await article.scrollIntoViewIfNeeded();
      await page.screenshot({
        path: info.outputPath("citation-" + width + ".png"),
      });
    }
    await article
      .getByRole("link", { name: /文献 1/ })
      .first()
      .click();
    await expect(page.getByText("原文引用 · 第 1 页")).toBeVisible();
    await expect(page.getByLabel("原文定位")).toHaveValue("p001-b006");
    await expect(page.locator(".document-selection")).toContainText(
      "Measured data",
    );
    await page.goto("/workspace/import/" + file);
    await page.getByRole("link", { name: "查看原文", exact: true }).click();
    await expect(page.getByText("原文引用 · 第 1 页")).toBeVisible();
    await expect(page.getByRole("img", { name: "原始资料第 1 页" })).toBeVisible();
    await page.getByRole("link", { name: "返回导入记录" }).click();
    await expect(page.getByText("这份资料已经整理入库")).toBeVisible();
  } finally {
    release();
    releaseAnswer();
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

test("paste a screenshot and document together, track real jobs and leave text alone", async ({
  page,
}, info) => {
  await login(page);
  await page.goto("/workspace/import");
  await expect(
    page.getByRole("button", { name: "粘贴", exact: true }),
  ).toBeVisible();
  const name = "paste-" + Date.now() + ".md";
  const sent: string[] = [];
  page.on("response", (r) => {
    if (
      r.request().method() === "POST" &&
      new URL(r.url()).pathname === "/api/import" &&
      r.ok()
    )
      sent.push(r.url());
  });
  const accepted = await page.evaluate(async (name) => {
    const data = new DataTransfer();
    data.items.add(
      new File(["# " + name + "\n什么是闭包？"], name, {
        type: "text/markdown",
      }),
    );
    const canvas = document.createElement("canvas");
    canvas.width = 480;
    canvas.height = 100;
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, 480, 100);
    ctx.fillStyle = "black";
    ctx.font = "24px sans-serif";
    ctx.fillText(name, 12, 50);
    const png = await new Promise<Blob>((resolve) =>
      canvas.toBlob((b) => resolve(b!)),
    );
    data.items.add(new File([png], "screenshot", { type: "image/png" }));
    function paste(target: HTMLElement, items: DataTransfer) {
      const e = new Event("paste", { bubbles: true, cancelable: true });
      Object.defineProperty(e, "clipboardData", { value: items });
      return target.dispatchEvent(e);
    }
    const input = document.createElement("textarea");
    document.body.append(input);
    const untouched = paste(input, data);
    input.remove();
    const text = new DataTransfer();
    text.setData("text/plain", "private clipboard text");
    return [untouched, paste(document.body, text), paste(document.body, data)];
  }, name);
  expect(accepted).toEqual([true, true, false]);
  await expect.poll(() => sent.length).toBe(2);
  const row = page.locator(".import-row").filter({ hasText: name });
  await expect(row.getByLabel("导入进度")).toContainText("解析原文");
  await expect(
    page.locator(".import-row").filter({ hasText: "screenshot.png" }).first(),
  ).toBeVisible();
  for (const width of [1440, 360]) {
    await page.setViewportSize({ width, height: width === 360 ? 800 : 900 });
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await expect
        .poll(() =>
          page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        )
        .toBeTruthy();
      await page.screenshot({
        path: info.outputPath("paste-" + width + "-" + colorScheme + ".png"),
      });
    }
  }
});

test("paste button handles clipboard denial and opens the original task on duplicate", async ({
  page,
}) => {
  await login(page);
  await page.goto("/workspace/import");
  const button = page.getByRole("button", { name: "粘贴", exact: true });
  await page.evaluate(() =>
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        read: async () => {
          throw Error("denied");
        },
      },
    }),
  );
  await button.click();
  await expect(page.getByText(/浏览器无法直接读取/)).toBeVisible();
  await page.evaluate(() => {
    const value = "sample " + Date.now();
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        read: async () => [
          {
            types: ["text/markdown"],
            getType: async () => new Blob([value], { type: "text/markdown" }),
          },
        ],
      },
    });
  });
  await button.click();
  await expect(page.getByText(/新增 1 份 · 重复 0 份/)).toBeVisible();
  await button.click();
  await page.getByRole("link", { name: /打开原任务/ }).click();
  await expect(page).toHaveURL(/workspace\/import\/\d+$/);
});

test("interrupted upload resumes at the verified byte offset", async ({
  page,
}) => {
  await login(page);
  const name = "resume-" + Date.now() + ".txt";
  const file = {
    name,
    mimeType: "text/plain",
    buffer: Buffer.from("x".repeat(1024 * 1024) + name),
  };
  await page.goto("/workspace/import");
  const offsets: string[] = [];
  await page.route("**/uploads/*/part?**", async (r) => {
    const offset = new URL(r.request().url()).searchParams.get("offset")!;
    offsets.push(offset);
    if (offsets.length === 2) return r.abort("internetdisconnected");
    return r.continue();
  });
  await page.getByLabel("上传资料", { exact: true }).setInputFiles(file);
  const resume = page.getByLabel("续传 " + name);
  await expect(resume).toBeVisible({ timeout: 25000 });
  await page.reload();
  await resume.setInputFiles(file);
  await expect(
    page.locator(".import-row").filter({ hasText: name }),
  ).toBeVisible({ timeout: 25000 });
  expect(offsets).toEqual(["0", "1048576", "1048576"]);
});

test("pausing an upload preserves its offset for a later file selection", async ({
  page,
}) => {
  await login(page);
  const name = "paused-resume-" + Date.now() + ".txt";
  const file = {
    name,
    mimeType: "text/plain",
    buffer: Buffer.from("x".repeat(1024 * 1024) + name),
  };
  await page.goto("/workspace/import");
  const offsets: string[] = [];
  let releaseChunk!: () => void, signalChunkStarted!: () => void;
  const chunkHeld = new Promise<void>((resolve) => (releaseChunk = resolve));
  const chunkStarted = new Promise<void>(
    (resolve) => (signalChunkStarted = resolve),
  );
  await page.route("**/uploads/*/part?**", async (route) => {
    offsets.push(new URL(route.request().url()).searchParams.get("offset")!);
    if (offsets.length === 1) {
      signalChunkStarted();
      await chunkHeld;
    }
    await route.continue();
  });
  await page.getByLabel("上传资料", { exact: true }).setInputFiles(file);
  await chunkStarted;
  await page.getByRole("button", { name: "暂停上传" }).click();
  releaseChunk();

  const resume = page.getByLabel("续传 " + name, { exact: true });
  await expect(resume).toBeVisible({ timeout: 25000 });
  const pending = await (
    await page.request.get("/api/v3/imports/uploads")
  ).json();
  expect(pending[0]).toMatchObject({ name, received: 1024 * 1024 });
  await resume.setInputFiles(file);
  await expect(
    page.locator(".import-row").filter({ hasText: name }),
  ).toBeVisible({ timeout: 25000 });
  expect(offsets).toEqual(["0", "1048576"]);
});

test("a batch stays visible during uploads and resumes only unpaused files from a second session", async ({
  page,
  browser,
}, info) => {
  await page.addInitScript(() =>
    localStorage.setItem("margin-theme", "system"),
  );
  await login(page);
  const batch = randomUUID();
  const makeFile = (name: string) => ({
    name: name + "-" + batch.slice(0, 8) + ".md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# " + name + "\n\n原始资料 " + batch),
  });
  const held = makeFile("单独暂停"),
    free = makeFile("自动继续"),
    duplicate = makeFile("原批次文件");

  const original = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: { file: duplicate },
  });
  expect(original.ok()).toBeTruthy();
  const originalId = (await original.json()).id;
  await mutate(page, "/v3/imports/batches", "POST", {
    batch,
    files: [held, free, duplicate].map((f) => ({
      name: f.name,
      size: f.buffer.length,
      sha256: createHash("sha256").update(f.buffer).digest("hex"),
    })),
  });
  await page.goto("/workspace/import");
  await page
    .locator(".dispatch-row")
    .filter({ has: page.getByLabel("续传 " + held.name, { exact: true }) })
    .getByRole("link", { name: "查看本批", exact: true })
    .click();
  const panel = page.getByRole("region", { name: "批次进度" });
  await expect(panel).toBeFocused();
  await expect(panel.getByRole("status")).toContainText("等待上传");
  await expect(panel.getByRole("status")).toContainText("已收 0 / 3 份");
  await panel.getByRole("button", { name: "暂停整批", exact: true }).click();
  await expect(panel.getByRole("status")).toContainText("暂停派发");

  const device = await browser.newContext({
    baseURL: info.project.use.baseURL,
    viewport: { width: 390, height: 844 },
    colorScheme: "dark",
    reducedMotion: "reduce",
  });
  try {
    const mobile = await device.newPage();
    await mobile.addInitScript(() =>
      localStorage.setItem("margin-theme", "system"),
    );
    await login(mobile);
    await mobile.goto("/workspace/import?batch=" + batch);
    const shared = mobile.getByRole("region", { name: "批次进度" });
    await expect(shared.getByRole("status")).toContainText("暂停派发");
    for (const f of [held, free, duplicate]) {
      const input = shared.getByLabel("续传 " + f.name, { exact: true });
      await expect(input).toBeEnabled();
      await input.setInputFiles(f);
      await expect(input).toHaveCount(0);
    }
    await expect(shared.getByRole("status")).toContainText("已收 3 / 3 份");
    await expect(shared.getByRole("status")).toContainText("1 份重复");
    await expect(
      shared.getByRole("link", { name: "打开原任务 · " + duplicate.name }),
    ).toHaveAttribute("href", "/workspace/import/" + originalId);

    const readBatch = async () =>
      await (await page.request.get("/api/v3/imports/batches/" + batch)).json();
    const heldFile = (await readBatch()).files.find(
      (f: { filename: string }) => f.filename === held.name,
    );
    expect(heldFile.status).toBe("queued");
    await panel.getByRole("link", { name: held.name, exact: true }).click();
    await page.getByRole("button", { name: "暂停文件", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "继续文件安全部分", exact: true }),
    ).toBeVisible();

    mobile.once("dialog", (dialog) => dialog.accept());
    await shared
      .getByRole("button", { name: "继续整批安全部分", exact: true })
      .click();
    await expect(shared.getByRole("status")).toContainText("有文件暂停");
    await expect(shared.getByRole("status")).toContainText("1 个文件暂停");
    const heldProgress = shared
      .getByRole("link", { name: held.name, exact: true })
      .locator("..")
      .getByLabel("导入进度");
    await expect(heldProgress).toContainText("暂停派发");
    await expect(heldProgress.locator("[aria-current=step]")).toHaveCount(0);
    const resumed = await readBatch();
    expect(resumed.files).toHaveLength(2);
    expect(
      resumed.files.find((f: { id: number }) => f.id === heldFile.id).status,
    ).toBe("queued");
    expect(
      resumed.files.find((f: { filename: string }) => f.filename === free.name)
        .status,
    ).toBe("ready");

    await mobile
      .getByText("已更新整批处理设置", { exact: true })
      .waitFor({ state: "hidden" });
    await page.goto("/workspace/import?batch=" + batch);
    for (const [label, current] of [
      ["desktop", page],
      ["mobile", mobile],
    ] as const) {
      for (const colorScheme of ["light", "dark"] as const) {
        await current.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await expect(current.locator("html")).toHaveAttribute(
          "data-theme",
          colorScheme,
        );
        await expect
          .poll(() =>
            current.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
          )
          .toBeTruthy();
        await current.getByRole("region", { name: "批次进度" }).screenshot({
          path: info.outputPath("batch-" + label + "-" + colorScheme + ".png"),
        });
      }
    }
  } finally {
    await device.close();
  }
});

test("missing references can be recovered with the current answer model and no repeated extraction", async ({
  page,
}, info) => {
  const next = randomUUID().slice(0, 8);
  const titles = ["元组保存对象引用有什么特点", "TCP 接收端如何表示确认"];
  const sent: string[] = [];
  const stages: string[] = [];
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  const server = createServer(async (req, res) => {
    const body: Buffer[] = [];
    for await (const part of req) body.push(part);
    const text = JSON.parse(Buffer.concat(body).toString())
      .messages.at(-1)
      .content.find((item: { type: string }) => item.type === "text").text;
    const input = JSON.parse(text);
    if (input.blocks) {
      stages.push("extract");
      await wait;
    } else {
      stages.push("answer");
      sent.push(input.question);
    }
    const output = input.blocks
      ? {
          questions: titles.map((title) => ({
            question: input.blocks.find((item: string[]) =>
              item[1].includes(title),
            )[0],
            category_id: null,
            new_category: "计算机基础",
            tags: ["问答"],
            certainty: "high",
            rationale: "原文编号题目",
          })),
        }
      : { body_md: "接收端发送包含确认号的 ACK。" };
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "import-answer-test",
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
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string")
    throw Error("missing provider port");
  const host = "http://127.0.0.1:" + address.port;
  const textModel = "answer-test-extract-" + next;
  const answerModel = "answer-test-generate-" + next;
  await page.addInitScript(() =>
    localStorage.setItem("margin-theme", "system"),
  );
  await login(page);
  const original = await (await page.request.get("/api/ai/config")).json();

  async function configure(suffix: string) {
    const settings = {
      source: "json",
      conflict: "update",
      text: JSON.stringify({
        providers: [
          {
            id: textModel,
            name: textModel,
            base_url: host + "/v1",
            protocol: "openai_compatible",
            credential_ref: "none",
          },
          {
            id: answerModel,
            name: answerModel,
            base_url: host + suffix,
            protocol: "openai_compatible",
            credential_ref: "none",
          },
        ],
        models: [textModel, answerModel].map((id) => ({
          id,
          provider_id: id,
          model_id: id,
        })),
        roles: { ...original.roles, answer: answerModel },
      }),
    };
    const preview = await (
      await mutate(page, "/ai/config/preview", "POST", settings)
    ).json();
    return (
      await mutate(page, "/ai/config/confirm", "POST", {
        ...settings,
        preview_hash: preview.preview_hash,
      })
    ).json();
  }

  try {
    const old = await configure("/old/v1");
    const params = new URLSearchParams({
      batch: randomUUID(),
      model: textModel,
      profile: old.active_profiles[textModel],
      answer: answerModel,
      answer_profile: old.active_profiles[answerModel],
    });
    const res = await page.request.post("/api/v3/imports?" + params, {
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: {
        file: {
          name: "需要补参考答案-" + next + ".md",
          mimeType: "text/markdown",
          buffer: Buffer.from(
            titles
              .map((title, index) => index + 1 + ". " + title + "？" + next)
              .join("\n\n"),
          ),
        },
      },
    });
    expect(res.ok()).toBeTruthy();
    const { id } = await res.json();
    await expect.poll(() => stages).toEqual(["extract"]);
    await configure("/new/v1");
    release();
    await page.goto("/workspace/import/" + id);
    const recover = page.getByRole("button", {
      name: "重试缺失参考答案",
      exact: true,
    });
    await expect(recover).toBeVisible();
    await page.getByText("2 道题的参考答案待处理", { exact: true }).click();
    await expect(
      page.getByText("补答案任务尚未创建", { exact: true }),
    ).toHaveCount(2);
    const snapshot = await (await page.request.get("/api/import/" + id)).json();
    expect(snapshot.extraction.automatic).toBe(2);
    expect(snapshot.extraction.completed_answers).toBe(0);
    expect(stages).toEqual(["extract"]);
    await recover.click();
    const dialog = page.getByRole("dialog", {
      name: "补答案发送确认",
      exact: true,
    });
    await expect(dialog).toContainText("/new/v1");
    const approve = dialog.getByRole("button", {
      name: "确认补答案",
      exact: true,
    });
    await expect(approve).toBeEnabled();
    for (const size of [
      { width: 1440, height: 900 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(size);
      for (const colorScheme of ["light", "dark"] as const) {
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute(
          "data-theme",
          colorScheme,
        );
        await expect
          .poll(() =>
            page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
          )
          .toBeTruthy();
        await dialog.screenshot({
          path: info.outputPath(
            "answer-recovery-" + size.width + "-" + colorScheme + ".png",
          ),
        });
      }
    }

    const saved = snapshot.result_items.find((q: { title: string }) =>
      q.title.includes(titles[0]),
    );
    const missing = snapshot.result_items.find((q: { title: string }) =>
      q.title.includes(titles[1]),
    );
    expect(saved.id).not.toBe(missing.id);
    await mutate(page, "/v3/answers/" + saved.id, "POST", {
      kind: "source",
      label: "原文参考",
      body_md: "本人核对的参考答案保留。",
    });
    const submit = () =>
      page.waitForResponse(
        (r) =>
          r.request().method() === "POST" &&
          r.url().endsWith("/answer-recovery"),
      );
    const stale = submit();
    await approve.click();
    expect((await stale).status()).toBe(409);
    await expect(dialog).toContainText(titles[1]);
    await expect(dialog).not.toContainText(titles[0]);
    const resumed = submit();
    await approve.click();
    expect((await resumed).ok()).toBeTruthy();
    await expect(recover).toHaveCount(0);
    await expect(page.getByText("另有 1 道题已有参考答案。")).toBeVisible();
    await expect.poll(() => stages).toEqual(["extract", "answer"]);
    expect(sent).toHaveLength(1);
    expect(sent[0]).toContain(titles[1]);
    await expect
      .poll(async () => {
        const now = await (await page.request.get("/api/import/" + id)).json();
        return {
          status: now.status,
          extraction: now.extraction.status,
          answers: now.extraction.completed_answers,
          waiting: now.extraction.waiting_answers,
          formatting: now.extraction.formatting,
        };
      })
      .toEqual({
        status: "imported",
        extraction: "completed",
        answers: 1,
        waiting: 0,
        formatting: 0,
      });
    // Verify persisted completion after a fresh load. The previous page may
    // still show its last running poll, whose default disclosure will close.
    await page.reload();
    await expect(page.getByText("这份资料已经整理入库")).toBeVisible();
    await showImportExecution(page);
    await expect(
      page.getByLabel("导入进度", { exact: true }).getByText("2/2 份", { exact: true }),
    ).toBeVisible();
    const existingResponse = await page.request.get("/api/answers/" + saved.id);
    expect(existingResponse.ok()).toBeTruthy();
    const existing = await existingResponse.json();
    expect(existing.entries).toHaveLength(1);
    expect(existing.entries[0].current.body_md).toBe(
      "本人核对的参考答案保留。",
    );
    const generatedResponse = await page.request.get("/api/answers/" + missing.id);
    expect(generatedResponse.ok()).toBeTruthy();
    const generated = await generatedResponse.json();
    expect(generated.entries).toHaveLength(1);
    expect(generated.entries[0].status).toBe("draft");
    expect(generated.entries[0].visibility).toBe("private");
  } finally {
    release();
    await mutate(page, "/ai/config/roles", "PUT", { roles: original.roles });
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

test("format review replaces a selected external image with a private attachment", async ({
  page,
  browser,
}, info) => {
  await page.addInitScript(() =>
    localStorage.setItem("margin-theme", "system"),
  );
  await login(page);
  const title = unique("外链图片核对");
  const remote = "https://example.invalid/diagram.png";
  const markup = `<img src="${remote}" width="200">`;
  const answer = `图示之前的说明。\n\n${markup}\n\n图示之后的说明。`;
  const externalRequests: string[] = [];
  page.on("request", (r) => {
    if (r.url().startsWith(remote)) externalRequests.push(r.url());
  });
  const uploaded = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "image-review.md",
        mimeType: "text/markdown",
        buffer: Buffer.from(`${title}\n\n${answer}`),
      },
    },
  });
  expect(uploaded.ok()).toBeTruthy();
  const { id } = await uploaded.json();
  const api = `/api/import/${id}`;
  await expect
    .poll(async () => (await (await page.request.get(api)).json()).status)
    .toBe("ready");
  const ir = await (await page.request.get(api + "/ir")).json();
  const reviewPath = `/v2/import/${id}/review`;
  const review = await (
    await mutate(page, reviewPath, "POST", {
      document_version: ir.document_version,
    })
  ).json();
  await mutate(page, reviewPath, "PATCH", {
    expected_draft_revision: review.version,
    drafts: [
      {
        id: ir.blocks[0].id,
        title,
        question_block_ids: [ir.blocks[0].id],
        answer_block_ids: ir.blocks
          .slice(1)
          .map((block: { id: string }) => block.id),
        answer,
      },
    ],
  });
  await page.goto(`/workspace/import/${id}`);
  await page.getByRole("button", { name: "逐题核对" }).click();
  await page.locator(".format-item").filter({ hasText: title }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /图片引用需要站内附件/ }).click();
  const editor = dialog.getByLabel("整理稿 Markdown");
  await expect
    .poll(() =>
      editor.evaluate((el: HTMLTextAreaElement) =>
        el.value.slice(el.selectionStart, el.selectionEnd),
      ),
    )
    .toBe(markup);
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    for (const colorScheme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.screenshot({
        path: info.outputPath(`replace-image-${width}-${colorScheme}.png`),
      });
    }
  }
  await dialog
    .getByLabel("上传私有图片")
    .setInputFiles("../tests/fixtures/generated/mixed-questions.png");
  await expect(editor).toHaveValue(/!\[图片\]\(\/api\/files\/\d+\/download\)/);
  const curated = await editor.inputValue();
  const local = curated.match(/\/api\/files\/\d+\/download/)![0];
  expect(curated).toBe(answer.replace(markup, `![图片](${local})`));
  await expect(dialog.locator("pre")).toContainText(markup);
  await dialog.getByRole("button", { name: "本地格式检查" }).click();
  await expect(dialog).toContainText("本地检查发现 0 项问题");
  page.once("dialog", (d) => d.accept());
  const saved = page.waitForResponse((r) => r.url().endsWith("/adopt"));
  await dialog.getByRole("button", { name: "核对并采用此版本" }).click();
  const response = await saved;
  expect(response.ok()).toBeTruthy();
  await expect(dialog.getByLabel("整理版本")).toHaveValue(String((await response.json()).id));
  await dialog.getByRole("button", { name: "来源答案", exact: true }).click();
  const image = dialog.getByAltText("图片", { exact: true });
  await image.scrollIntoViewIfNeeded();
  await expect
    .poll(() => image.evaluate((el: HTMLImageElement) => el.naturalWidth))
    .toBeGreaterThan(0);
  await expect(dialog.locator("pre")).toContainText(markup);
  expect(externalRequests).toEqual([]);
  const guest = await browser.newContext();
  try {
    expect(
      (await guest.request.get(new URL(local, page.url()).href)).status(),
    ).toBe(404);
  } finally {
    await guest.close();
  }
});

test("format review keeps intentionally broken C++ and exposes the rejected edit", async ({
  page,
  browser,
  baseURL,
  browserName,
}, info) => {
  const fieldChecks: Record<string, string>[] = [];
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const input = JSON.parse(
      JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1).content[0]
        .text,
    );
    const ids = input.primary_block_ids;
    const scoped = input.fields && Object.keys(input.fields).length === 1;
    if (scoped) fieldChecks.push(input.fields);
    const output = ids
      ? {
          questions: [
            {
              question: ids[0],
              stem: [{ start: ids[1], end: ids[3] }],
              answers: [{ start: ids[4], end: ids[4] }],
              certainty: "high",
              category_id: null,
              new_category: "cpp",
              tags: ["生命周期"],
              rationale: "指针生命周期",
            },
          ],
        }
      : scoped
        ? {
            decision: "pass",
            reason: "Only the source answer was reviewed",
            edits: [],
          }
        : {
            decision: "repair",
            reason: "模拟错误改写",
            edits: [
              {
                field: "stem",
                start: 4,
                end: 4,
                operation: "suggest",
                replacement: "return 0;",
              },
            ],
          };
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        id: "format",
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
    throw Error("provider unavailable");
  await login(page);
  const original = await (await page.request.get("/api/ai/config")).json();
  const id = "format-" + Date.now();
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
        roles: { text: id },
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
    page.once("dialog", (d) => d.accept());
    const sent = page.waitForResponse((r) =>
      r.url().includes("/api/v3/imports?"),
    );
    const title =
      browserName === "webkit"
        ? "释放指针之后访问会怎样？"
        : "这段代码为什么有生命周期问题？";
    await page.getByLabel("上传资料", { exact: true }).setInputFiles({
      name: "pointer.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(
        title +
          "\nint* p = new int(10);\ndelete p;\ncout << *p;\n访问已释放对象",
      ),
    });
    const jid = (await (await sent).json()).id;
    await expect
      .poll(
        async () =>
          (
            await (
              await page.request.get("/api/v3/imports/" + jid + "/format")
            ).json()
          ).items[0]?.actor,
        { timeout: 30000 },
      )
      .toBe("model");
    await page.goto("/workspace/import");
    const issues = page.locator(".intake-issues");
    await issues.locator(":scope > summary").click();
    await issues
      .locator("details > summary")
      .filter({ hasText: "Markdown 需要核对" })
      .click();
    await issues.getByRole("link").filter({ hasText: title }).click();
    await expect(page).toHaveURL(
      new RegExp("/workspace/import/" + jid + "\\?candidate="),
    );
    const hold = page.getByRole("region", { name: "上次自动入库检查" });
    await expect(hold).toContainText("Markdown 待核对");
    await hold.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath("hold-reasons.png") });
    await page.getByRole("button", { name: "逐题核对" }).click();
    await page.locator(".format-item").first().click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("需人工核对内容变化");
    await dialog.getByRole("button", { name: "展开原页与定位" }).click();
    await expect(dialog.locator(".document-reader")).toContainText("delete p;");
    await dialog.getByRole("button", { name: "收起原页" }).click();
    await dialog.getByRole("button", { name: "差异", exact: true }).click();
    await expect(dialog).toContainText("return");
    for (const width of [1440, 360]) {
      await page.setViewportSize({ width, height: width === 360 ? 800 : 900 });
      await page.emulateMedia({
        colorScheme: width === 360 ? "dark" : "light",
        reducedMotion: "reduce",
      });
      await page.screenshot({
        path: info.outputPath("format-" + width + ".png"),
      });
    }
    await dialog.getByRole("button", { name: "源码", exact: true }).click();
    await dialog
      .getByLabel("整理稿 Markdown")
      .fill("```cpp\nint* p = new int(10);\ndelete p;\ncout << *p;\n```");
    const mobile = await browser.newContext({
      baseURL,
      viewport: { width: 390, height: 844 },
      hasTouch: true,
      storageState: await page.context().storageState(),
    });
    try {
      const phone = await mobile.newPage();
      await phone.goto("/workspace/import/" + jid);
      await phone.getByRole("button", { name: "逐题核对" }).tap();
      await phone.locator(".format-item").first().tap();
      const stale = phone.getByRole("dialog");
      await stale.getByRole("button", { name: "源码", exact: true }).tap();
      await stale.getByLabel("整理稿 Markdown").fill("手机尚未保存的版本");
      page.once("dialog", (d) => d.accept());
      await dialog.getByRole("button", { name: "本地格式检查" }).click();
      await expect(dialog).toContainText("本地检查发现 0 项问题");
      await dialog.getByRole("button", { name: "核对并采用此版本" }).click();
      await expect(dialog.getByText(/人工 · markdown/)).toBeVisible();
      phone.once("dialog", (d) => d.accept());
      const conflict = phone.waitForResponse((r) => r.url().endsWith("/adopt"));
      await stale.getByRole("button", { name: "核对并采用此版本" }).tap();
      expect((await conflict).status()).toBe(409);
      await expect(stale.getByLabel("整理稿 Markdown")).toHaveValue(
        "手机尚未保存的版本",
      );
    } finally {
      await mobile.close();
    }
    expect(
      (await (await page.request.get("/api/import/" + jid)).json()).result_ids,
    ).toEqual([]);
    await dialog.getByRole("button", { name: "来源答案", exact: true }).click();
    let grant = "";
    page.once("dialog", async (d) => {
      grant = d.message();
      await d.accept();
    });
    const check = page.waitForResponse((r) => r.url().endsWith("/recheck"));
    await dialog.getByRole("button", { name: "AI 复查来源答案" }).click();
    expect((await check).ok()).toBeTruthy();
    expect(grant).toContain("题名、来源答案和对应检查结果");
    await expect
      .poll(() => fieldChecks)
      .toEqual([{ answer: "访问已释放对象" }]);
    await expect(page.locator(".format-item").first()).toContainText("需核对");
    await page.locator(".format-item").first().click();
    await expect(dialog).toContainText("Only the source answer was reviewed");
    await expect(dialog).toContainText("delete p;");
  } finally {
    await mutate(page, "/ai/config/roles", "PUT", { roles: original.roles });
    server.closeAllConnections();
    server.close();
  }
});

test("a published import field can be rechecked and adopted as a new version", async ({
  page,
  browserName,
}, info) => {
  const fields: Record<string, string>[] = [];
  const raw = "def explain():\n    return 7";
  const guide = "https://example.org/source-guide";
  const fence = String.fromCharCode(96).repeat(3);
  const server = createServer(async (req, res) => {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk);
    const input = JSON.parse(JSON.parse(Buffer.concat(chunks).toString()).messages.at(-1).content[0].text);
    if (input.fields) fields.push(input.fields);
    const ids = input.primary_block_ids;
    const output = ids
      ? { questions: [{
          question: ids[0], answers: [{ start: ids[1], end: ids.at(-1) }],
          certainty: "high", new_category: "Python", rationale: "Author answer",
        }] }
      : { decision: "repair", reason: "为保留缩进添加代码围栏",
          edits: [{ field: "stem", start: 1, end: 2, operation: "wrap_code", language: "python" }] };
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify({
      id: "published-format", object: "chat.completion", created: 1, model: "sample",
      choices: [{ index: 0, finish_reason: "stop", message: { role: "assistant", content: JSON.stringify(output) } }],
    }));
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw Error("provider unavailable");
  const mobile = browserName === "webkit";
  await page.setViewportSize(mobile ? { width: 390, height: 844 } : { width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: mobile ? "dark" : "light", reducedMotion: "reduce" });
  await page.addInitScript((theme) => localStorage.setItem("margin-theme", theme), mobile ? "dark" : "light");
  await login(page);
  const original = await (await page.request.get("/api/ai/config")).json();
  const id = "saved-format-" + Date.now();
  try {
    const config = {
      source: "json", conflict: "update",
      text: JSON.stringify({
        providers: [{ id, name: id, protocol: "openai_compatible",
          base_url: "http://127.0.0.1:" + address.port + "/v1", credential_ref: "none" }],
        models: [{ id, provider_id: id, model_id: "sample" }], roles: { text: id },
      }),
    };
    const preview = await (await mutate(page, "/ai/config/preview", "POST", config)).json();
    await mutate(page, "/ai/config/confirm", "POST", { ...config, preview_hash: preview.preview_hash });
    const profile = (await (await page.request.get("/api/ai/config")).json()).active_profiles[id];
    const title = mobile
      ? `如何读取文件中的一行 (${randomUUID()})？`
      : `这个函数执行后返回什么整数 (${randomUUID()})？`;
    const upload = await page.request.post("/api/v3/imports", {
      params: { batch: randomUUID(), model: id, profile, format_ai: false },
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: { file: { name: "one.md", mimeType: "text/markdown",
        buffer: Buffer.from(title + "\n\n保留原参考答案，参见[来源指南][guide]。\n\n[guide]: " + guide) } },
    });
    expect(upload.ok(), await upload.text()).toBe(true);
    const jid = (await upload.json()).id;
    await expect.poll(async () =>
      (await (await page.request.get("/api/import/" + jid)).json()).result_items?.length,
    ).toBe(1);
    const current = (await (await page.request.get("/api/import/" + jid)).json()).result_items[0];
    await page.goto("/workspace/questions/" + current.id);
    await expect(page.getByRole("link", { name: "来源指南", exact: true })).toHaveAttribute("href", guide);
    await page.getByText("题目来源", { exact: true }).click();
    await expect(page.getByRole("link", { name: /Markdown 链接定义/ })).toHaveAttribute("href", /[?&]block=p001-b003/);
    await page.screenshot({ path: info.outputPath("markdown-reference-source.png") });
    const contentPath = "/content/" + current.id;
    const before = await (await page.request.get("/api" + contentPath)).json();
    await mutate(page, contentPath, "PATCH", { version: before.version, body: raw });
    const editsBefore = await (await page.request.get("/api" + contentPath + "/revisions")).json();
    await page.goto("/workspace/import/" + jid);
    await page.getByRole("button", { name: "逐题核对" }).click();
    await page.locator(".format-item").filter({ hasText: title }).click();
    const dialog = page.getByRole("dialog", { name: "原文与整理稿" });
    await dialog.getByRole("button", { name: "复查已入库题干排版" }).click();
    await dialog.getByText("查看将发送的内容").click();
    await expect(dialog).toContainText("def explain():");
    expect(fields).toEqual([]);
    await dialog.getByRole("button", { name: "确认发送复查" }).click();
    await expect(dialog).toContainText("为保留缩进添加代码围栏");
    expect(fields).toEqual([{ stem: raw }]);
    expect((await (await page.request.get("/api" + contentPath)).json()).body).toBe(raw);
    await dialog.screenshot({ path: info.outputPath("published-format-recheck.png") });
    await dialog.getByRole("button", { name: "采用排版并保存新版本" }).click();
    await expect(dialog).toContainText("已保存为新版本");
    const after = await (await page.request.get("/api" + contentPath)).json();
    expect(after.body).toBe(fence + "python\n" + raw + "\n" + fence);
    const editsAfter = await (await page.request.get("/api" + contentPath + "/revisions")).json();
    expect(editsAfter.items).toHaveLength(editsBefore.items.length + 1);
    expect(editsAfter.items[0].reason).toBe("format");
    expect(editsAfter.items[1].snapshot.body).toBe(raw);
    await expect(dialog.getByRole("button", { name: "采用排版并保存新版本" })).toHaveCount(0);
  } finally {
    await mutate(page, "/ai/config/roles", "PUT", { roles: original.roles });
    server.closeAllConnections();
    server.close();
  }
});
