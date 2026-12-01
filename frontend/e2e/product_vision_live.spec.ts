import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { csrf, login, mutate } from "./helpers";

test("opt-in api2 · 单页图像建议、重开恢复、人工校对文字保持原样", async ({
  page,
}) => {
  test.skip(
    process.env.MARGIN_LIVE_PAGE_VISION !== "1",
    "Requires local api2 and an explicitly enabled isolated worker",
  );
  test.setTimeout(240_000);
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
        name: "视觉复核原创样页.pdf",
        mimeType: "application/pdf",
        buffer: Buffer.concat([
          await readFile("../tests/fixtures/generated/review-spread.pdf"),
          Buffer.from("\n% review " + Date.now()),
        ]),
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
  await page.goto("/workspace/import/" + id);
  await page.getByRole("button", { name: "文字校对", exact: true }).click();
  await page.getByLabel("原始资料页码").selectOption("1");
  await page.getByText("用视觉模型核对此页", { exact: true }).click();
  await page.getByLabel("接收完整页图的模型").selectOption(model.id);
  const posted = page.waitForResponse(
    (r) => r.url().endsWith("/inspect-page") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "发送第 2 页完整图像并复核" }).click();
  const response = await posted;
  expect(response.ok()).toBeTruthy();
  expect(response.request().postDataJSON()).toMatchObject({
    page: 2,
    allow_page_image: true,
    model_id: model.id,
  });
  const { job_id } = await response.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/ai/jobs/" + job_id)).json())
          .status,
      { timeout: 190_000, intervals: [2000, 5000, 10000] },
    )
    .toBe("completed");
  const job = await (await page.request.get("/api/ai/jobs/" + job_id)).json();
  expect(job.model_snapshot.provider.id).toBe("local-api2");
  expect(job.results[0].page).toBe(2);
  expect(job.results[0].body_md.trim().length).toBeGreaterThan(0);
  await page.reload();
  await page.getByRole("button", { name: "文字校对", exact: true }).click();
  await page.getByLabel("原始资料页码").selectOption("1");
  await page.getByText("用视觉模型核对此页", { exact: true }).click();
  await expect(
    page.getByRole("region", { name: "页图复核建议" }),
  ).toBeVisible();
  const after = await (await page.request.get("/api/import/" + id)).json();
  expect(after.pages).toEqual(before.pages);
  expect(after.result_ids).toEqual(before.result_ids);
});
