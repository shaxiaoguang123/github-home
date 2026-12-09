import { expect, test } from "@playwright/test";
import { login, mutate, unique } from "./helpers";

test("long plan content wraps without hiding actions or widening the workspace", async ({
  page,
}, info) => {
  await page.addInitScript(() => localStorage.setItem("margin-theme", "system"));
  await login(page);
  const created: number[] = [];
  const samples = [
    {
      title: unique("长中文计划") + "持续整理知识并练习面试表达".repeat(6),
      body: "原创合成计划，用于验证中文标题正常换行。",
    },
    {
      title:
        unique("无空格英文计划") +
        " " +
        "ReferenceCountingOwnershipAndExceptionSafety".repeat(4),
      body: "UnbrokenDocumentationReference".repeat(5),
    },
    {
      title: unique("标识符计划") + " 9d39e7c026b44a17aeaa598f13b3efff",
      body:
        "https://example.invalid/documentation/" + "0123456789abcdef".repeat(9),
    },
  ];
  try {
    for (const sample of samples) {
      const plan = await (
        await mutate(page, "/plans", "POST", { ...sample, kind: "long" })
      ).json();
      created.push(plan.id);
    }
    const milestoneTitle = unique("长里程碑与上级目标");
    const milestone = await (
      await mutate(page, "/plans", "POST", {
        title: milestoneTitle,
        kind: "long",
        parent_id: created[1],
        extra: {
          milestones: [
            {
              id: "synthetic-long-milestone",
              title:
                "ImplementationAcceptanceChecklistWithoutWordSeparators".repeat(
                  3,
                ),
              completed: false,
            },
          ],
        },
      })
    ).json();
    created.push(milestone.id);
    await page.goto("/workspace/plans");
    await expect(
      page.getByRole("heading", { name: milestoneTitle, exact: true }),
    ).toBeVisible();
    for (const sample of samples) {
      await expect(
        page.getByRole("heading", { name: sample.title, exact: true }),
      ).toHaveText(sample.title);
    }

    for (const [width, height] of [
      [360, 800],
      [375, 667],
      [390, 844],
      [768, 1024],
      [1440, 900],
    ]) {
      await page.setViewportSize({ width, height });
      for (const theme of ["light", "dark"] as const) {
        await page.emulateMedia({
          colorScheme: theme,
          reducedMotion: "reduce",
        });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await page.evaluate(async () => {
          await document.fonts.ready;
          await new Promise(requestAnimationFrame);
          await new Promise(requestAnimationFrame);
          window.scrollTo(0, 0);
        });
        const layout = await page.evaluate(() => ({
          width: window.innerWidth,
          documentWidth: document.documentElement.scrollWidth,
          overflow: Array.from(document.querySelectorAll(".plan-card")).flatMap(
            (card) =>
              Array.from(
                card.querySelectorAll(
                  "h2, p, .milestone-list span, .plan-card-top button",
                ),
              )
                .filter((element) => {
                  const bounds = element.getBoundingClientRect();
                  return (
                    bounds.right > window.innerWidth + 0.5 ||
                    bounds.left < -0.5 ||
                    element.scrollWidth > element.clientWidth + 1
                  );
                })
                .map((element) => ({
                  tag: element.tagName,
                  text: element.textContent?.slice(0, 80),
                })),
          ),
        }));
        expect(layout.documentWidth, `${width}px ${theme}`).toBeLessThanOrEqual(
          layout.width,
        );
        expect(layout.overflow, `${width}px ${theme}`).toEqual([]);
        if (width === 360 || width === 375) {
          await page.screenshot({
            path: info.outputPath(`plans-long-content-${width}-${theme}.png`),
            animations: "disabled",
          });
        }
      }
    }

    // The controls must still work; clipping overflow is not a valid repair.
    await page.setViewportSize({ width: 360, height: 800 });
    const card = page.locator(".plan-card").filter({
      has: page.getByRole("heading", { name: milestoneTitle, exact: true }),
    });
    await card.getByRole("button", { name: "编辑计划", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "编辑学习计划" });
    await expect(dialog.getByLabel("计划标题", { exact: true })).toHaveValue(
      milestoneTitle,
    );
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    // The checkbox is server-confirmed: wait for persistence before checking UI.
    const saved = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `/api/plans/${milestone.id}` &&
        response.request().method() === "PATCH",
    );
    await card.getByRole("checkbox").click();
    expect((await saved).status()).toBe(200);
    await expect(card.getByRole("checkbox")).toBeChecked();
    await expect(card.locator(".plan-card-progress strong")).toHaveText("100%");
    await page.reload();
    await expect(card.getByRole("checkbox")).toBeChecked();
  } finally {
    for (const id of created.reverse()) {
      await mutate(page, `/plans/${id}`, "DELETE");
    }
  }
});
