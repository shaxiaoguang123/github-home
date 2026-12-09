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
  await edit.getByLabel("标记颜色").fill("#2864dc");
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
    color: "#2864dc",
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

test("sibling categories reorder and tag merges preserve linked questions", async ({
  page,
}) => {
  await login(page);
  const firstName = unique("排序前项");
  const secondName = unique("排序后项");
  const sourceName = unique("待合并标签");
  const targetName = unique("目标标签");
  const first = await (
    await mutate(page, "/categories", "POST", {
      name: firstName,
      sort_order: 900000,
    })
  ).json();
  const second = await (
    await mutate(page, "/categories", "POST", {
      name: secondName,
      sort_order: 900001,
    })
  ).json();
  const sourceTag = await (
    await mutate(page, "/tags", "POST", { name: sourceName })
  ).json();
  const targetTag = await (
    await mutate(page, "/tags", "POST", { name: targetName })
  ).json();
  const question = await create(page, "question", {
    title: unique("标签关联题"),
    body: "合并标签后仍应关联目标标签。",
    tags: [sourceName],
  });

  await page.goto("/workspace/categories");
  const firstRow = page.locator(".taxonomy-row").filter({ hasText: firstName });
  await firstRow.getByRole("button", { name: "下移" + firstName }).click();
  const reordered = await (await page.request.get("/api/categories")).json();
  const siblings = reordered.items
    .filter((item: { parent_id: number | null }) => item.parent_id === null)
    .sort(
      (
        a: { sort_order: number; id: number },
        b: { sort_order: number; id: number },
      ) => a.sort_order - b.sort_order || a.id - b.id,
    );
  expect(
    siblings.findIndex((item: { id: number }) => item.id === second.id),
  ).toBe(
    siblings.findIndex((item: { id: number }) => item.id === first.id) - 1,
  );

  await page.getByRole("tab", { name: /标签管理/ }).click();
  const targetRow = page
    .locator(".tag-management-row")
    .filter({ hasText: targetName });
  await targetRow
    .getByRole("button", { name: "编辑标签" + targetName })
    .click();
  const tagEdit = page.getByRole("dialog", { name: "编辑标签" });
  await tagEdit.getByLabel("标记颜色").fill("#1f7a5f");
  await tagEdit.getByRole("button", { name: "保存标签" }).click();

  const sourceRow = page
    .locator(".tag-management-row")
    .filter({ hasText: sourceName });
  await sourceRow
    .getByRole("button", { name: "合并标签" + sourceName })
    .click();
  const merge = page.getByRole("dialog", {
    name: "合并「" + sourceName + "」",
  });
  await merge.getByLabel("迁移或合并目标").selectOption(String(targetTag.id));
  await merge.getByRole("button", { name: "确认合并" }).click();
  await expect(merge).toBeHidden();

  const [after, moved] = await Promise.all([
    page.request.get("/api/tags").then((response) => response.json()),
    page.request
      .get("/api/content/" + question.id)
      .then((response) => response.json()),
  ]);
  expect(
    after.items.some((item: { id: number }) => item.id === sourceTag.id),
  ).toBe(false);
  expect(
    after.items.find((item: { id: number }) => item.id === targetTag.id)
      .aliases,
  ).toContain(sourceName);
  expect(
    after.items.find((item: { id: number }) => item.id === targetTag.id).color,
  ).toBe("#1f7a5f");
  expect(moved.tags).toEqual([targetName]);
});
