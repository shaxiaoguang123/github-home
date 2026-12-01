import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { csrf, login, mutate } from "./helpers";

test("opt-in api2 · 公开教材公式、二维表、原文块与本机草稿", async ({
  page,
}, info) => {
  const source = process.env.MARGIN_OPENINTRO_ANOVA_PDF;
  test.skip(
    !source || process.env.MARGIN_LIVE_TRANSCRIPTION !== "1",
    "Requires the specified openly licensed PDF and a local api2 worker",
  );
  test.setTimeout(660_000);
  const original = await readFile(source!);
  expect(createHash("sha256").update(original).digest("hex")).toBe(
    "681f9d7e173f0e63734741351c35a2e3adf903605b2aff3869d6d8e79f295175",
  );
  const subset = execFileSync(
    "uv",
    [
      "run",
      "--directory",
      "..",
      "--locked",
      "python",
      "-c",
      `import io
import sys
from pypdf import PdfReader, PdfWriter

reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
writer = PdfWriter()
for page_number in (6, 10, 7):
    writer.add_page(reader.pages[page_number - 1])
out = io.BytesIO()
writer.write(out)
sys.stdout.buffer.write(out.getvalue())`,
    ],
    { input: original },
  );
  await login(page);
  const request = { source: "local", conflict: "update" };
  const preview = await (
    await mutate(page, "/ai/config/preview", "POST", request)
  ).json();
  const model = preview.config.models.find(
    (m: { provider_id: string }) => m.provider_id === "local-api2",
  );
  expect(model).toBeTruthy();
  expect(preview.configured["local-api2"]).toBeTruthy();
  await mutate(page, "/ai/config/confirm", "POST", {
    ...request,
    preview_hash: preview.preview_hash,
  });
  const upload = await page.request.post("/api/import", {
    headers: { "X-CSRF-Token": await csrf(page) },
    multipart: {
      file: {
        name: "公开 ANOVA 教材选页.pdf",
        mimeType: "application/pdf",
        buffer: Buffer.concat([subset, Buffer.from("\n% run " + Date.now())]),
      },
    },
  });
  expect(upload.ok()).toBeTruthy();
  const { id } = await upload.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/import/" + id)).json()).status,
    )
    .toBe("ready");
  const before = await (await page.request.get("/api/import/" + id)).json();
  const ir = await (await page.request.get("/api/import/" + id + "/ir")).json();
  const tableAnchor = ir.blocks.find(
    (b: { page: number; raw_text: string }) =>
      b.page === 2 && b.raw_text.startsWith("lecture 2 "),
  ).id;
  const runs: { page: number; focus: string; block: string; job: number }[] =
    [];
  for (const [p, focus, block] of [
    [1, "formula", ""],
    [2, "formula", ""],
    [2, "table", tableAnchor],
    [3, "table", ""],
  ] as const) {
    await page.goto("/workspace/import/" + id);
    await page.getByRole("button", { name: "文字校对", exact: true }).click();
    await page.getByLabel("原始资料页码").selectOption(String(p - 1));
    const panel = page.locator(".page-image-review");
    await panel.locator("summary").click();
    await panel.getByLabel("接收完整页图的模型").selectOption(model.id);
    await panel.getByLabel("复核重点").selectOption(focus);
    await panel.getByLabel("原文范围").selectOption(block);
    await expect(
      panel.getByRole("region", { name: "页图复核建议" }),
    ).toHaveCount(0);
    const request = page.waitForResponse(
      (r) =>
        r.url().endsWith("/inspect-page") && r.request().method() === "POST",
    );
    await panel
      .getByRole("button", { name: `发送第 ${p} 页完整图像并复核` })
      .click();
    const response = await request;
    expect(response.ok()).toBeTruthy();
    expect(response.request().postDataJSON()).toMatchObject({
      allow_page_image: true,
      page: p,
      focus,
      block_id: block || null,
      model_id: model.id,
    });
    const { job_id } = await response.json();
    await expect
      .poll(
        async () =>
          (await (await page.request.get("/api/ai/jobs/" + job_id)).json())
            .status,
        { timeout: 140000, intervals: [1500, 4000, 9000] },
      )
      .toBe("completed");
    const job = await (await page.request.get("/api/ai/jobs/" + job_id)).json();
    const output = job.results[0];
    expect(job.model_snapshot.provider.id).toBe("local-api2");
    expect(output).toMatchObject({
      page: p,
      focus,
      target_block_id: block || null,
      preview_sha256: ir.pages[p - 1].preview_sha256,
    });
    expect(output.transcription_md.trim().length).toBeGreaterThan(0);
    await writeFile(info.outputPath(`${p}-${focus}.json`), JSON.stringify(job));
    runs.push({ page: p, focus, block, job: job_id });
    const result = panel.getByRole("region", { name: "页图复核建议" });
    await expect(result).toBeVisible();
    await result.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath(`${p}-${focus}.png`) });
    if (block) {
      await page.setViewportSize({ width: 390, height: 844 });
      await result.scrollIntoViewIfNeeded();
      await page.screenshot({ path: info.outputPath("table-390.png") });
      await expect(
        result.getByRole("link", { name: "定位原文 · " + tableAnchor }),
      ).toBeVisible();
      expect(
        await result
          .getByRole("link", { name: "定位原文 · " + tableAnchor })
          .getAttribute("href"),
      ).toContain("block=" + tableAnchor);
      await page.setViewportSize({ width: 1440, height: 900 });
      const editor = page.locator(".import-correction .cm-content").first();
      const text = await editor.innerText();
      await result.getByRole("button", { name: "附到本页校对草稿" }).click();
      await expect(editor).toContainText(
        output.transcription_md.split("\n")[0],
      );
      expect((await editor.innerText()).length).toBeGreaterThan(text.length);
      const persisted = await (
        await page.request.get("/api/import/" + id)
      ).json();
      expect(persisted.pages).toEqual(before.pages);
      expect(persisted.result_ids).toEqual([]);
      page.once("dialog", (d) => d.accept());
      await page.reload();
    }
  }
  await page.goto("/workspace/import/" + id);
  await page.getByRole("button", { name: "文字校对", exact: true }).click();
  await page.getByLabel("原始资料页码").selectOption("1");
  const panel = page.locator(".page-image-review");
  await panel.locator("summary").click();
  await panel.getByLabel("复核重点").selectOption("table");
  await expect(panel.getByRole("region")).toHaveCount(0);
  await panel.getByLabel("原文范围").selectOption(tableAnchor);
  await expect(
    panel.getByRole("region", { name: "页图复核建议" }),
  ).toBeVisible();
  await expect(panel).toContainText("任务 #" + runs[2].job);
  expect(
    (await (await page.request.get("/api/import/" + id)).json()).result_ids,
  ).toEqual([]);
});
