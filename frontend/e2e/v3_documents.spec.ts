import { test, expect } from "@playwright/test";
import { create, csrf, login, unique } from "./helpers";
import { evidencePath } from "./evidence";
import fs from "node:fs";
import path from "node:path";

test("document outline, image order, caption and source survive a real save", async ({
  page,
}, info) => {
  await login(page);
  const note = await create(page, "note", {
    body: "## 第一节\n\n第一段\n\n## 第二节\n\n第二段",
  });
  await page.goto("/workspace/editor/" + note.id);
  const editor = page.locator(".v3-document");
  await expect(editor).toContainText("第二段");
  const collapse = page.getByRole("button", { name: "折叠第一节" });
  await collapse.click();
  await expect(editor.getByText("第一段")).toBeHidden();
  await page.getByRole("button", { name: "展开第一节" }).click();
  await editor.getByText("第二段").click();
  await page.keyboard.press("End");
  await page
    .locator('.v3-toolbar input[type="file"]')
    .setInputFiles(path.resolve("../tests/fixtures/generated/chinese.png"));
  const image = editor.locator("img");
  await image.click();
  await page.getByLabel("图注", { exact: true }).fill("原始图片");
  await page.getByLabel("图片对齐").selectOption("left");
  await image.click();
  await page.getByLabel("移动当前块到").selectOption("0");
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
  await expect
    .poll(async () => {
      const n = await (
        await page.request.get("/api/content/" + note.id)
      ).json();
      return (
        n.body.startsWith("![") &&
        Object.values(n.extra.image_layout || {}).some(
          (x: any) => x.caption === "原始图片",
        )
      );
    })
    .toBeTruthy();
  await page.reload();
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
  await page.screenshot({ path: info.outputPath("document.png") });
  await page.getByRole("button", { name: "预览内容" }).click();
  await expect(page.getByText("原始图片", { exact: true })).toBeVisible();
});

test("visual editor uploads pasted and dropped images as private attachments", async ({
  page,
}) => {
  await login(page);
  const note = await create(page, "note", { body: "插入图片\n\n放置位置" });
  await page.goto("/workspace/editor/" + note.id);
  const editor = page.locator(".v3-document");
  const image = fs
    .readFileSync(path.resolve("../tests/fixtures/generated/chinese.png"))
    .toString("base64");
  await editor.getByText("插入图片", { exact: true }).click();
  await page.keyboard.press("End");
  const sendImage = (type: "paste" | "drop", name: string, x = 0, y = 0) =>
    page.evaluate(
      ({ type, name, data, x, y }) => {
        const target = document.querySelector<HTMLElement>(".v3-document");
        if (!target) throw Error("document editor not found");
        const transfer = new DataTransfer();
        transfer.items.add(
          new File(
            [Uint8Array.from(atob(data), (char) => char.charCodeAt(0))],
            name,
            { type: "image/png" },
          ),
        );
        const event =
          type === "paste"
            ? new Event("paste", { bubbles: true, cancelable: true })
            : new MouseEvent("drop", {
                bubbles: true,
                cancelable: true,
                clientX: x,
                clientY: y,
              });
        Object.defineProperty(
          event,
          type === "paste" ? "clipboardData" : "dataTransfer",
          {
            value: transfer,
          },
        );
        target.dispatchEvent(event);
      },
      { type, name, data: image, x, y },
    );
  const pasted = page.waitForResponse(
    (r) => r.url().includes("/api/files") && r.request().method() === "POST",
  );
  await sendImage("paste", "pasted.png");
  const pastedResponse = await pasted;
  expect(pastedResponse.ok()).toBeTruthy();
  const pastedFile = await pastedResponse.json();
  await expect(editor.locator("img")).toHaveCount(1);

  const destination = editor.getByText("放置位置", { exact: true });
  await destination.scrollIntoViewIfNeeded();
  const box = await destination.boundingBox();
  expect(box).toBeTruthy();
  const dropped = page.waitForResponse(
    (r) => r.url().includes("/api/files") && r.request().method() === "POST",
  );
  await sendImage(
    "drop",
    "dropped.png",
    box!.x + box!.width / 2,
    box!.y + box!.height / 2,
  );
  const droppedResponse = await dropped;
  expect(droppedResponse.ok()).toBeTruthy();
  const droppedFile = await droppedResponse.json();
  await expect(editor.locator("img")).toHaveCount(2);
  await expect
    .poll(async () => {
      const saved = await (
        await page.request.get("/api/content/" + note.id)
      ).json();
      return [pastedFile.id, droppedFile.id].every((id) =>
        saved.body.includes(`/api/files/${id}/download`),
      );
    })
    .toBeTruthy();
  for (const file of [pastedFile, droppedFile])
    expect(
      (await page.request.get(`/api/files/${file.id}/download`)).ok(),
    ).toBeTruthy();
});

test("file manager renames, filters, and bulk deletes orphan attachments", async ({
  page,
}) => {
  await login(page);
  const upload = async (name: string) => {
    const response = await page.request.post("/api/files", {
      headers: { "X-CSRF-Token": await csrf(page) },
      multipart: {
        file: { name, mimeType: "text/plain", buffer: Buffer.from(name) },
      },
    });
    expect(response.ok()).toBeTruthy();
    return response.json();
  };
  const first = unique("未引用文件") + ".txt";
  const second = unique("待清理文件") + ".txt";
  await upload(first);
  await upload(second);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto("/workspace/files");
  await page.getByRole("checkbox", { name: "仅显示未引用文件" }).check();
  const firstRow = page.getByRole("row").filter({ hasText: first });
  const secondRow = page.getByRole("row").filter({ hasText: second });
  await expect(firstRow).toBeVisible();
  await expect(secondRow).toBeVisible();

  const renamed = unique("已重命名") + ".txt";
  await firstRow.getByRole("button", { name: "重命名" + first }).click();
  const rename = page.getByRole("dialog", { name: "重命名文件" });
  await rename.getByLabel("文件名").fill(renamed);
  await rename.getByRole("button", { name: "保存文件名" }).click();
  const renamedRow = page.getByRole("row").filter({ hasText: renamed });
  await expect(renamedRow).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("row").filter({ hasText: renamed }),
  ).toBeVisible();

  await page.getByRole("checkbox", { name: "选择文件" + renamed }).check();
  await page.getByRole("checkbox", { name: "选择文件" + second }).check();
  await page.getByRole("button", { name: "删除所选" }).click();
  const remove = page.getByRole("dialog", { name: "删除 2 个附件？" });
  const confirm = remove.getByRole("button", { name: "确认删除附件" });
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await expect(renamedRow).toHaveCount(0);
  await expect(secondRow).toHaveCount(0);
});

test("an image finishes uploading at its original position and can be dragged", async ({
  page, browserName,
}, info) => {
  await login(page);
  await page.setViewportSize(browserName === "webkit" ? { width: 390, height: 844 } : { width: 1440, height: 900 });
  const note = await create(page, "note", { body: "图片插入点\n\n另一个位置" });
  await page.goto("/workspace/editor/" + note.id);
  const editor = page.locator(".v3-document");
  let uploadArrived!: () => void;
  const waitingForUpload = new Promise<void>((resolve) => { uploadArrived = resolve; });
  let allowUpload!: () => void;
  const ready = new Promise<void>((resolve) => { allowUpload = resolve; });
  await page.route("**/api/files", async (route) => {
    uploadArrived();
    await ready;
    await route.continue();
  });
  await editor.getByText("图片插入点", { exact: true }).click();
  await page.keyboard.press("End");
  try {
    await page.locator('.v3-toolbar input[type="file"]')
      .setInputFiles(path.resolve("../tests/fixtures/generated/chinese.png"));
    await waitingForUpload;
    await editor.getByText("图片插入点", { exact: true }).click();
    for (let i = 0; i < 20; i++) await page.keyboard.press("ArrowLeft");
    await page.keyboard.insertText("附注 ");
    await expect(editor.getByText("附注 图片插入点", { exact: true })).toBeVisible();
    await editor.getByText("另一个位置", { exact: true }).click();
    for (let i = 0; i < 20; i++) await page.keyboard.press("ArrowRight");
    await page.keyboard.insertText("继续写");
    await expect(
      editor.getByText("附注 图片插入点", { exact: true }),
    ).toBeVisible();
    await expect(
      editor.getByText("另一个位置继续写", { exact: true }),
    ).toBeVisible();
    const editedText = await editor.innerText();
    expect(editedText).toContain("附注 图片插入点");
    expect(editedText).toContain("另一个位置继续写");
  } finally {
    allowUpload();
  }
  const image = editor.locator("img");
  await expect(editor.locator(":scope > p + img + p")).toHaveText("另一个位置继续写");
  expect(await image.getAttribute("src")).toMatch(/^\/api\/files\/\d+\/download$/);
  await image.click();
  const handle = page.getByRole("button", { name: "拖动当前块" });
  const target = editor.getByText("附注 图片插入点", { exact: true });
  await handle.scrollIntoViewIfNeeded();
  const [from, to] = await Promise.all([handle.boundingBox(), target.boundingBox()]);
  expect(from && to).toBeTruthy();
  await page.mouse.move(from!.x + from!.width / 2, from!.y + from!.height / 2);
  await page.mouse.down();
  await page.mouse.move(to!.x + to!.width / 2, to!.y + to!.height / 2, { steps: 6 });
  await page.mouse.up();
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
  await expect.poll(async () => {
    const response = await page.request.get("/api/content/" + note.id);
    return (await response.json()).body;
  }).toMatch(/^!\[图片\]/);
  await page.screenshot({ path: evidencePath("image-order-" + info.project.name + ".png") });
  await page.reload();
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
  await expect(editor.getByText("另一个位置继续写")).toBeVisible();
});

test("long pressing an image moves it and cancelled touches keep its position", async ({ page }) => {
  await login(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const note = await create(page, "note", { body: "第一段\n\n第二段" });
  await page.goto("/workspace/editor/" + note.id);
  const editor = page.locator(".v3-document");
  await editor.getByText("第二段").click();
  await page.keyboard.press("End");
  await page.locator('.v3-toolbar input[type="file"]')
    .setInputFiles(path.resolve("../tests/fixtures/generated/chinese.png"));
  const image = editor.locator("img");
  await expect(image).toBeVisible();
  await image.scrollIntoViewIfNeeded();
  const [start, end] = await Promise.all([image.boundingBox(), editor.getByText("第一段").boundingBox()]);
  expect(start && end).toBeTruthy();
  const points = {
    sx: start!.x + start!.width / 2, sy: start!.y + start!.height / 2,
    ex: end!.x + end!.width / 2, ey: end!.y + end!.height / 2,
  };
  const fire = async (type: string, x: number, y: number) => page.evaluate(({ type, x, y }) => {
    const image = document.querySelector(".v3-document img")!;
    const touch = { identifier: 7, target: image, clientX: x, clientY: y };
    const event = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperties(event, {
      touches: { value: type === "touchend" || type === "touchcancel" ? [] : [touch] },
      changedTouches: { value: [touch] },
    });
    image.dispatchEvent(event);
  }, { type, x, y });

  await fire("touchstart", points.sx, points.sy);
  await fire("touchmove", points.sx, points.sy - 30);
  await page.waitForTimeout(600);
  await expect(page.getByRole("status").filter({ hasText: "移动图片" })).toHaveCount(0);
  await fire("touchend", points.sx, points.sy - 30);
  await fire("touchstart", points.sx, points.sy);
  await expect(page.getByRole("status").filter({ hasText: "移动图片" })).toBeVisible();
  await fire("touchend", -20, -20);
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(0);
  await fire("touchstart", points.sx, points.sy);
  await expect(page.getByRole("status").filter({ hasText: "移动图片" })).toBeVisible();
  await fire("touchcancel", points.ex, points.ey);
  await expect(page.getByRole("status").filter({ hasText: "移动图片" })).toHaveCount(0);
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(0);
  await fire("touchstart", points.sx, points.sy);
  await expect(page.getByRole("status").filter({ hasText: "移动图片" })).toBeVisible();
  await fire("touchmove", points.ex, points.ey);
  await fire("touchend", points.ex, points.ey);
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
  await expect.poll(async () => (await (await page.request.get("/api/content/" + note.id)).json()).body)
    .toMatch(/^!\[图片\]/);
  await page.reload();
  await expect(editor.locator(":scope > img:first-child")).toHaveCount(1);
});

test("source fallback preserves unsupported syntax and never contacts external image hosts", async ({
  page,
}) => {
  await login(page);
  const body =
    "$$x^2$$\n\n![external](https://tracking.invalid/p.png)\n\n<!-- keep -->";
  const note = await create(page, "note", { body });
  const requests: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("tracking.invalid")) requests.push(r.url());
  });
  await page.goto("/workspace/editor/" + note.id);
  await expect(page.locator(".cm-content").first()).toContainText("keep");
  await expect(page.getByText(/外部图片未自动加载/)).toBeVisible();
  expect(requests).toEqual([]);
  expect(
    (await (await page.request.get("/api/content/" + note.id)).json()).body,
  ).toBe(body);
});

test("a non-round-tripping Markdown suffix stays in source mode", async ({
  page,
}) => {
  await login(page);
  const body = "保留末尾空格  \n\n";
  const note = await create(page, "note", { body });
  await page.goto("/workspace/editor/" + note.id);
  await expect(page.locator(".cm-content").first()).toContainText(
    "保留末尾空格",
  );
  await expect(page.getByText(/为保留原始语法/)).toBeVisible();
  expect(
    (await (await page.request.get("/api/content/" + note.id)).json()).body,
  ).toBe(body);
});

test("formulas round-trip through a real note save and the source editor", async ({
  page, browserName,
}, info) => {
  await page.setViewportSize(browserName === "webkit" ? { width: 390, height: 844 } : { width: 1440, height: 900 });
  if (browserName === "webkit") await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await login(page);
  const fenced = "```python\nif ok:\n    print('literal $x$')\n```";
  const body = ["## 定理", "行内 $a^2+b^2=c^2$。", "$$\n\\frac{x}{2}=1\n$$", fenced, "末段"].join("\n\n");
  const note = await create(page, "note", { body });
  const load = async () =>
    (await (await page.request.get("/api/content/" + note.id)).json()).body as string;
  await page.goto("/workspace/editor/" + note.id);

  const editor = page.locator(".v3-document");
  const inline = editor.locator('[data-type="inline-math"]');
  const block = editor.locator('[data-type="block-math"]');
  await expect(inline).toHaveAttribute("data-latex", "a^2+b^2=c^2");
  await expect(block).toHaveAttribute("data-latex", "\\frac{x}{2}=1");
  await expect(editor.locator("pre code")).toContainText("print('literal $x$')");
  expect(await load()).toBe(body);

  await inline.click();
  const dialog = page.getByRole("dialog", { name: "行内公式" });
  const latex = dialog.getByRole("textbox", { name: "LaTeX" });
  await expect(latex).toBeFocused();
  await latex.fill("\\frac{");
  await expect(dialog.getByRole("button", { name: "应用公式" })).toBeDisabled();
  await dialog.getByRole("button", { name: "取消" }).click();
  await expect(dialog).not.toBeVisible();
  await expect(inline).toHaveAttribute("data-latex", "a^2+b^2=c^2");
  expect(await load()).toBe(body);

  await inline.click();
  await latex.fill("m^2+n^2<p^2");
  await expect(dialog.getByLabel("公式预览").locator(".katex")).toBeVisible();
  await expect(dialog.getByLabel("公式预览").locator(".katex-mathml")).toHaveCSS("position", "absolute");
  await expect(dialog).toHaveCSS("opacity", "1");
  await page.screenshot({ path: evidencePath("formula-" + info.project.name + ".png") });
  await dialog.getByRole("button", { name: "应用公式" }).click();
  const updated = body.replace("a^2+b^2=c^2", "m^2+n^2<p^2");
  await expect.poll(load).toBe(updated);

  await editor.getByText("末段", { exact: true }).click();
  await page.keyboard.press("End");
  await page.getByRole("button", { name: "＋ 插入", exact: true }).click();
  await page.getByRole("button", { name: "块级公式", exact: true }).click();
  const blockDialog = page.getByRole("dialog", { name: "块级公式" });
  await blockDialog.getByRole("textbox", { name: "LaTeX" }).fill("\\sqrt{x}");
  await blockDialog.getByRole("button", { name: "应用公式" }).click();
  await expect(block).toHaveCount(2);
  const inserted = updated + "\n\n$$\n\\sqrt{x}\n$$";
  await expect.poll(load).toBe(inserted);

  await page.getByRole("button", { name: "Markdown 源码", exact: true }).click();
  await expect(page.locator(".cm-content").first()).toContainText("sqrt{x}");
  await page.getByRole("button", { name: "可视化编辑", exact: true }).click();
  await expect(block.last()).toHaveAttribute("data-latex", "\\sqrt{x}");
  await page.reload();
  await expect(block.last()).toHaveAttribute("data-latex", "\\sqrt{x}");
  expect(await load()).toBe(inserted);
});
