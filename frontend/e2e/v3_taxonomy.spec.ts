import { expect, test } from "@playwright/test";
import { create, login, mutate, unique } from "./helpers";

test("category edits and merges preserve aliases and linked questions", async ({
  page,
}) => {
  await login(page);
  const sourceName = unique("待合并分类");
  const targetName = unique("目标分类");
  const alias = unique("旧分类名");
  const source = await (
    await mutate(page, "/categories", "POST", { name: sourceName })
  ).json();
  const target = await (
    await mutate(page, "/categories", "POST", { name: targetName })
  ).json();
  const question = await create(page, "question", {
    title: unique("分类关联题"),
    body: "该题应随分类合并保留。",
    category_id: source.id,
  });

  await page.goto("/workspace/categories");
  const sourceRow = page
    .locator(".taxonomy-row")
    .filter({ hasText: sourceName });
  await sourceRow.getByRole("button", { name: "编辑" + sourceName }).click();
  const edit = page.getByRole("dialog", { name: "编辑分类" });
  await edit.getByLabel("上级分类").selectOption(String(target.id));
  await edit.getByLabel("分类图标").selectOption("code");
  await edit.getByLabel("排序值").fill("17");
  await edit.getByLabel("分类别名").fill(alias);
  await edit.getByRole("button", { name: "保存分类" }).click();
  await expect(sourceRow).toContainText(alias);

  const edited = await (await page.request.get("/api/categories")).json();
  const saved = edited.items.find(
    (item: { id: number }) => item.id === source.id,
  );
  expect(saved).toMatchObject({
    parent_id: target.id,
    icon: "code",
    sort_order: 17,
    aliases: [alias],
  });

  await sourceRow.getByRole("button", { name: "合并" + sourceName }).click();
  const merge = page.getByRole("dialog", {
    name: "合并「" + sourceName + "」",
  });
  await merge.getByLabel("迁移或合并目标").selectOption(String(target.id));
  await merge.getByRole("button", { name: "确认合并" }).click();

  const [after, moved] = await Promise.all([
    page.request.get("/api/categories").then((response) => response.json()),
    page.request
      .get("/api/content/" + question.id)
      .then((response) => response.json()),
  ]);
  expect(
    after.items.some((item: { id: number }) => item.id === source.id),
  ).toBe(false);
  expect(
    after.items.find((item: { id: number }) => item.id === target.id).aliases,
  ).toContain(alias);
  expect(moved.category_id).toBe(target.id);
});
