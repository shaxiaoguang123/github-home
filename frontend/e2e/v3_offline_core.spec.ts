import { expect, test } from "@playwright/test";
import { create, fillEditor, login, mutate, unique } from "./helpers";

test("notes, practice and plans work while non-local browser requests are blocked", async ({
  page,
  baseURL,
}) => {
  if (!baseURL) throw new Error("E2E base URL is required");
  const appOrigin = new URL(baseURL).origin;
  const externalOrigins = new Set<string>();
  await page.route("**/*", async (route) => {
    const origin = new URL(route.request().url()).origin;
    if (origin === appOrigin) return route.continue();
    externalOrigins.add(origin);
    return route.abort();
  });

  await login(page);
  await expect(
    page.evaluate(async () => {
      try {
        await fetch("https://offline.invalid");
        return false;
      } catch {
        return true;
      }
    }),
  ).resolves.toBe(true);
  await expect
    .poll(() => [...externalOrigins])
    .toEqual(["https://offline.invalid"]);

  await page.goto("/workspace/notebooks");
  const folder = unique("断网目录");
  const note = unique("断网笔记");
  await page.getByRole("button", { name: "新建文件夹" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill(folder);
  await page.getByRole("dialog").getByRole("button", { name: "确定" }).click();
  await page.getByRole("button", { name: "新建文档" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill(note);
  await page.getByRole("dialog").getByRole("button", { name: "确定" }).click();
  const editor = page.locator(".v3-document");
  await editor.fill("外网不可用时仍可保存的本地笔记。");
  await expect(page.getByText(/已保存/).first()).toBeVisible();
  await page.reload();
  await expect(editor).toContainText("外网不可用时仍可保存的本地笔记。");

  const question = await create(page, "question", {
    title: unique("断网刷题"),
    body: "本地题库中的练习题。",
    answer: "本地参考答案。",
    status: "published",
  });
  await mutate(page, `/reviews/${question.id}`, "POST", {
    rating: 1,
    answer: "本地复习记录。",
    request_id: unique("离线复习"),
  });
  await page.goto("/workspace/reviews");
  await page.getByRole("tab", { name: "全部卡片" }).click();
  const reviewRow = page
    .locator(".review-row")
    .filter({ hasText: question.title });
  await reviewRow.getByRole("button", { name: "开始复习" }).click();
  const reviewDialog = page.getByRole("dialog", { name: question.title });
  await reviewDialog.getByRole("button", { name: "显示答案" }).click();
  const savedRating = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/api/reviews/${question.id}`) &&
      response.request().method() === "POST",
  );
  await reviewDialog.getByRole("button", { name: /完全忘记/ }).click();
  expect((await savedRating).ok()).toBeTruthy();
  await expect(reviewDialog).toBeHidden();
  const history = await (
    await page.request.get(`/api/reviews/${question.id}/history`)
  ).json();
  expect(history.total).toBe(2);

  const today = new Date().toISOString().slice(0, 10);
  const tomorrow = new Date(Date.now() + 86_400_000).toISOString().slice(0, 10);
  const planTitle = unique("断网学习计划");
  await page.goto("/workspace/plans");
  await page.getByRole("tab", { name: /^短期计划/ }).click();
  await page.getByRole("button", { name: "新建计划", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "新建学习计划" });
  await dialog.getByLabel("计划标题", { exact: true }).fill(planTitle);
  await dialog.getByLabel("计划类型", { exact: true }).selectOption("short");
  await dialog.getByLabel("周期", { exact: true }).selectOption("每周");
  await dialog.getByLabel("开始日期", { exact: true }).fill(today);
  await dialog
    .getByLabel("截止日期", { exact: true })
    .fill(new Date(Date.now() + 7 * 86_400_000).toISOString().slice(0, 10));
  await fillEditor(page, "离线时创建的本地学习计划。");
  await dialog.getByRole("button", { name: "保存计划", exact: true }).click();
  await expect(dialog).toBeHidden();
  const plan = (await (await page.request.get("/api/plans")).json()).items.find(
    (item: { title: string }) => item.title === planTitle,
  );
  expect(plan).toBeTruthy();
  await page
    .locator(".plan-card")
    .filter({
      has: page.getByRole("heading", { name: planTitle, exact: true }),
    })
    .getByRole("link", { name: "查看任务", exact: true })
    .click();

  const taskTitle = unique("断网计划任务");
  await page.getByRole("button", { name: "新建任务", exact: true }).click();
  const taskDialog = page.getByRole("dialog", { name: "新建学习任务" });
  await taskDialog.getByLabel("任务标题", { exact: true }).fill(taskTitle);
  await taskDialog
    .getByLabel("关联计划", { exact: true })
    .selectOption(String(plan.id));
  await taskDialog.getByLabel("截止日期", { exact: true }).fill(today);
  await taskDialog.getByLabel("预计学习分钟", { exact: true }).fill("20");
  await taskDialog.getByLabel("优先级", { exact: true }).selectOption("medium");
  const taskCreated = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/tasks") &&
      response.request().method() === "POST",
  );
  await taskDialog
    .getByRole("button", { name: "保存任务", exact: true })
    .click();
  const createdResponse = await taskCreated;
  expect(createdResponse.ok()).toBeTruthy();
  const task = await createdResponse.json();
  await expect(taskDialog).toBeHidden();

  const taskRow = page
    .locator(".task-work-list .task-row")
    .filter({ hasText: taskTitle });
  await taskRow.getByRole("button", { name: "编辑任务" }).click();
  const editTask = page.getByRole("dialog", { name: "编辑学习任务" });
  await editTask.getByLabel("截止日期", { exact: true }).fill(tomorrow);
  await editTask.getByLabel("预计学习分钟", { exact: true }).fill("40");
  await editTask.getByLabel("优先级", { exact: true }).selectOption("high");
  const taskUpdated = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/api/tasks/${task.id}`) &&
      response.request().method() === "PATCH",
  );
  await editTask.getByRole("button", { name: "保存任务", exact: true }).click();
  const updated = await (await taskUpdated).json();
  expect(updated).toMatchObject({
    due_date: tomorrow,
    estimated_minutes: 40,
    priority: "high",
  });
  await expect(editTask).toBeHidden();
  expect([...externalOrigins]).toEqual(["https://offline.invalid"]);
});
