import { test, expect, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { createServer } from "node:http";
import AxeBuilder from "@axe-core/playwright";
import { create, login, mutate, unique } from "./helpers";

async function brief(page: Page, question: string) {
  await page.goto("/workspace/research");
  await page.getByRole("button", { name: "新建研究", exact: true }).click();
  await page.getByLabel("研究问题", { exact: true }).fill(question);
  await page.getByRole("button", { name: "保存研究计划" }).click();
  await expect(
    page.getByRole("heading", { name: question, exact: true }),
  ).toBeVisible();
}

async function excerpt(page: Page, title: string, body: string) {
  await page.getByLabel("资料来源", { exact: true }).selectOption("excerpt");
  await page.getByLabel("摘录标题").fill(title);
  await page.getByLabel("摘录原文").fill(body);
  await page.getByRole("button", { name: "加入摘录", exact: true }).click();
  await expect(page.getByLabel("采用 " + title)).toBeChecked();
}

test("build a private source notebook and follow up without a model", async ({
  page,
}) => {
  await login(page);
  const title = unique("归还连接"),
    stored = await create(page, "note", {
      title,
      body: "连接池在任务结束时回收连接。",
    });
  await brief(page, "哪些变化会影响连接池的等待时间？");
  await page.getByLabel("资料关键词").fill(title);
  await page.getByRole("button", { name: "本地检索" }).click();
  await page
    .getByRole("article")
    .filter({ hasText: title })
    .getByRole("button", { name: "加入来源" })
    .click();
  await expect(page.getByLabel("采用 " + title)).toBeChecked();
  await page.getByRole("button", { name: "仅保存资料笔记" }).click();
  const edit = page.getByRole("link", { name: "打开私有笔记" });
  await expect(edit).toBeVisible();
  const id = (await edit.getAttribute("href"))?.split("/").pop();
  const note = await (await page.request.get("/api/content/" + id)).json();
  expect(note.visibility).toBe("private");
  expect(note.body).toContain(stored.body);
  await page.getByRole("button", { name: "继续追研" }).click();
  await page.getByLabel("研究问题", { exact: true }).fill("如何测量连接等待？");
  await page.getByRole("button", { name: "保存研究计划" }).click();
  await expect(
    page.getByRole("link", { name: "查看上一次研究" }),
  ).toBeVisible();
  await expect(page.getByLabel("采用 " + title)).toBeChecked();
});

for (const [width, height, theme] of [
  [1440, 900, "light"],
  [390, 844, "dark"],
  [1440, 900, "dark"],
  [390, 844, "light"],
] as const) {
  test(`approved research uses exact sources and resolves a Unicode citation at ${width} ${theme}`, async ({
    page,
  }) => {
    const body = "🧭 实验记录：减少锁粒度后，等待时间从八毫秒降到三毫秒。";
    const quote = "等待时间从八毫秒降到三毫秒";
    const stages: string[] = [];
    const testPause = width === 390 && theme === "dark";
    const testPartial = width === 390 && theme === "light";
    let proceed!: () => void;
    const wait = new Promise<void>((resolve) => {
      proceed = resolve;
    });
    const server = createServer((req, res) => {
      const data: Buffer[] = [];
      req.on("data", (chunk) => data.push(chunk));
      req.on("end", async () => {
        try {
          const request = JSON.parse(Buffer.concat(data).toString());
          const unit = JSON.parse(request.messages.at(-1).content[0].text);
          stages.push(unit.stage);
          if (unit.stage === (testPartial ? "synthesis" : "extract"))
            await wait;
          const result =
            unit.stage === "extract"
              ? {
                  findings: [
                    {
                      statement: "样例记录了等待时间下降。",
                      quote,
                      source_id: unit.sources[0].id,
                    },
                  ],
                  gaps: [],
                }
              : {
                  sections: [
                    {
                      title: "等待时间的变化",
                      interpretation: "记录支持本次样例中的下降。",
                      finding_ids: [unit.findings[0].id],
                    },
                  ],
                  gaps: ["尚缺其他负载的数据。"],
                };
          res.writeHead(200, { "content-type": "application/json" });
          res.end(
            JSON.stringify({
              id: "fixture",
              object: "chat.completion",
              created: 1,
              model: "loopback",
              choices: [
                {
                  index: 0,
                  finish_reason: "stop",
                  message: {
                    role: "assistant",
                    content: JSON.stringify(result),
                  },
                },
              ],
              usage: {
                prompt_tokens: 3,
                completion_tokens: 5,
                total_tokens: 8,
              },
            }),
          );
        } catch {
          res.writeHead(400);
          res.end();
        }
      });
    });
    await new Promise<void>((r) => server.listen(0, "127.0.0.1", r));
    try {
      await page.setViewportSize({ width, height });
      await page.addInitScript(
        (t) => localStorage.setItem("margin-theme", t),
        theme,
      );
      await login(page);
      const port = server.address();
      if (!port || typeof port === "string")
        throw new Error("Expected TCP port");
      const config = {
        source: "json",
        text: JSON.stringify({
          schema_version: 1,
          providers: [
            {
              id: "research-test",
              name: "研究替身",
              protocol: "openai_compatible",
              base_url: `http://127.0.0.1:${port.port}/v1`,
              credential_ref: "none",
            },
          ],
          models: [
            {
              id: "research-test",
              provider_id: "research-test",
              model_id: "loopback",
            },
          ],
          roles: {},
        }),
        conflict: "update",
      };
      const preview = await (
        await mutate(page, "/ai/config/preview", "POST", config)
      ).json();
      await mutate(page, "/ai/config/confirm", "POST", {
        ...config,
        preview_hash: preview.preview_hash,
      });
      await brief(page, "缩小锁范围后，等待时间如何变化？");
      await excerpt(page, "锁等待采样", body);
      await excerpt(page, "本次不发送", "只保存在本机的合成样例。");
      await page.getByLabel("采用 本次不发送").uncheck();
      await page.getByLabel("研究模型").selectOption("research-test");
      await page.reload();
      await expect(page.getByLabel("采用 本次不发送")).not.toBeChecked();
      await expect(page.getByLabel("研究模型")).toHaveValue("research-test");
      await page.getByRole("button", { name: "预览发送范围" }).click();
      const modal = page.getByRole("dialog", { name: "确认发送范围" });
      await expect(modal).toContainText("loopback");
      await modal.getByText("锁等待采样", { exact: true }).click();
      await expect(modal.locator("pre")).toHaveText(body);
      await expect(modal).not.toContainText("本次不发送");
      await mkdir("../tmp/research-ui/screens", { recursive: true });
      await modal.screenshot({
        path: `../tmp/research-ui/screens/scope-${width}-${theme}.png`,
      });
      expect(stages).toHaveLength(0);
      if (width === 1440 && theme === "dark") {
        const id = new URL(page.url()).searchParams.get("run");
        await mutate(page, `/research/${id}/sources/excerpt`, "POST", {
          title: "另一个窗口的资料",
          body: "另一份本地合成样例。",
        });
        const rejected = page.waitForResponse(
          (r) => r.url().endsWith("/start") && r.status() === 409,
        );
        await modal.getByRole("button", { name: "确认发送并开始" }).click();
        await rejected;
        await expect(modal).toHaveCount(0);
        expect(stages).toHaveLength(0);
        await page.getByLabel("采用 另一个窗口的资料").uncheck();
        await page.getByRole("button", { name: "预览发送范围" }).click();
        await expect(modal).not.toContainText("另一个窗口的资料");
      }
      const seen = page.waitForRequest((r) =>
        r.url().includes("/events?after="),
      );
      await modal.getByRole("button", { name: "确认发送并开始" }).click();
      await seen;
      await expect.poll(() => stages.length).toBe(testPartial ? 2 : 1);
      await page.reload();
      await expect(
        page.getByRole("region", { name: "任务进度" }),
      ).toBeVisible();
      if (testPause || testPartial) {
        await page.getByRole("button", { name: "暂停任务" }).click();
        await expect(
          page.getByRole("region", { name: "任务进度" }),
        ).toContainText("已暂停");
        if (testPartial) {
          await page
            .getByRole("button", { name: "取消任务", exact: true })
            .click();
          await page.getByRole("button", { name: "确认取消" }).click();
          await page.getByRole("button", { name: "整理已核验的发现" }).click();
        } else {
          await page.getByRole("button", { name: "继续任务" }).click();
        }
      }
      proceed();
      const report = page.getByRole("heading", {
        name: "研究报告",
        exact: true,
      });
      await expect(report).toBeVisible({ timeout: 30000 });
      const citation = page.getByRole("button", {
        name: testPartial ? "核对 F1.1 原文" : "定位引用 F1.1",
      });
      await citation.click();
      const src = page.getByRole("dialog", { name: "锁等待采样" });
      await expect(src.locator("mark")).toHaveText(quote);
      await mkdir("../tmp/research-ui/screens", { recursive: true });
      await src.screenshot({
        path: `../tmp/research-ui/screens/citation-${width}-${theme}.png`,
      });
      await page.keyboard.press("Escape");
      await expect(citation).toBeFocused();
      await page.getByRole("button", { name: "保存为私有笔记" }).click();
      await expect(
        page.getByRole("link", { name: "打开私有笔记" }),
      ).toBeVisible();
      await page.locator(".rs-log summary").click();
      await expect(page.locator(".rs-log")).toContainText(
        testPartial ? "已保留部分结果" : "已核对报告引文",
      );
      expect(stages).toEqual(
        testPause
          ? ["extract", "extract", "synthesis"]
          : ["extract", "synthesis"],
      );
      await expect(page.locator("body")).not.toContainText(
        "页面遇到了一点问题",
      );
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth + 1,
        ),
      ).toBe(true);
      await expect(
        page.getByRole("button", { name: /本次不发送.*未纳入本次研究/ }),
      ).toBeVisible();
      await page.evaluate(() =>
        window.scrollTo({ top: 0, behavior: "instant" }),
      );
      const accessibility = await new AxeBuilder({ page })
        .include(".research-page")
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();
      expect(
        accessibility.violations.map((v) => [
          v.id,
          v.nodes.map((n) => n.target),
        ]),
      ).toEqual([]);
      await page.screenshot({
        path: `../tmp/research-ui/screens/report-${width}-${theme}.png`,
        animations: "disabled",
      });
      if (width === 1440 && theme === "light") {
        await page.getByRole("button", { name: "继续追研" }).click();
        await page
          .getByLabel("研究问题", { exact: true })
          .fill("较小预算能否完成？");
        await page.getByRole("button", { name: "保存研究计划" }).click();
        await page.getByLabel("研究模型").selectOption("research-test");
        await page.getByLabel("Token 预算").fill("256");
        await page.getByRole("button", { name: "预览发送范围" }).click();
        await page.getByRole("button", { name: "确认发送并开始" }).click();
        await expect(page.getByText(/剩余预算不足以执行下一步/)).toBeVisible();
        expect(stages).toEqual(["extract", "synthesis"]);
      }
    } finally {
      proceed();
      await new Promise<void>((r) => server.close(() => r()));
    }
  });
}
