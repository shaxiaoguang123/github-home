import { test, expect } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { create, login, submitLogin, mutate } from "./helpers";

test("resume a real note and research brief, open a secondary route by keyboard, and return to its parent", async ({
  page,
}) => {
  await login(page);
  const note = await create(page, "note", {
    title: "工作台续写 · " + randomUUID(),
  });
  const run = await (
    await mutate(page, "/research", "POST", {
      question: "哪些资料说明需要重新取样？",
      plan: ["查找原始记录"],
      request_key: randomUUID(),
    })
  ).json();
  await page.goto("/workspace");
  const home = page.getByRole("region", { name: "继续学习" });
  await home.getByRole("link", { name: new RegExp(note.title) }).click();
  const crumbs = page.getByRole("navigation", { name: "当前位置" });
  await expect(crumbs).toContainText(note.title);
  await crumbs.getByRole("link", { name: "技术笔记" }).click();
  await expect(page).toHaveURL(/\/workspace\/content\/note$/);
  await page.goto("/workspace");
  await home.getByRole("link", { name: /哪些资料说明需要重新取样/ }).click();
  await expect(page).toHaveURL(new RegExp("run=" + run.id + "$"));
  await crumbs.getByRole("link", { name: "研究工作台" }).click();
  await expect(page).toHaveURL(/\/workspace\/research$/);
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox", { name: "全局搜索" }).fill("面试复盘");
  await page.getByRole("option", { name: "面试复盘", exact: true }).click();
  await expect(page).toHaveURL(/content\/interview$/);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "展开侧栏", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("link", { name: "面试复盘" })).toBeVisible();
  await drawer.getByRole("link", { name: "资料导入" }).click();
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

test("public entry points reach the requested private workflow after owner login", async ({page}) => {
  await page.goto("/");
  const panel = page.getByRole("navigation", {name:"学习入口"});
  await expect(panel.getByRole("link")).toHaveCount(3);
  await panel.getByRole("link", {name:/导入题目/}).click();
  await expect(page).toHaveURL(/\/login$/);
  await submitLogin(page);
  await expect(page).toHaveURL(/\/workspace\/import$/);
});
