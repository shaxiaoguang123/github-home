import { expect, test } from "@playwright/test";
import { create, login, mutate, unique } from "./helpers";

test("review controls pause, resume, reschedule and reset without deleting history", async ({
  page,
}) => {
  await login(page);
  const question = await create(page, "question", {
    title: unique("复习维护"),
    body: "用于验证FSRS维护控件。",
    answer: "保留的复习历史。",
  });
  await mutate(page, `/reviews/${question.id}`, "POST", {
    rating: 1,
    answer: "需要再复习",
    request_id: unique("review"),
  });

  await page.goto("/workspace/reviews");
  await page.getByRole("tab", { name: "全部卡片" }).click();
  const row = page.locator(".review-row").filter({ hasText: question.title });

  await row.getByRole("button", { name: "暂停", exact: true }).click();
  await expect(row).toContainText("已暂停");
  let review = await (
    await page.request.get("/api/reviews?scope=all&page_size=100")
  ).json();
  expect(
    review.items.find((item: { id: number }) => item.id === question.id)
      .review_suspended,
  ).toBe(true);

  await row.getByRole("button", { name: "恢复", exact: true }).click();
  await expect(row).not.toContainText("已暂停");
  const dueInstant = new Date(Date.now() + 3 * 86_400_000);
  const localDue = new Date(
    dueInstant.getTime() - dueInstant.getTimezoneOffset() * 60_000,
  )
    .toISOString()
    .slice(0, 16);
  await row.getByRole("button", { name: "调整复习日期" }).click();
  const schedule = page.getByRole("dialog", { name: "调整复习计划" });
  await schedule.getByLabel("下一次复习时间").fill(localDue);
  await schedule.getByRole("button", { name: "保存复习日期" }).click();
  await expect(schedule).toBeHidden();

  review = await (
    await page.request.get("/api/reviews?scope=all&page_size=100")
  ).json();
  const rescheduled = review.items.find(
    (item: { id: number }) => item.id === question.id,
  );
  expect(new Date(rescheduled.review_due).getTime()).toBeGreaterThan(
    Date.now() + 2 * 86_400_000,
  );

  await row.getByRole("button", { name: "调整复习日期" }).click();
  const resetDialog = page.getByRole("dialog", { name: "调整复习计划" });
  await resetDialog.locator("details summary").click();
  page.once("dialog", (dialog) => dialog.accept());
  await resetDialog.getByRole("button", { name: "确认重置" }).click();
  await expect(resetDialog).toBeHidden();
  review = await (
    await page.request.get("/api/reviews?scope=all&page_size=100")
  ).json();
  expect(
    review.items.find((item: { id: number }) => item.id === question.id),
  ).toMatchObject({ review_count: 0, review_suspended: false });
  const history = await (
    await page.request.get(`/api/reviews/${question.id}/history`)
  ).json();
  expect(history.total).toBe(1);
});
