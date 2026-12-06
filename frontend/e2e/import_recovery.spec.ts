import { expect, test, type Page } from "@playwright/test";
import { csrf, login, mutate, unique } from "./helpers";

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
  await expect(page.getByLabel("入库方式")).toHaveValue("link_existing");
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
