import { test, expect } from "@playwright/test";
import { login, create } from "./helpers";

test("workspace width matrix including landscape phones", async ({
  page,
}, info) => {
  test.setTimeout(300000);
  await login(page);
  const note = await create(page, "note", { body: "## 文档\n\n正文" });
  const question = await create(page, "question");
  for (const path of [
    "notebooks",
    "editor/" + note.id,
    "content/question",
    "questions/" + question.id,
    "import",
    "models",
    "practice",
    "plans",
    "calendar",
    "settings",
  ]) {
    await page.goto("/workspace/" + path);
    await expect(page.locator("#workspace-main").first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    for (const [width, height] of [
      [360, 800],
      [375, 667],
      [390, 844],
      [393, 852],
      [430, 932],
      [844, 390],
      [768, 1024],
      [1024, 768],
      [1366, 768],
      [1440, 900],
      [1536, 864],
      [1920, 1080],
      [2560, 1440],
      [3440, 1440],
    ]) {
      await page.setViewportSize({ width, height });
      for (const theme of ["light", "dark"] as const) {
        await page.emulateMedia({
          colorScheme: theme,
          reducedMotion: "reduce",
        });
        await page.evaluate(
          () =>
            new Promise<void>((resolve) =>
              requestAnimationFrame(() =>
                requestAnimationFrame(() => resolve()),
              ),
            ),
        );
        expect
          .soft(
            await page.evaluate(
              () => document.documentElement.scrollWidth <= innerWidth,
            ),
            path + " " + width + " " + theme,
          )
          .toBeTruthy();
        if ([390, 1440].includes(width))
          await page.screenshot({
            path: info.outputPath(
              path.replace("/", "-") + "-" + width + "-" + theme + ".png",
            ),
            animations: "disabled",
          });
      }
    }
  }
});
