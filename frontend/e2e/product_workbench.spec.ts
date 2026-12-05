import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { create, login, submitLogin, mutate } from "./helpers";

test("resume a note, open the read-only archive by keyboard and use the mobile drawer", async ({
  page,
}) => {
  await login(page);
  const note = await create(page, "note", {
    title: "工作台续写 · " + randomUUID(),
  });
  await page.goto("/workspace");
  await page
    .getByRole("region", { name: "继续学习" })
    .getByRole("link", { name: new RegExp(note.title) })
    .click();
  await expect(
    page.getByRole("navigation", { name: "当前位置" }),
  ).toContainText(note.title);
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox", { name: "全局搜索" }).fill("历史研究归档");
  await page
    .getByRole("option", { name: /历史研究归档/ })
    .first()
    .click();
  await expect(
    page.getByRole("heading", { name: "历史研究归档" }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "展开侧栏", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await drawer.getByRole("button", { name: "题库", exact: true }).click();
  await drawer.getByRole("link", { name: "导入中心" }).click();
  await expect(page).toHaveURL(/workspace\/import$/);
  await expect(drawer).toHaveCount(0);
});

test("interview coaching offers configuration before it can send a written answer", async ({
  page,
}) => {
  await login(page);
  const question = await create(page, "question");
  const session = await (
    await mutate(page, "/practice", "POST", {
      mode: "selftest",
      question_ids: [question.id],
    })
  ).json();
  await page.goto("/workspace/practice?session=" + session.id);
  const region = page.getByRole("region", { name: "模拟面试追问" });
  await expect(region).toBeVisible();
  // Test databases may already have a configured provider. Never send a model request in this browser gate.
  const state = await (
    await page.request.get(
      `/api/practice/${session.id}/interview/${question.id}`,
    )
  ).json();
  if (state.target) {
    await expect(
      region.getByRole("button", { name: "发送回答并生成追问" }),
    ).toBeDisabled();
  } else {
    await region.getByRole("link", { name: "配置复盘模型" }).click();
    await expect(
      page.getByRole("tab", { name: "AI 模型", exact: true }),
    ).toHaveAttribute("aria-selected", "true");
  }
});

test("public entry points reach the requested private workflow after owner login", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("link", { name: "进入学习工作台" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await submitLogin(page);
  await expect(page).toHaveURL(/\/workspace$/);
});
