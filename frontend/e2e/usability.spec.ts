import { expect, test } from "@playwright/test";
import fs from "node:fs/promises";
import { login, unique } from "./helpers";

const clockSeconds = (value: string) => {
  const parts = value.trim().split(":").map(Number);
  expect(parts).toHaveLength(3);
  return parts[0] * 3600 + parts[1] * 60 + parts[2];
};

test("timer UI · real ticks, pause/resume, reload, stop and CSV download", async ({
  page,
}) => {
  await login(page);
  await page.getByRole("button",{name:"计划",exact:true}).click();
  await page.getByRole("link", { name: "专注与复盘", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "专注与复盘", exact: true }),
  ).toBeVisible();
  const title = unique("UI 专注计时");
  const clock = page.getByLabel("累计学习时间", { exact: true });
  const readActive = async () => {
    const response = await page.request.get("/api/study/active");
    expect(response.ok()).toBeTruthy();
    return response.json();
  };
  const before = await (await page.request.get("/api/analytics")).json();
  await page.getByLabel("这次专注什么", { exact: true }).fill(title);
  await page.getByRole("button", { name: "开始专注", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "暂停计时", exact: true }),
  ).toBeEnabled();
  const started = await readActive();
  expect(started).toMatchObject({ title, status: "running" });

  // Observe real wall-clock ticks. No clock mocking or API mutations.
  await expect
    .poll(async () => clockSeconds(await clock.innerText()), { timeout: 8000 })
    .toBeGreaterThanOrEqual(2);
  await page.getByRole("button", { name: "暂停计时", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "继续学习", exact: true }),
  ).toBeEnabled();
  await expect(page.getByText("TAKE A BREATH", { exact: true })).toBeVisible();
  const paused = await readActive();
  expect(paused).toMatchObject({ id: started.id, status: "paused" });
  expect(paused.current_seconds).toBeGreaterThanOrEqual(2);
  await expect
    .poll(async () => clockSeconds(await clock.innerText()))
    .toBe(paused.current_seconds);
  const pausedClock = await clock.innerText();
  await page.waitForTimeout(1250);
  await expect(clock).toHaveText(pausedClock);
  expect((await readActive()).current_seconds).toBe(paused.current_seconds);

  await page.reload();
  await expect(
    page.getByRole("button", { name: "继续学习", exact: true }),
  ).toBeEnabled();
  await expect(clock).toHaveText(pausedClock);
  expect(await readActive()).toMatchObject({
    id: started.id,
    status: "paused",
    current_seconds: paused.current_seconds,
  });
  await page.getByRole("button", { name: "继续学习", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "暂停计时", exact: true }),
  ).toBeEnabled();
  await expect(
    page.getByText("FOCUS IN PROGRESS", { exact: true }),
  ).toBeVisible();
  await expect
    .poll(async () => clockSeconds(await clock.innerText()), { timeout: 8000 })
    .toBeGreaterThanOrEqual(paused.current_seconds + 2);
  const beforeReload = clockSeconds(await clock.innerText());

  await page.reload();
  await expect(
    page.getByRole("button", { name: "暂停计时", exact: true }),
  ).toBeEnabled();
  const resumed = await readActive();
  expect(resumed).toMatchObject({ id: started.id, status: "running" });
  expect(resumed.current_seconds).toBeGreaterThanOrEqual(
    paused.current_seconds + 2,
  );
  // Browser extrapolation and the server each floor partial seconds; allow
  // that one-second display boundary while requiring the persisted total.
  expect(clockSeconds(await clock.innerText())).toBeGreaterThanOrEqual(
    beforeReload - 1,
  );
  await page.getByRole("button", { name: "结束学习", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "开始专注", exact: true }),
  ).toBeEnabled();
  const record = page.locator(".study-record").filter({ hasText: title });
  await expect(record).toContainText("已结束");
  expect(await readActive()).toBeNull();
  const records = await (await page.request.get("/api/study")).json();
  const saved = records.items.find(
    (item: { id: number }) => item.id === started.id,
  );
  expect(saved).toMatchObject({ title, status: "ended" });
  expect(saved.elapsed_seconds).toBeGreaterThanOrEqual(
    paused.current_seconds + 2,
  );
  const after = await (await page.request.get("/api/analytics")).json();
  expect(after.summary.today_seconds).toBeGreaterThanOrEqual(
    before.summary.today_seconds + saved.elapsed_seconds,
  );

  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出记录", exact: true }).click();
  const download = await downloaded;
  expect(download.suggestedFilename()).toBe("study-records.csv");
  const file = await download.path();
  expect(file).toBeTruthy();
  const csv = await fs.readFile(file!, "utf8");
  expect(csv).toContain(title);
  expect(csv).toContain("started_at,ended_at,seconds");
});
