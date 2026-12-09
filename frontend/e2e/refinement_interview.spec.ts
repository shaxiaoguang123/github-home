import { expect, test, type Page } from "@playwright/test";
import { create, login, mutate, unique } from "./helpers";

const primaryFields = [
  ["questions", "实际提问", "请解释所有权转移与异常安全。"],
  ["my_answers", "我的回答", "我解释了生命周期，但遗漏了移动构造。"],
  ["weaknesses", "技术薄弱点", "补充移动语义与资源释放时机。"],
  ["next_steps", "后续改进计划", "整理一道所有权题目并加入复习。"],
] as const;
const detailFields = [
  ["followups", "后续追问", "移动后源对象还可以调用哪些操作？"],
  ["unanswered", "未回答的问题", "未回答强异常保证的回滚边界。"],
  ["feedback", "面试反馈", "建议用一个具体的资源管理例子说明。"],
  ["insights", "个人感悟", "先明确所有者，再描述转移和失败路径。"],
] as const;

function editor(page: Page, label: string) {
  return page.locator(`.cm-content[aria-label="${label}"]`);
}

async function replaceField(page: Page, label: string, value: string) {
  const target = editor(page, label);
  // CodeMirror preserves source bytes. DOM fill can create an extra terminal
  // line; use its normal selection/input path and keep exact API assertions.
  await target.click();
  await target.press("ControlOrMeta+a");
  if (value) await page.keyboard.insertText(value);
  else await page.keyboard.press("Backspace");
  // CodeMirror renders each source line in its own div without a text-node LF.
  await expect(target.locator(".cm-line")).toHaveText(value.split("\n"));
}

async function save(page: Page, id?: number) {
  const path = id ? `/api/content/${id}` : "/api/content";
  const method = id ? "PATCH" : "POST";
  const pending = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === path &&
      response.request().method() === method,
  );
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const response = await pending;
  expect(response.ok(), await response.text()).toBeTruthy();
  return response.json();
}

for (const width of [1440, 390]) {
  test(`interview refinement · ${width} primary flow, optional persistence and explicit disclosure choice`, async ({
    page,
  }, info) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await login(page);
    const owned: number[] = [];
    try {
      // API setup creates only a pre-existing question. The interview itself,
      // association, all eight fields and subsequent edits use visible UI.
      const question = await create(page, "question", {
        title: unique("面试关联已有所有权题目"),
        body: "怎样表达资源的唯一所有权？",
        answer: "EXISTING_REFERENCE_ANSWER",
        personal_notes: "EXISTING_PRIVATE_NOTE",
      });
      owned.push(question.id);
      await page.goto("/workspace/new/interview");
      await page
        .getByLabel("标题", { exact: true })
        .fill(unique("面试主线记录"));
      const body =
        "# 合成面试记录\n\n记录事件背景，问答与后续行动使用下面的独立字段。";
      // The body uses Tiptap by default; the first CodeMirror is the separate
      // questions field until the body explicitly switches to source mode.
      await page
        .getByRole("button", { name: "Markdown 源码", exact: true })
        .click();
      await replaceField(page, "Markdown 正文", body);
      await page
        .getByRole("button", { name: "可视化编辑", exact: true })
        .click();

      const details = page.locator("details.interview-extra-details");
      const summary = details.locator(":scope > summary");
      await expect(details).toHaveJSProperty("open", false);
      for (const [, label] of primaryFields)
        await expect(editor(page, label)).toBeVisible();
      for (const [, label] of detailFields)
        await expect(editor(page, label)).toBeHidden();

      const picker = page.getByRole("region", {
        name: "本次面试涉及的题目",
        exact: true,
      });
      const pickerBox = await picker.boundingBox();
      const firstFieldBox = await editor(page, "实际提问").boundingBox();
      expect(pickerBox).not.toBeNull();
      expect(firstFieldBox).not.toBeNull();
      expect(pickerBox!.y).toBeLessThan(firstFieldBox!.y);
      await page
        .getByLabel("搜索已有题目", { exact: true })
        .fill(question.title);
      await page
        .getByRole("button", {
          name: `关联题目 ${question.title}`,
          exact: true,
        })
        .click();
      await expect(
        page.getByRole("list", { name: "已关联题目" }),
      ).toContainText(question.title);
      for (const [, label, value] of primaryFields)
        await replaceField(page, label, value);
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: info.outputPath(`interview-primary-${width}.png`),
        fullPage: true,
        animations: "disabled",
      });

      // The native disclosure remains keyboard-operable; no new modal is needed.
      await summary.focus();
      await page.keyboard.press("Enter");
      await expect(details).toHaveJSProperty("open", true);
      for (const [, label, value] of detailFields)
        await replaceField(page, label, value);
      const record = await save(page);
      owned.push(record.id);
      await expect(page).toHaveURL(
        (url) => url.pathname === `/workspace/editor/${record.id}`,
      );
      expect(record.visibility).toBe("private");
      expect(record.body).toBe(body);
      expect(record.extra.related_question_ids).toEqual([question.id]);
      for (const [key, , value] of [...primaryFields, ...detailFields])
        expect(record.extra[key]).toBe(value);

      // A fresh load must reveal previously saved optional fields by default.
      await page.reload();
      await expect(details).toHaveJSProperty("open", true);
      for (const [, label, value] of [...primaryFields, ...detailFields])
        await expect(editor(page, label)).toHaveText(value);

      // A real UI operation invalidates and refetches the current content query.
      // It must respect an explicit collapse without clearing any stored fields.
      await summary.click();
      await expect(details).toHaveJSProperty("open", false);
      const refreshed = page.waitForResponse(
        (response) =>
          new URL(response.url()).pathname === `/api/content/${record.id}` &&
          response.request().method() === "GET",
      );
      await page
        .getByRole("button", {
          name: `加入复习 ${question.title}`,
          exact: true,
        })
        .click();
      expect((await refreshed).ok()).toBeTruthy();
      await expect(
        page.getByText("已加入今日复习", { exact: true }),
      ).toBeVisible();
      await expect(details).toHaveJSProperty("open", false);
      for (const [, label] of detailFields)
        await expect(editor(page, label)).toBeHidden();

      const revisedAnswer = "已补充移动构造，但仍需解释异常保证。";
      await replaceField(page, "我的回答", revisedAnswer);
      const updated = await save(page, record.id);
      await expect(details).toHaveJSProperty("open", false);
      expect(updated.body).toBe(body);
      for (const [key, , value] of [...primaryFields, ...detailFields])
        expect(updated.extra[key]).toBe(
          key === "my_answers" ? revisedAnswer : value,
        );
      expect(updated.extra.related_question_ids).toEqual([question.id]);
      expect(updated.visibility).toBe("private");

      await page.reload();
      await expect(details).toHaveJSProperty("open", true);
      for (const [key, label, value] of [...primaryFields, ...detailFields])
        await expect(editor(page, label)).toHaveText(
          key === "my_answers" ? revisedAnswer : value,
        );
      const original = await (
        await page.request.get(`/api/content/${question.id}`)
      ).json();
      expect(original.answer).toBe("EXISTING_REFERENCE_ANSWER");
      expect(original.personal_notes).toBe("EXISTING_PRIVATE_NOTE");
    } finally {
      // Only this test's synthetic IDs are removed; no shared fixtures/settings.
      for (const id of owned.reverse())
        await mutate(page, `/content/${id}`, "DELETE");
    }
  });
}

test("interview refinement · clearing the last saved detail keeps the current disclosure open", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  // Historical records already use these extra keys; no model migration is needed.
  const record = await create(page, "interview", {
    title: unique("既有补充细节记录"),
    body: "原有事件正文应保持不变。",
    extra: {
      questions: "原来的实际提问。",
      weaknesses: "原来的技术薄弱点。",
      feedback: "唯一一项已填写的补充细节。",
    },
  });
  try {
    await page.goto(`/workspace/editor/${record.id}`);
    const details = page.locator("details.interview-extra-details");
    await expect(details).toHaveJSProperty("open", true);
    await expect(editor(page, "面试反馈")).toHaveText(
      "唯一一项已填写的补充细节。",
    );
    await replaceField(page, "面试反馈", "");
    // Derived content presence must not collapse the editor while the user types.
    await expect(details).toHaveJSProperty("open", true);
    await expect(editor(page, "面试反馈")).toBeVisible();
    const updated = await save(page, record.id);
    expect(updated.body).toBe(record.body);
    expect(updated.extra.questions).toBe(record.extra.questions);
    expect(updated.extra.weaknesses).toBe(record.extra.weaknesses);
    expect(updated.extra.feedback).toBe("");
    await expect(details).toHaveJSProperty("open", true);
    await page.reload();
    await expect(details).toHaveJSProperty("open", false);
    await details.locator(":scope > summary").click();
    await expect(editor(page, "面试反馈")).toBeVisible();
    await expect(editor(page, "面试反馈")).toBeEmpty();
  } finally {
    await mutate(page, `/content/${record.id}`, "DELETE");
  }
});
