import { expect, test } from "@playwright/test";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import { evidencePath } from "./evidence";
import { csrf, login, showImportSource } from "./helpers";

for (const width of [390, 768, 1366, 1440, 1920]) {
  for (const theme of ["light", "dark"] as const) {
    test(`source overlay at ${width} in ${theme}`, async ({ page }) => {
      const heights: Record<number, number> = {
        390: 844,
        768: 1024,
        1366: 768,
        1440: 900,
        1920: 1080,
      };
      await page.setViewportSize({ width, height: heights[width] });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.addInitScript(
        (t) => localStorage.setItem("margin-theme", t),
        theme,
      );
      await login(page);
      const up = await page.request.post("/api/import", {
        headers: { "X-CSRF-Token": await csrf(page) },
        multipart: {
          file: {
            name: "native.pdf",
            mimeType: "application/pdf",
            buffer: await readFile("../tests/fixtures/generated/native.pdf"),
          },
        },
      });
      expect(up.ok()).toBeTruthy();
      const { id } = await up.json();
      await expect
        .poll(
          async () =>
            (await (await page.request.get(`/api/import/${id}`)).json()).status,
        )
        .toBe("ready");
      const ir = await (await page.request.get(`/api/import/${id}/ir`)).json();
      await page.goto(`/workspace/import/${id}`);
  await page.getByRole("button", {name: "文字校对", exact: true}).click();
      await showImportSource(page);
      const polygon = page.locator(".document-sheet polygon").first();
      await expect(polygon).toBeVisible();
      await page
        .locator(".document-sheet img")
        .evaluate((el) => (el as HTMLImageElement).decode());
      await polygon.click();
      await expect(page.locator(".document-selection")).toHaveText(
        ir.blocks[0].raw_text,
      );
      const select = page.getByLabel("原文定位");
      await select.selectOption(ir.blocks[1].id);
      await expect(page.locator(".document-selection")).toHaveText(
        ir.blocks[1].raw_text,
      );
      for (const zoom of [100, 120]) {
        if (zoom !== 100)
          await page.getByRole("button", { name: "放大原图" }).click();
        const norm = ir.blocks[0].regions[0].polygon;
        // Sample both boxes in one animation frame; the viewport can scroll after selecting a block.
        const { measured, image } = await polygon.evaluate((el) => ({
          measured: el.getBoundingClientRect().toJSON(),
          image: el.closest(".document-sheet")!.querySelector("img")!.getBoundingClientRect().toJSON(),
        }));
        const xs = norm.map((p: number[]) => p[0]),
          ys = norm.map((p: number[]) => p[1]);
        const errors = [
          Math.abs(image!.x + Math.min(...xs) * image!.width - measured!.x),
          Math.abs(image!.y + Math.min(...ys) * image!.height - measured!.y),
          Math.abs(
            (Math.max(...xs) - Math.min(...xs)) * image!.width -
              measured!.width,
          ),
          Math.abs(
            (Math.max(...ys) - Math.min(...ys)) * image!.height -
              measured!.height,
          ),
        ];
        expect(Math.max(...errors), JSON.stringify({zoom, norm, measured, image, errors})).toBeLessThan(3);
      }
      const folder = evidencePath("screenshots", "v2-geometry");
      await mkdir(folder, { recursive: true });
      await page
        .locator(".document-reader")
        .screenshot({ path: path.join(folder, `${width}-${theme}.png`) });
      await page.goto(
        `/workspace/import/${id}?version=${ir.document_version}&block=${ir.blocks[1].id}`,
      );
      await expect(page.locator(".document-selection")).toHaveText(
        ir.blocks[1].raw_text,
      );
    });
  }
}
