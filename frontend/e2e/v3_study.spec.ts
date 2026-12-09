import { expect, test } from "@playwright/test";
import { login, mutate, unique } from "./helpers";

test("study page edits a completed session and saves a daily reflection", async ({
  page,
}) => {
  await login(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto("/workspace/study");

  const originalTitle = unique("专注记录");
  const correctedTitle = unique("修正后的主题");
  await page.getByLabel("这次专注什么", { exact: true }).fill(originalTitle);
  await page.getByRole("button", { name: "开始专注", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "结束学习", exact: true }),
  ).toBeEnabled();
  const started = await (await page.request.get("/api/study/active")).json();
  await page.getByRole("button", { name: "结束学习", exact: true }).click();
  // Keep the corrected session end in the past while exercising the UI.
  await mutate(page, `/study/${started.id}`, "PATCH", {
    started_at: new Date(Date.now() - 30 * 60_000).toISOString(),
    elapsed_seconds: 0,
  });

  const record = page
    .locator(".study-record")
    .filter({ hasText: originalTitle });
  await expect(record).toContainText("已结束");
  await record.getByRole("button", { name: "修正学习记录" }).click();
  const correction = page.getByRole("dialog", { name: "修正学习记录" });
  await correction.getByLabel("学习主题").fill(correctedTitle);
  await correction.getByLabel("实际学习分钟").fill("2.5");
  await correction.getByLabel("记录备注").fill("已核对实际学习时间");
  await correction.getByRole("button", { name: "保存修正" }).click();
  const studies = await (await page.request.get("/api/study")).json();
  expect(
    studies.items.find((item: { id: number }) => item.id === started.id),
  ).toMatchObject({
    title: correctedTitle,
    elapsed_seconds: 150,
    note: "已核对实际学习时间",
  });

  const date = await page.getByLabel("复盘日期", { exact: true }).inputValue();
  const reflection = unique("今天完成了计划复盘");
  const editor = page.locator(
    '.markdown-editor .cm-content[aria-label="每日复盘"]',
  );
  await editor.click();
  await page.keyboard.type(reflection);
  const saved = page.waitForResponse(
    (response) =>
      response.url().includes(`/api/study/reflections/${date}`) &&
      response.request().method() === "PUT",
  );
  await page.getByRole("button", { name: "保存复盘", exact: true }).click();
  expect((await saved).ok()).toBeTruthy();
  const stored = await (
    await page.request.get(`/api/study/reflections?start=${date}&end=${date}`)
  ).json();
  expect(stored.items[0]).toMatchObject({ date, body: reflection });
  await page.reload();
  await expect(editor).toContainText(reflection);
});
