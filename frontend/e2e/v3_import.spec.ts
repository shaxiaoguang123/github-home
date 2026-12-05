import { test, expect } from "@playwright/test";
import { createServer } from "node:http";
import { login, mutate, unique } from "./helpers";

// Only the vendor boundary is synthetic. Files, model requests, jobs, and storage use the application.
test("one authorization imports a file, audits it, generates only missing answers and protects references", async ({
  page,
  browserName,
}, info) => {
  let release!: () => void;
  const hold = new Promise<void>((resolve) => {
    release = resolve;
  });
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
    expect(new URL((await sent).url()).searchParams.has("budget")).toBe(false);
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
    release();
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
    await expect(page.getByLabel("导入进度")).toContainText("独立复核");
    await expect(page.getByLabel("导入进度")).toContainText("补充答案");
    await expect(
      page.getByText("答案草稿已生成 1 份，处理中 0 份。"),
    ).toBeVisible();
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
  } finally {
    release();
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
