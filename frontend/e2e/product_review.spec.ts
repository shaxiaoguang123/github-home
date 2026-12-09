import { expect, test } from "@playwright/test";
import { mkdir, readFile } from "node:fs/promises";
import { evidencePath } from "./evidence";
import { csrf, login } from "./helpers";

test("校对跨页题干、恢复选择、核对批次并只练本次入库题目", async ({ page }) => {
  test.setTimeout(180_000);
  await login(page);
  await page.goto("/workspace/import");
  const upload = page.waitForResponse(
    (r) => r.url().endsWith("/api/import") && r.request().method() === "POST",
  );
  await page.getByLabel("上传资料").setInputFiles({
    name: "两页练习资料.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.concat([
      await readFile("../tests/fixtures/generated/review-spread.pdf"),
      Buffer.from("\n% run " + Date.now()),
    ]),
  });
  const { id } = await (await upload).json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).status,
    )
    .toBe("ready");
  await page
    .locator(".import-row")
    .filter({ hasText: "两页练习资料.pdf" })
    .first()
    .getByRole("button", { name: "校对与拆分" })
    .click();
  await page
    .getByRole("button", { name: "智能拆题与复核", exact: true })
    .click();
  await page.getByRole("button", { name: "手动分配原文" }).click();
  const unassigned = page.getByRole("combobox", { name: /未归属原文/ });
  await unassigned.selectOption({ index: 1 });
  await page.getByRole("button", { name: "以此块拆出新题" }).click();
  await unassigned.selectOption({ index: 1 });
  await page.getByRole("button", { name: "接到本题题干" }).click();
  await expect(page.getByLabel("阅读页码")).toHaveValue("2");
  await unassigned.selectOption({ index: 1 });
  await page.getByRole("button", { name: "接到本题答案" }).click();
  // Simulate the extractor also assigning the next question as part of this answer.
  await unassigned.selectOption({ index: 1 });
  await page.getByRole("button", { name: "接到本题答案" }).click();
  await page.getByText("答案原文 · 2 块", { exact: true }).click();
  const extra = page
    .locator(".sr-answer-blocks li")
    .filter({ hasText: "Which key opens search?" });
  const editor = page.locator("#review-editor .cm-content");
  await page.getByLabel("阅读页码").selectOption("1");
  await extra.getByRole("button", { name: /定位第 2 页/ }).click();
  await expect(page.getByLabel("阅读页码")).toHaveValue("2");
  await expect(page.locator(".document-selection")).toHaveText(
    "Which key opens search?",
  );
  await expect(
    page.locator('[data-source-block="p002-b003"]').first(),
  ).toBeInViewport();
  await expect(page.locator(".document-sheet polygon.selected")).toHaveCount(1);
  const remove = extra.getByRole("button", { name: /移出答案/ });
  const undo = extra.getByRole("button", { name: /撤销移出/ });
  await remove.click();
  await expect(editor).not.toContainText("Which key opens search?");
  const original = page.locator(".sr-answer-blocks li").first();
  await original.getByRole("button", { name: /移出答案/ }).click();
  await expect(editor).toHaveCount(0);
  await original.getByRole("button", { name: /撤销移出/ }).click();
  await expect(editor).toBeVisible();
  await undo.click();
  await expect(editor).toContainText("Which key opens search?");
  // Use the editor’s selection and text input. DOM fill can add a trailing CodeMirror line.
  await editor.click();
  await editor.press("ControlOrMeta+a");
  await page.keyboard.insertText("人工整理的 **恢复步骤**");
  await remove.click();
  await expect(page.getByRole("button", { name: /移出答案/ })).toBeDisabled();
  await editor.click();
  await editor.press("ControlOrMeta+a");
  await page.keyboard.insertText("保留撤下之后的新编辑");
  await undo.click();
  await expect(editor).toHaveText("保留撤下之后的新编辑");
  await remove.click();
  await expect(editor).toHaveText("保留撤下之后的新编辑");
  await unassigned.selectOption({ index: 1 });
  await page.getByRole("button", { name: "以此块拆出新题" }).click();
  await expect(
    page.getByText("无原始答案，可直接入库或从原文分配答案块。"),
  ).toBeVisible();
  await page.getByRole("button", { name: "保存复核修改" }).click();
  await expect(page.getByText("已同步", { exact: true })).toBeVisible();
  const saved = await (
    await page.request.get(`/api/v2/import/${id}/review`)
  ).json();
  expect(saved.drafts[0]).toMatchObject({
    answer_block_ids: ["p002-b002"],
    answer: "保留撤下之后的新编辑",
  });
  await page.getByRole("button", { name: "文字拆分预览", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "还没有文字拆分草稿" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "前往复核队列" }).click();
  await expect(
    page.getByRole("heading", { name: "复核队列 2", exact: true }),
  ).toBeVisible();
  await page.getByLabel("入库方式").selectOption("create_question");
  await page.getByLabel("全选当前结果", { exact: false }).check();
  await page.getByRole("button", { name: "上一道草稿" }).click();
  await page
    .getByLabel("题目", { exact: true })
    .fill("How can my note be recovered after closing?");
  // Moving between views of this document must retain the local review draft
  // without presenting the guard for leaving a different document.
  await page.getByRole("button", { name: "文字校对", exact: true }).click();
  await expect(
    page.getByRole("dialog", { name: "离开编辑页面？" }),
  ).toHaveCount(0);
  await expect(page).toHaveURL(/[?&]tab=correct(?:&|$)/);
  await page
    .getByRole("button", { name: "智能拆题与复核", exact: true })
    .click();
  await expect(page.getByLabel("题目", { exact: true })).toHaveValue(
    "How can my note be recovered after closing?",
  );
  page.once("dialog", (d) => d.accept());
  await expect(page).toHaveURL(/[?&]tab=smart(?:&|$)/);
  await page.reload();
  await expect(page).toHaveURL(/[?&]tab=smart(?:&|$)/);
  await expect(page.getByLabel("题目", { exact: true })).toHaveValue(
    "How can my note be recovered after closing?",
  );
  await expect(
    page.getByRole("button", { name: "确认入库（2）" }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "保存复核修改" }).click();
  // A renamed title can match an existing question only after the server rechecks it.
  await expect(page.getByText("已同步", { exact: true })).toBeVisible();
  await page.getByLabel("入库方式").selectOption("create_question");
  const folder = evidencePath("screenshots", "product-review");
  await mkdir(folder, { recursive: true });
  for (const [width, height] of [
    [1920, 1080],
    [1440, 900],
    [1366, 768],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    for (const theme of ["light", "dark"] as const) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.evaluate(
        (t) => localStorage.setItem("margin-theme", t),
        theme,
      );
      await page.reload();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(
        page.getByRole("button", { name: "确认入库（2）" }),
      ).toBeEnabled();
      await page
        .locator(".document-sheet img")
        .evaluate((el) => (el as HTMLImageElement).decode());
      await page.evaluate(() => window.scrollTo(0, 0));
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
        .toBeLessThanOrEqual(width);
      await page.screenshot({
        path: folder + "/" + width + "-" + theme + ".png",
      });
      if (width === 390) {
        await page.getByRole("link", { name: "编辑草稿", exact: true }).click();
        await expect(page.getByLabel("题目", { exact: true })).toBeInViewport();
      }
    }
  }
  await page.getByRole("button", { name: "确认入库（2）" }).click();
  const confirm = page.getByRole("dialog");
  await expect(confirm).toContainText("新建题目");
  await expect(confirm).toContainText("2 条");
  await confirm.getByRole("button", { name: "确认处理所选草稿" }).click();
  const practice = page.getByRole("button", { name: "练习本次导入的 2 道题" });
  await expect(practice).toBeVisible();
  const record = await (await page.request.get("/api/import/" + id)).json();
  const question = record.result_items.find(
    (item: { title: string }) => item.title === "Which key opens search?",
  );
  await page.getByRole("link", { name: "Which key opens search?" }).click();
  await expect(page).toHaveURL(new RegExp("item=" + question.id));
  await page.getByText("题目来源", { exact: true }).click();
  await page.getByRole("link", { name: "题干原文" }).click();
  await expect(page.locator(".document-selection")).toHaveText(
    "Which key opens search?",
  );
  await page.getByRole("link", { name: "返回题目" }).click();
  await expect(page).toHaveURL(new RegExp("item=" + question.id));
  await page.goto("/workspace/import/" + id);
  await practice.click();
  await expect(page).toHaveURL(/practice\?session=\d+/);
  const session = new URL(page.url()).searchParams.get("session");
  const actual = await (
    await page.request.get("/api/practice/" + session)
  ).json();
  expect(actual.question_ids.sort()).toEqual(record.result_ids.sort());
});

test("合并误拆的题时保留双方的题干和答案归属", async ({ page }) => {
  await login(page);
  const idSuffix = Date.now();
  const first = "What is a revision? " + idSuffix;
  const second = "Which information does it retain?";
  const lines = [
    first,
    "Answer: A historical snapshot.",
    second,
    "Answer: Source and time.",
  ];
  const upload = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "误拆回归.txt",
        mimeType: "text/plain",
        buffer: Buffer.from(lines.join("\n")),
      },
    },
  });
  const { id } = await upload.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).status,
    )
    .toBe("ready");
  await page.goto("/workspace/import/" + id);
  await page
    .getByRole("button", { name: "智能拆题与复核", exact: true })
    .click();
  await page.getByRole("button", { name: "手动分配原文" }).click();
  const free = page.getByRole("combobox", { name: /未归属原文/ });
  for (let i = 0; i < 2; i++) {
    await free.selectOption({ index: 1 });
    await page.getByRole("button", { name: "以此块拆出新题" }).click();
    await free.selectOption({ index: 1 });
    await page.getByRole("button", { name: "接到本题答案" }).click();
  }
  await page.getByText("调整原文归属", { exact: true }).click();
  await page
    .getByLabel("目标草稿", { exact: true })
    .selectOption({ label: first });
  await page.getByRole("button", { name: "将整题合并至目标" }).click();
  await page.getByRole("button", { name: "保存复核修改" }).click();
  await expect
    .poll(async () => {
      const { drafts } = await (
        await page.request.get(`/api/v2/import/${id}/review`)
      ).json();
      return drafts.map(
        (d: {
          question_block_ids: string[];
          answer_block_ids: string[];
          answer: string;
        }) => [d.question_block_ids, d.answer_block_ids, d.answer],
      );
    })
    .toEqual([
      [
        ["p001-b001", "p001-b003"],
        ["p001-b002", "p001-b004"],
        lines[1] + "\n" + lines[3],
      ],
    ]);
});
