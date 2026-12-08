import { test, expect, type Page, type Locator } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { login, fillEditor, unique } from "./helpers";

// These acceptance flows intentionally mutate entities through visible controls.
// HTTP requests below are read-only persistence checks, not substitutes for UI work.
async function read(page: Page, path: string) {
  const response = await page.request.get("/api" + path);
  expect(response.ok(), `GET ${path}: ${await response.text()}`).toBeTruthy();
  return response.json();
}
async function uiMutation(
  page: Page,
  path: string,
  method: "POST" | "PATCH",
  control: Locator,
) {
  const pending = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api" + path &&
      response.request().method() === method,
  );
  await control.click();
  const response = await pending;
  expect(
    response.ok(),
    `UI ${method} ${path}: ${await response.text()}`,
  ).toBeTruthy();
  return response.json();
}
async function configuredToday(page: Page) {
  const settings = await read(page, "/settings");
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: settings.timezone || "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}
function daysAfter(date: string, days: number) {
  const result = new Date(date + "T12:00:00Z");
  result.setUTCDate(result.getUTCDate() + days);
  return result.toISOString().slice(0, 10);
}
function planCard(page: Page, title: string) {
  return page.locator(".plan-card").filter({
    has: page.getByRole("heading", { name: title, exact: true }),
  });
}
async function createPlanThroughUI(
  page: Page,
  options: {
    title: string;
    kind: "long" | "short";
    body: string;
    start: string;
    end: string;
    parentId?: number;
  },
) {
  await page.goto("/workspace/plans");
  await page
    .getByRole("tab", {
      name: options.kind === "long" ? /^长期计划/ : /^短期计划/,
    })
    .click();
  await page.getByRole("button", { name: "新建计划", exact: true }).click();
  const dialog = page.getByRole("dialog", {
    name: "新建学习计划",
    exact: true,
  });
  await dialog.getByLabel("计划标题", { exact: true }).fill(options.title);
  await dialog
    .getByLabel("计划类型", { exact: true })
    .selectOption(options.kind);
  await dialog
    .getByLabel("周期", { exact: true })
    .selectOption(options.kind === "long" ? "阶段目标" : "每周");
  if (options.parentId) {
    await dialog
      .getByLabel("上级目标", { exact: true })
      .selectOption(String(options.parentId));
  }
  await dialog.getByLabel("开始日期", { exact: true }).fill(options.start);
  await dialog.getByLabel("截止日期", { exact: true }).fill(options.end);
  await dialog.getByLabel("优先级", { exact: true }).selectOption("high");
  await fillEditor(page, options.body);
  const result = await uiMutation(
    page,
    "/plans",
    "POST",
    dialog.getByRole("button", { name: "保存计划", exact: true }),
  );
  await expect(dialog).not.toBeVisible();
  await expect(planCard(page, options.title)).toBeVisible();
  expect(result.kind).toBe(options.kind);
  expect(result.body).toBe(options.body);
  expect(result.start_date).toBe(options.start);
  expect(result.end_date).toBe(options.end);
  return result;
}
async function openListedContent(page: Page, kind: string, title: string) {
  await page.goto(`/workspace/content/${kind}`);
  await page.getByLabel("搜索内容", { exact: true }).fill(title);
  const item = page
    .locator("button.content-title-cell")
    .filter({ hasText: title });
  await expect(item).toHaveCount(1);
  await item.click();
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(title);
}

// F: both plans, their tree relation, the task, its date and its completion are UI-created.
test("F2 · UI creates long/short plans and linked task, then verifies completion and calendar", async ({
  page,
}) => {
  test.setTimeout(180_000);
  await login(page);
  const today = await configuredToday(page);
  const longTitle = unique("UI 长期系统学习路线");
  const shortTitle = unique("UI 本周并发计划");
  const taskTitle = unique("UI 完成锁与条件变量复习");
  const long = await createPlanThroughUI(page, {
    title: longTitle,
    kind: "long",
    body: "# 原创验收长期目标\n\n建立系统开发知识框架，并通过真实任务记录进展。",
    start: today,
    end: daysAfter(today, 30),
  });
  const short = await createPlanThroughUI(page, {
    title: shortTitle,
    kind: "short",
    body: "# 原创验收周计划\n\n本周回顾锁与条件变量，并整理边界情况。",
    start: today,
    end: daysAfter(today, 7),
    parentId: long.id,
  });
  expect(short.parent_id).toBe(long.id);
  await expect(planCard(page, shortTitle)).toContainText(longTitle);
  await planCard(page, shortTitle)
    .getByRole("link", { name: "查看任务", exact: true })
    .click();
  await expect(page).toHaveURL(
    new RegExp(`/workspace/tasks\\?plan=${short.id}$`),
  );
  await page.getByRole("button", { name: "新建任务", exact: true }).click();
  const dialog = page.getByRole("dialog", {
    name: "新建学习任务",
    exact: true,
  });
  await dialog.getByLabel("任务标题", { exact: true }).fill(taskTitle);
  await dialog
    .getByLabel("关联计划", { exact: true })
    .selectOption(String(short.id));
  await dialog.getByLabel("截止日期", { exact: true }).fill(today);
  await dialog.getByLabel("预计学习分钟", { exact: true }).fill("35");
  await dialog.getByLabel("优先级", { exact: true }).selectOption("high");
  await dialog
    .locator('.cm-content[aria-label="任务备注"]')
    .fill("## 完成标准\n\n解释条件变量为何需要循环检查谓词。");
  const task = await uiMutation(
    page,
    "/tasks",
    "POST",
    dialog.getByRole("button", { name: "保存任务", exact: true }),
  );
  expect(task.plan_id).toBe(short.id);
  expect(task.due_date).toBe(today);
  expect(task.estimated_minutes).toBe(35);
  await expect(dialog).not.toBeVisible();
  expect((await read(page, `/plans/${long.id}`)).progress).toBe(0);
  const row = page
    .locator(".task-work-list .task-row")
    .filter({ hasText: taskTitle });
  await expect(row).toBeVisible();
  const completed = await uiMutation(
    page,
    `/tasks/${task.id}`,
    "PATCH",
    row.getByRole("button", { name: `完成任务 ${taskTitle}`, exact: true }),
  );
  expect(completed.status).toBe("done");
  await expect(row).toHaveClass(/completed/);
  await expect(
    row.getByLabel(`任务状态 ${taskTitle}`, { exact: true }),
  ).toHaveValue("done");
  for (const id of [short.id, long.id]) {
    const saved = await read(page, `/plans/${id}`);
    expect(saved.total_tasks).toBe(1);
    expect(saved.completed_tasks).toBe(1);
    expect(saved.progress).toBe(100);
  }
  await page.getByRole("link", { name: "我的计划", exact: true }).click();
  await expect(planCard(page, longTitle)).toContainText("100%");
  await expect(planCard(page, longTitle)).toContainText("1 / 1 项任务");
  await page.getByRole("tab", { name: /^短期计划/ }).click();
  await expect(planCard(page, shortTitle)).toContainText("100%");
  await page.getByRole("link", { name: "学习日历", exact: true }).click();
  await page.locator(".calendar-day.today").click();
  const day = page.getByRole("dialog", { name: today, exact: true });
  const calendarTask = day.locator(".task-row").filter({ hasText: taskTitle });
  await expect(calendarTask).toBeVisible();
  await expect(calendarTask).toContainText("已完成 · 35 分钟");
  const storedTask = await read(page, `/tasks/${task.id}`);
  expect(storedTask.plan_id).toBe(short.id);
  expect(storedTask.due_date).toBe(today);
  expect(storedTask.status).toBe("done");
});

test("G2 · UI creates two algorithm solutions, edits through search and downloads the complete Markdown", async ({
  page,
}) => {
  test.setTimeout(180_000);
  await login(page);
  const title = unique("UI 二分查找的两种区间");
  const cpp =
    "int lower_bound_index(const std::vector<int>& a, int target) {\n  int left = 0, right = static_cast<int>(a.size());\n  while (left < right) {\n    int mid = left + (right - left) / 2;\n    if (a[mid] < target) left = mid + 1;\n    else right = mid;\n  }\n  return left;\n}";
  const python =
    "def lower_bound_index(values, target):\n    left, right = 0, len(values)\n    while left < right:\n        middle = left + (right - left) // 2\n        if values[middle] < target:\n            left = middle + 1\n        else:\n            right = middle\n    return left";
  const insights = "先写出循环不变量，再确认空数组、重复值与中点溢出边界。";
  await page.goto("/workspace/new/algorithm");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await fillEditor(
    page,
    "# 原创二分查找练习\n\n返回第一个不小于目标值的位置，记录不同语言的区间边界。",
  );
  await page.getByLabel("难度", { exact: true }).selectOption("medium");
  await page.getByLabel("题目编号", { exact: true }).fill("原创-二分-UI");
  await page.getByLabel("资料来源", { exact: true }).fill("自行编写的验收练习");
  await page
    .locator(".editor-properties")
    .getByLabel(/^标签/)
    .fill("二分查找,原创验收");
  await page.getByRole("button", { name: "添加解法", exact: true }).click();
  const first = page.locator(".solution-editor").nth(0);
  await first.getByLabel("解法 1 名称", { exact: true }).fill("C++ 半开区间");
  await first.getByLabel("代码语言", { exact: true }).selectOption("cpp");
  await first
    .getByLabel("解题思路", { exact: true })
    .fill("保持答案位于 [left, right) 对应的插入位置范围。");
  await first.getByLabel("代码", { exact: true }).fill(cpp);
  await first.getByLabel("时间复杂度", { exact: true }).fill("O(log n)");
  await first.getByLabel("空间复杂度", { exact: true }).fill("O(1)");
  await page.getByRole("button", { name: "添加解法", exact: true }).click();
  const second = page.locator(".solution-editor").nth(1);
  await second
    .getByLabel("解法 2 名称", { exact: true })
    .fill("Python 对照实现");
  await second.getByLabel("代码语言", { exact: true }).selectOption("python");
  await second
    .getByLabel("解题思路", { exact: true })
    .fill("使用同样的不变量验证不同语言中的边界语义。");
  await second.getByLabel("代码", { exact: true }).fill(python);
  await second.getByLabel("时间复杂度", { exact: true }).fill("O(log n)");
  await second.getByLabel("空间复杂度", { exact: true }).fill("O(1)");
  const insightEditor = page
    .locator("label.field")
    .filter({ hasText: "学习感悟与总结" })
    .locator(".cm-content");
  await expect(insightEditor).toHaveCount(1);
  await insightEditor.fill(insights);
  const created = await uiMutation(
    page,
    "/content",
    "POST",
    page.getByRole("button", { name: "保存", exact: true }),
  );
  await expect(page).toHaveURL((url) => url.pathname === `/workspace/editor/${created.id}`);
  expect(created.extra.solutions).toHaveLength(2);
  expect(created.extra.solutions[0]).toMatchObject({
    language: "cpp",
    code: cpp,
    time_complexity: "O(log n)",
    space_complexity: "O(1)",
  });
  expect(created.extra.solutions[1]).toMatchObject({
    language: "python",
    code: python,
  });
  expect(created.extra.insights).toBe(insights);
  await page.reload();
  await expect(page.locator(".solution-editor")).toHaveCount(2);
  await expect(
    page.locator(".solution-editor").nth(0).getByLabel("代码", { exact: true }),
  ).toHaveValue(cpp);
  await expect(
    page.locator(".solution-editor").nth(1).getByLabel("代码", { exact: true }),
  ).toHaveValue(python);
  await openListedContent(page, "algorithm", title);
  const editedPython = python + "\n\n# 原创复盘：空数组时插入位置为 0。";
  const editedInsights =
    insights + "\n\n第二次复盘：返回插入位置后，再单独判断目标是否存在。";
  await page
    .locator(".solution-editor")
    .nth(1)
    .getByLabel("代码", { exact: true })
    .fill(editedPython);
  await page
    .locator("label.field")
    .filter({ hasText: "学习感悟与总结" })
    .locator(".cm-content")
    .fill(editedInsights);
  const updated = await uiMutation(
    page,
    `/content/${created.id}`,
    "PATCH",
    page.getByRole("button", { name: "保存", exact: true }),
  );
  expect(updated.version).toBeGreaterThan(created.version);
  await page.reload();
  await expect(
    page.locator(".solution-editor").nth(1).getByLabel("代码", { exact: true }),
  ).toHaveValue(editedPython);
  const persisted = await read(page, `/content/${created.id}`);
  expect(persisted.extra.solutions).toHaveLength(2);
  expect(persisted.extra.solutions[0].code).toBe(cpp);
  expect(persisted.extra.solutions[1].code).toBe(editedPython);
  expect(persisted.extra.insights).toBe(editedInsights);
  const downloadEvent = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "导出 Markdown", exact: true })
    .click();
  const exported = await downloadEvent;
  expect(exported.suggestedFilename()).toMatch(/\.md$/);
  const exportedPath = await exported.path();
  expect(exportedPath).not.toBeNull();
  const markdown = await readFile(exportedPath!, "utf8");
  expect(markdown).toContain(title);
  expect(markdown).toContain("lower_bound_index");
  expect(markdown).toContain("Python 对照实现");
  expect(markdown).toContain("O(log n)");
  expect(markdown).toContain("空数组时插入位置为 0");
  expect(markdown).toContain("返回插入位置后，再单独判断目标是否存在");
});

test("H2 · UI records an interview, converts questions and weaknesses, and opens live task/review links", async ({
  page,
}) => {
  test.setTimeout(180_000);
  await login(page);
  const today = await configuredToday(page);
  const improvement = await createPlanThroughUI(page, {
    title: unique("UI 面试后的改进计划"),
    kind: "short",
    body: "# 原创验收改进计划\n\n将模拟面试中的薄弱点转化为具体任务。",
    start: today,
    end: daysAfter(today, 7),
  });
  const title = unique("UI 系统开发模拟面试复盘");
  const questionTitle = unique("UI epoll 边缘触发为何要循环读取");
  const taskTitle = unique("UI 回顾 epoll 与非阻塞读取");
  const questions =
    "## 实际提问\n\n解释 epoll 的就绪通知；为什么边缘触发通常配合非阻塞 I/O？";
  const weakness =
    "## 技术薄弱点\n\n需要补充 EAGAIN、部分读取与事件丢失的边界分析。";
  await page.goto("/workspace/new/interview");
  await page.getByLabel("标题", { exact: true }).fill(title);
  await fillEditor(
    page,
    "# 原创模拟面试记录\n\n这是验收用的虚构面试材料，用于检查私人记录及后续关联工作流。",
  );
  await page
    .getByLabel("公司名称", { exact: true })
    .fill("原创演示公司（验收虚构）");
  await page.getByLabel("应聘岗位", { exact: true }).fill("系统开发练习岗位");
  await page.getByLabel("面试日期", { exact: true }).fill(today);
  await page.getByLabel("面试轮次", { exact: true }).fill("技术一面");
  await page.getByLabel("面试形式", { exact: true }).fill("远程模拟");
  await page.getByLabel("面试结果", { exact: true }).fill("进入个人复盘");
  await page.locator('.cm-content[aria-label="实际提问"]').fill(questions);
  await page
    .locator('.cm-content[aria-label="我的回答"]')
    .fill("说明了就绪列表，但尚未完整说明重复读取的终止条件。");
  await page.locator('.cm-content[aria-label="技术薄弱点"]').fill(weakness);
  await page
    .locator('.cm-content[aria-label="后续改进计划"]')
    .fill("建立复习题目，并安排一次有截止日期的学习任务。");
  await expect(page.getByLabel("公开权限", { exact: true })).toBeDisabled();
  const record = await uiMutation(
    page,
    "/content",
    "POST",
    page.getByRole("button", { name: "保存", exact: true }),
  );
  await expect(page).toHaveURL((url) => url.pathname === `/workspace/editor/${record.id}`);
  expect(record.visibility).toBe("private");
  expect(record.extra.questions).toBe(questions);
  expect(record.extra.weaknesses).toBe(weakness);

  await page.getByRole("button", { name: "转为八股题目", exact: true }).click();
  const questionDialog = page.getByRole("dialog", {
    name: "转换为八股题目",
    exact: true,
  });
  await expect(questionDialog.locator(".cm-content")).toContainText("epoll");
  await questionDialog
    .getByLabel("新内容标题", { exact: true })
    .fill(questionTitle);
  const questionBody = questions + "\n\n请补充说明 EAGAIN 与读取循环的关系。";
  await questionDialog.locator(".cm-content").fill(questionBody);
  const question = await uiMutation(
    page,
    `/interviews/${record.id}/convert-question`,
    "POST",
    questionDialog.getByRole("button", { name: "确认创建", exact: true }),
  );
  await expect(page).toHaveURL((url) => url.pathname === `/workspace/editor/${question.id}`);
  await expect(page.getByLabel("标题", { exact: true })).toHaveValue(
    questionTitle,
  );
  await expect(page.locator(".cm-content").first()).toContainText("EAGAIN");
  expect(question.kind).toBe("question");
  expect(question.body).toBe(questionBody);
  await page.goBack();
  await expect(page).toHaveURL((url) => url.pathname === `/workspace/editor/${record.id}`);
  const relations = page.locator(".content-relations");
  await expect(
    relations.getByRole("link", { name: questionTitle, exact: true }),
  ).toHaveAttribute("href", `/workspace/editor/${question.id}`);
  const review = await uiMutation(
    page,
    `/reviews/${question.id}`,
    "PATCH",
    relations.getByRole("button", {
      name: `加入复习 ${questionTitle}`,
      exact: true,
    }),
  );
  expect(review.review_suspended).toBe(false);
  expect(new Date(review.review_due).getTime()).toBeLessThanOrEqual(
    Date.now() + 1000,
  );
  await expect(
    relations.getByText("已加入今日复习", { exact: true }),
  ).toBeVisible();

  await page.getByRole("button", { name: "创建学习任务", exact: true }).click();
  const taskDialog = page.getByRole("dialog", {
    name: "创建关联学习任务",
    exact: true,
  });
  await taskDialog.getByLabel("新内容标题", { exact: true }).fill(taskTitle);
  await expect(taskDialog.locator(".cm-content")).toContainText("部分读取");
  const task = await uiMutation(
    page,
    `/interviews/${record.id}/create-task`,
    "POST",
    taskDialog.getByRole("button", { name: "确认创建", exact: true }),
  );
  await expect(taskDialog).not.toBeVisible();
  expect(task.content_id).toBe(record.id);
  expect(task.body).toBe(weakness);
  const linkedTask = relations.getByRole("link", {
    name: taskTitle,
    exact: true,
  });
  await expect(linkedTask).toHaveAttribute(
    "href",
    `/workspace/tasks?task=${task.id}`,
  );
  await linkedTask.click();
  const taskEditor = page.getByRole("dialog", {
    name: "编辑学习任务",
    exact: true,
  });
  await expect(taskEditor.getByLabel("任务标题", { exact: true })).toHaveValue(
    taskTitle,
  );
  await taskEditor
    .getByLabel("关联计划", { exact: true })
    .selectOption(String(improvement.id));
  await taskEditor.getByLabel("截止日期", { exact: true }).fill(today);
  await taskEditor.getByLabel("优先级", { exact: true }).selectOption("high");
  const planned = await uiMutation(
    page,
    `/tasks/${task.id}`,
    "PATCH",
    taskEditor.getByRole("button", { name: "保存任务", exact: true }),
  );
  expect(planned.plan_id).toBe(improvement.id);
  expect(planned.due_date).toBe(today);
  await expect(taskEditor).not.toBeVisible();
  await openListedContent(page, "interview", title);
  await expect(
    page
      .locator(".content-relations")
      .getByRole("link", { name: questionTitle, exact: true }),
  ).toBeVisible();
  await expect(
    page
      .locator(".content-relations")
      .getByRole("link", { name: taskTitle, exact: true }),
  ).toBeVisible();
  const source = await read(page, `/content/${record.id}`);
  expect(source.visibility).toBe("private");
  expect(source.extra.questions).toBe(questions);
  expect(source.extra.weaknesses).toBe(weakness);
  expect(source.extra.related_question_ids).toContain(question.id);
  expect(source.extra.related_task_ids).toContain(task.id);
  expect((await read(page, `/tasks/${task.id}`)).plan_id).toBe(improvement.id);
  expect((await read(page, `/plans/${improvement.id}`)).total_tasks).toBe(1);
  expect(
    (await page.request.get(`/api/public/content/${record.id}`)).status(),
  ).toBe(404);
});
