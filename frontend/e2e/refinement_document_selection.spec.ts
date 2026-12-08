import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { create, login, mutate, unique } from "./helpers";

async function savedBody(page: Page, id: number) {
  const response = await page.request.get(`/api/content/${id}`);
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()).body as string;
}

type BoundaryObservation = Window & {
  __marginBoundaryObservation?: { seen: boolean; dispose: () => void };
};

async function observeHeldBoundary(page: Page, key: "Home" | "End") {
  // Observe a real selectionchange while the key is held. Do not move the
  // selection, change editor state, or depend on a fixed sleep duration.
  await page.evaluate((boundary) => {
    const target = window as BoundaryObservation;
    target.__marginBoundaryObservation?.dispose();
    let down = false;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === boundary) down = true;
    };
    const onSelection = () => {
      if (down && target.__marginBoundaryObservation)
        target.__marginBoundaryObservation.seen = true;
    };
    target.__marginBoundaryObservation = {
      seen: false,
      dispose: () => {
        document.removeEventListener("keydown", onKey, true);
        document.removeEventListener("selectionchange", onSelection);
      },
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("selectionchange", onSelection);
  }, key);
}

async function releaseHeldBoundary(page: Page, key: "Home" | "End") {
  try {
    await page.waitForFunction(
      () => (window as BoundaryObservation).__marginBoundaryObservation?.seen,
    );
  } finally {
    await page.keyboard.up(key);
    await page.evaluate(() => {
      const target = window as BoundaryObservation;
      target.__marginBoundaryObservation?.dispose();
      delete target.__marginBoundaryObservation;
    });
  }
}

for (const upload of [false, true]) {
  test(`native selection · held Home after refocus preserves text ${upload ? "during upload" : "with ordinary typing"}`, async ({
    page,
  }) => {
    await login(page);
    const note = await create(page, "note", {
      title: unique("按住 Home 与重新聚焦"),
      body: "图片插入点\n\n另一个位置",
    });
    let release!: () => void;
    const allowed = new Promise<void>((resolve) => { release = resolve; });
    let arrived!: () => void;
    const pending = new Promise<void>((resolve) => { arrived = resolve; });
    if (upload) await page.route("**/api/files", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      arrived();
      await allowed;
      await route.continue();
    });
    try {
      await page.goto(`/workspace/editor/${note.id}`);
      const editor = page.locator(".v3-document");
      const first = editor.getByText("图片插入点", { exact: true });
      await first.click();
      await page.keyboard.press("End");
      if (upload) {
        await page.locator('.v3-toolbar input[type="file"]').setInputFiles(
          path.resolve("../tests/fixtures/generated/chinese.png"),
        );
        await pending;
      }
      await observeHeldBoundary(page, "Home");
      // Use normal UI focus and word selection. A recently focused editor must
      // not treat the intentional Home movement as a browser focus reset.
      await page.getByLabel("标签", { exact: true }).click();
      await first.dblclick();
      await page.keyboard.down("Home");
      await releaseHeldBoundary(page, "Home");
      const caret = await first.evaluate((paragraph) => {
        const selection = window.getSelection()!;
        return {
          within: paragraph.contains(selection.anchorNode) && paragraph.contains(selection.focusNode),
          collapsed: selection.isCollapsed,
          anchor: selection.anchorOffset,
          head: selection.focusOffset,
        };
      });
      expect(caret).toEqual({ within: true, collapsed: true, anchor: 0, head: 0 });
      const prefix = upload ? "附注 " : "note ";
      if (upload) await page.keyboard.insertText(prefix);
      else await page.keyboard.type(prefix);
      await expect(editor.getByText(prefix + "图片插入点", { exact: true })).toBeVisible();
      release();
      let expected = prefix + "图片插入点\n\n另一个位置";
      if (upload) {
        const image = editor.locator("img");
        await expect(image).toBeVisible();
        await expect(editor.locator(":scope > p + img + p")).toHaveText("另一个位置");
        const url = await image.getAttribute("src");
        expect(url).toMatch(/^\/api\/files\/\d+\/download$/);
        expected = `${prefix}图片插入点\n\n![图片](${url})\n\n另一个位置`;
      }
      await page.getByRole("button", { name: "保存", exact: true }).click();
      await expect.poll(() => savedBody(page, note.id)).toBe(expected);
      await page.reload();
      await expect(editor.getByText(prefix + "图片插入点", { exact: true })).toBeVisible();
      await expect(editor.getByText("另一个位置", { exact: true })).toBeVisible();
    } finally {
      release();
      if (upload) await page.unrouteAll({ behavior: "wait" });
      await mutate(page, `/content/${note.id}`, "DELETE");
    }
  });
}

for (const input of ["type", "insertText"] as const) {
  test(`native selection · Home and End preserve unselected text with ${input}`, async ({
    page,
  }) => {
    await login(page);
    const note = await create(page, "note", {
      title: unique(`Home End ${input}`),
      body: "图片插入点\n\n另一个位置",
    });
    try {
      await page.goto(`/workspace/editor/${note.id}`);
      const editor = page.locator(".v3-document");
      const first = editor.getByText("图片插入点", { exact: true });
      await first.click();
      await page.keyboard.press("End");
      // Rapid repeated clicks may select a word. Home must supersede that
      // selection before the next real key or Input.insertText reaches it.
      await first.click();
      await page.keyboard.press("Home");
      const prefix = input === "type" ? "note " : "附注 ";
      if (input === "type") await page.keyboard.type(prefix);
      else await page.keyboard.insertText(prefix);
      await expect(
        editor.getByText(prefix + "图片插入点", { exact: true }),
      ).toBeVisible();
      await page.keyboard.press("End");
      await page.keyboard.type(" tail");
      const firstText = prefix + "图片插入点 tail";
      await expect(editor.getByText(firstText, { exact: true })).toBeVisible();
      await page.getByRole("button", { name: "保存", exact: true }).click();
      await expect
        .poll(() => savedBody(page, note.id))
        .toBe(firstText + "\n\n另一个位置");
      await page.reload();
      await expect(editor.getByText(firstText, { exact: true })).toBeVisible();
      await expect(
        editor.getByText("另一个位置", { exact: true }),
      ).toBeVisible();
    } finally {
      await mutate(page, `/content/${note.id}`, "DELETE");
    }
  });
}

test("native selection · ordinary typing during an upload preserves its mapped position", async ({
  page,
}) => {
  await login(page);
  const note = await create(page, "note", {
    title: unique("上传中的原生键盘选区"),
    body: "图片插入点\n\n另一个位置",
  });
  let release!: () => void;
  const allowed = new Promise<void>((resolve) => {
    release = resolve;
  });
  let arrived!: () => void;
  const pending = new Promise<void>((resolve) => {
    arrived = resolve;
  });
  await page.route("**/api/files", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    arrived();
    await allowed;
    await route.continue();
  });
  try {
    await page.goto(`/workspace/editor/${note.id}`);
    const editor = page.locator(".v3-document");
    await editor.getByText("图片插入点", { exact: true }).click();
    await page.keyboard.press("End");
    try {
      await page
        .locator('.v3-toolbar input[type="file"]')
        .setInputFiles(path.resolve("../tests/fixtures/generated/chinese.png"));
      await pending;
      await editor.getByText("图片插入点", { exact: true }).click();
      await page.keyboard.press("Home");
      await page.keyboard.type("note ");
      await expect(
        editor.getByText("note 图片插入点", { exact: true }),
      ).toBeVisible();
      await editor.getByText("另一个位置", { exact: true }).click();
      await page.keyboard.press("End");
      await page.keyboard.type(" continue");
    } finally {
      release();
    }
    const image = editor.locator("img");
    await expect(image).toBeVisible();
    await expect(editor.locator(":scope > p + img + p")).toHaveText(
      "另一个位置 continue",
    );
    const url = await image.getAttribute("src");
    expect(url).toMatch(/^\/api\/files\/\d+\/download$/);
    const expected = `note 图片插入点\n\n![图片](${url})\n\n另一个位置 continue`;
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect.poll(() => savedBody(page, note.id)).toBe(expected);
    await page.reload();
    await expect(editor.locator(":scope > p + img + p")).toHaveText(
      "另一个位置 continue",
    );
    await expect(
      editor.getByText("note 图片插入点", { exact: true }),
    ).toBeVisible();
  } finally {
    release();
    await page.unroute("**/api/files");
    await mutate(page, `/content/${note.id}`, "DELETE");
  }
});

test("native selection · Shift Home and End retain visual-line boundaries and direction", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  const original =
    "这是用于验证自然换行的合成段落，所有未选中文字都必须保持原样。".repeat(8);
  const note = await create(page, "note", {
    title: unique("折行与反向选区"),
    body: original,
  });
  try {
    await page.goto(`/workspace/editor/${note.id}`);
    const editor = page.locator(".v3-document");
    await expect(editor).toContainText(original);
    await editor.click();
    await page.keyboard.press("ControlOrMeta+End");
    await page.keyboard.press("Shift+Home");
    const backward = await editor.evaluate((root) => {
      const selection = window.getSelection()!;
      return {
        within:
          root.contains(selection.anchorNode) &&
          root.contains(selection.focusNode),
        anchor: selection.anchorOffset,
        head: selection.focusOffset,
        text: selection.toString(),
        collapsed: selection.isCollapsed,
      };
    });
    expect(backward.within).toBe(true);
    expect(backward.collapsed).toBe(false);
    expect(backward.anchor).toBe(original.length);
    expect(backward.head).toBeGreaterThan(0);
    expect(backward.head).toBeLessThan(backward.anchor);
    expect(backward.text).toBe(original.slice(backward.head));
    await page.keyboard.type("checked");
    const afterBackward = original.slice(0, backward.head) + "checked";
    await expect(editor.locator(":scope > p")).toHaveText(afterBackward);

    await page.keyboard.press("Home");
    await page.keyboard.press("Shift+End");
    const forward = await editor.evaluate(() => {
      const selection = window.getSelection()!;
      return {
        anchor: selection.anchorOffset,
        head: selection.focusOffset,
        text: selection.toString(),
      };
    });
    expect(forward.anchor).toBeGreaterThan(0);
    expect(forward.head).toBeGreaterThan(forward.anchor);
    expect(forward.text).toBe(
      afterBackward.slice(forward.anchor, forward.head),
    );
    await page.keyboard.insertText("verified");
    const expected =
      afterBackward.slice(0, forward.anchor) +
      "verified" +
      afterBackward.slice(forward.head);
    await expect(editor.locator(":scope > p")).toHaveText(expected);
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await expect.poll(() => savedBody(page, note.id)).toBe(expected);
    await page.reload();
    await expect(editor.locator(":scope > p")).toHaveText(expected);
    await page.screenshot({
      path: info.outputPath("wrapped-line-preserved.png"),
    });
  } finally {
    await mutate(page, `/content/${note.id}`, "DELETE");
  }
});
