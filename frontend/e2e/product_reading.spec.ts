import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { create, csrf, login, mutate } from "./helpers";
import { evidencePath } from "./evidence";

test("private reading view copies code and opens then closes an attached image", async ({
  page,
}) => {
  await login(page);
  const upload = await page.request.post("/api/files", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "reading-image.png",
        mimeType: "image/png",
        buffer: fs.readFileSync(path.resolve("../tests/fixtures/generated/chinese.png")),
      },
    },
  });
  expect(upload.ok()).toBeTruthy();
  const attachment = await upload.json();
  const code = "int value = 42;\nstd::cout << value;";
  const note = await create(page, "note", {
    title: "阅读交互 " + Date.now(),
    body: `## 代码\n\n\`\`\`cpp\n${code}\n\`\`\`\n\n![阅读图片](/api/files/${attachment.id}/download)`,
  });
  for (const [width, height, theme] of [
    [1440, 900, "light"],
    [390, 844, "dark"],
  ] as const) {
    await page.setViewportSize({ width, height });
    await page.emulateMedia({ colorScheme: theme });
    await page.goto(`/workspace/editor/${note.id}?view=read`);
    await page.context().grantPermissions(
      ["clipboard-read", "clipboard-write"],
      { origin: new URL(page.url()).origin },
    );
    await page.getByRole("button", { name: "复制代码", exact: true }).click();
    await expect
      .poll(() => page.evaluate(() => navigator.clipboard.readText()))
      .toBe(code);
    const zoom = page.getByRole("button", { name: "放大图片", exact: true });
    await zoom.click();
    await expect(page.locator(".lightbox-image")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator(".lightbox-image")).toBeHidden();
    await expect(zoom).toBeFocused();
  }
});

test("six reading workflows use published fields, private evidence and distinct controls", async ({
  page,
}) => {
  await login(page);
  await mutate(page, "/settings", "PATCH", {
    modules: {
      articles: true,
      projects: true,
      notes: true,
      interviews: true,
      algorithms: true,
    },
  });
  const pub = { status: "published", visibility: "public" };
  const essay = await create(page, "article", {
    ...pub,
    title: "演示 · 如何阅读一次实验",
    body:
      "## 提出问题\n\n记录假设和对照条件。\n\n## 检查证据\n\n先阅读原始记录，再解释测量。\n\n" +
      "下一组实验需要保留同一组参数。\n\n".repeat(40),
  });
  const project = await create(page, "project", {
    ...pub,
    title: "演示 · 离线资料索引",
    body: "## 技术架构\n\n文档依次通过解析器、索引和查询引擎。\n\n## 验收结果\n\n用同一资料集核对召回。",
    extra: {
      project_status: "原型验证",
      tech_stack: ["Python", "SQLite"],
      summary: "将已核对的资料片段保存在本地。",
    },
  });
  const note = await create(page, "note", {
    title: "演示 · 线程同步笔记",
    body: "## 等待条件\n\n检查谓词后再处理事件。\n\n## 示例\n\n```cpp\nwhile (!ready) wait();\n```\n\n| 情况 | 动作 |\n| --- | --- |\n| 就绪 | 继续 |",
  });
  const algo = await create(page, "algorithm", {
    ...pub,
    title: "演示 · 第一个满足条件的位置",
    body: "给定一个已排序的数组，返回第一个大于等于目标的位置。",
    extra: {
      problem_number: "A-12",
      solutions: [
        {
          title: "半开区间",
          language: "Python",
          code: "while lo < hi:\n    mid = (lo + hi) // 2",
          approach: "保持左闭右开的候选区间。",
          time_complexity: "O(log n)",
          space_complexity: "O(1)",
        },
      ],
    },
  });
  const interview = await create(page, "interview", {
    title: "演示 · 并发面试复盘",
    body: "讨论了同步原语的取舍。",
    extra: {
      questions: "如何等待异步结果？",
      my_answers: "使用条件变量。",
      followups: "唤醒后需要再次检查什么？",
      weaknesses: "条件谓词的变化。",
    },
  });
  const summary = await (
    await mutate(page, `/interviews/${interview.id}/publish-summary`, "POST", {
      title: "演示 · 复盘摘要",
      body: "整理面试中学到的条件检查方法。",
    })
  ).json();
  const research = await (
    await mutate(page, "/research", "POST", {
      request_key: crypto.randomUUID(),
      question: "演示 · 文档定位怎样保留依据？",
      plan: ["怎样复核文字位置？"],
    })
  ).json();
  const source = await (
    await mutate(page, `/research/${research.id}/sources/excerpt`, "POST", {
      title: "演示材料 · 验收记录",
      body: "每个段落保留来源编号与页码。",
    })
  ).json();
  const version = (
    await (await page.request.get(`/api/research/${research.id}`)).json()
  ).version;
  const report = await (
    await mutate(page, `/research/${research.id}/notebook`, "POST", {
      version,
      source_ids: [source.id],
    })
  ).json();
  const routes = [
    ["project", `/projects/${project.id}`, "项目档案"],
    ["blog", `/blog/${essay.id}`, "提出问题"],
    ["note", `/workspace/editor/${note.id}?view=read`, "等待条件"],
    ["algorithm", `/algorithms/${algo.id}`, "题干"],
    ["interview", `/workspace/editor/${interview.id}?view=read`, "技术薄弱点"],
    [
      "report",
      `/workspace/editor/${report.id}?view=read`,
      "文档定位怎样保留依据",
    ],
  ];
  const matrix = !!process.env.MARGIN_READING_MATRIX;
  const sizes = matrix
    ? [
        [1920, 1080],
        [1440, 900],
        [1366, 768],
        [768, 1024],
        [390, 844],
      ]
    : [[390, 844]];
  const themes = matrix ? ["light", "dark"] : ["light"];
  const dir = evidencePath("content-reading");
  if (matrix) fs.mkdirSync(dir, { recursive: true });
  test.setTimeout(matrix ? 240000 : 90000);
  for (const theme of themes) {
    await page.evaluate((t) => localStorage.setItem("margin-theme", t), theme);
    await page.emulateMedia({
      colorScheme: theme as "light" | "dark",
      reducedMotion: "reduce",
    });
    for (const [width, height] of sizes) {
      await page.setViewportSize({ width, height });
      for (const [kind, url, label] of routes) {
        await page.goto(url);
        await expect(
          page.getByRole("heading", { name: new RegExp(label) }).first(),
        ).toBeVisible();
        if (kind === "algorithm") {
          const solution = page.locator(".algorithm-solution");
          await expect(solution.locator("pre")).not.toBeVisible();
          await solution.locator("summary").click();
          await expect(solution.locator("pre")).toContainText("    mid");
        }
        await expect(
          page.locator(".content-reading .prose").first(),
        ).toBeVisible();
        if (kind === "report")
          await expect(
            page.getByRole("heading", { name: /演示 · 文档定位怎样保留依据/ }),
          ).toHaveCount(1);
        if (kind === "project")
          await expect(page.getByText("Python · SQLite")).toBeVisible();
        if (kind === "blog")
          await expect(
            page.getByRole("progressbar", { name: "阅读进度" }),
          ).toBeVisible();
        if (kind === "report")
          await expect(
            page.getByRole("link", { name: /查看研究来源/ }),
          ).toHaveAttribute("href", `/workspace/research?run=${research.id}`);
        expect(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
        ).toBeTruthy();
        if (matrix) {
          await page.evaluate(() => document.fonts.ready);
          await page.screenshot({
            path: path.join(dir, `${width}-${theme}-${kind}.png`),
            animations: "disabled",
          });
        }
      }
    }
  }
  await page.getByRole("link", { name: /查看研究来源/ }).click();
  await expect(page).toHaveURL(new RegExp("run=" + research.id));
  await expect(
    page.getByText("演示材料 · 验收记录", { exact: true }).first(),
  ).toBeVisible();
  await page.goto(`/interviews/${summary.id}`);
  await expect(page.getByRole("heading", { name: "面试复盘" })).toBeVisible();
  await expect(page.getByText("如何等待异步结果？")).toHaveCount(0);
  await page.goto(`/workspace/editor/${note.id}`);
  await page
    .locator(".cm-content")
    .first()
    .fill("## 新版笔记\n\n重新记录判断条件。");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/content/${note.id}`)).json()).body,
    )
    .toContain("新版笔记");
  await page.getByRole("button", { name: "历史版本" }).click();
  await page.getByText("与当前版本比较").last().click();
  await expect(page.locator(".revision-columns").first()).toContainText(
    "## 等待条件",
  );
  await expect(page.locator(".revision-columns").first()).toContainText(
    "## 新版笔记",
  );
  await page.getByRole("button", { name: "恢复此版本" }).last().click();
  await expect(page.locator(".cm-content").first()).toContainText("等待条件");
});

for (const length of [50000, 200000]) {
  test(`large Markdown · ${length} characters keep source editing responsive and original line endings`, async ({
    page,
  }) => {
    await login(page);
    const paragraph =
      "观测时保留原始记录、采样条件和来源页码。".repeat(6) + "\r\n\r\n";
    const raw =
      "开头🍃\r\n\n## 结果\r\n\r\n" +
      paragraph.repeat(Math.ceil(length / paragraph.length)) +
      "\n| 样本 | 次数 |\n| --- | --- |\n| 演示 | 3 |\n\n$x^2$\n\n```mermaid\ngraph LR\nA-->B\n```";
    const note = await create(page, "note", {
      title: "演示 · 大文档验收",
      body: raw,
    });
    const start = Date.now();
    await page.goto("/workspace/editor/" + note.id);
    const region = page.getByRole("group", { name: "Markdown 正文编辑区" });
    await expect(
      region.getByRole("button", { name: "左右分栏", exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    const line = region.locator(".cm-line").first();
    await expect(line).toContainText("开头");
    const ready = Date.now() - start;
    await line.click();
    const inputStart = Date.now();
    await page.keyboard.insertText("Ω");
    await expect(line).toContainText("Ω");
    const input = Date.now() - inputStart;
    await page.getByRole("button", { name: "保存", exact: true }).click();
    const saved = async () =>
      (await (await page.request.get("/api/content/" + note.id)).json())
        .body as string;
    await expect.poll(saved).toContain("Ω");
    expect((await saved()).replace("Ω", "")).toBe(raw);
    const renderStart = Date.now();
    await region.getByRole("button", { name: "预览模式", exact: true }).click();
    await expect(region.locator(".prose table td").first()).toHaveText("演示");
    await expect(region.locator(".katex")).toHaveCount(1);
    await expect(region.locator(".mermaid-diagram svg")).toHaveCount(1);
    await test
      .info()
      .attach("large-document-observation", {
        body: JSON.stringify({
          chars: raw.length,
          ready_ms: ready,
          input_to_dom_ms: input,
          preview_including_mermaid_ms: Date.now() - renderStart,
        }),
        contentType: "application/json",
      });
  });
}
