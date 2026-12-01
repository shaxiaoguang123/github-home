import { expect, test, type Locator, type Page } from "@playwright/test";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { performance } from "node:perf_hooks";
import { create, login, mutate, unique } from "./helpers";
import { evidencePath } from "./evidence";

const evidenceDirectory = evidencePath("motion", "charts");
const indexFile = path.resolve("dist/index.html");
const buildHash = () =>
  createHash("sha256").update(fs.readFileSync(indexFile)).digest("hex");

type CanvasSample = {
  at_ms: number;
  generation: number;
  after_click: boolean;
  hash: string;
  painted: boolean;
  width: number;
  height: number;
};
type NumberSample = {
  at_ms: number;
  text: string;
  opacity: number;
  translate_y: number;
};

async function setMotion(page: Page, value: string) {
  await page.goto("/workspace/settings");
  await page.getByRole("tab", { name: "外观与导航", exact: true }).click();
  await page.getByLabel("动效强度", { exact: true }).selectOption(value);
  const saved = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/settings") &&
      response.request().method() === "PATCH",
  );
  await page.getByRole("button", { name: "保存设置", exact: true }).click();
  expect((await saved).ok()).toBeTruthy();
  await expect(page.locator("html")).toHaveAttribute("data-motion", value);
}

async function studyFixture(
  page: Page,
  categoryId: number,
  title: string,
  minutes: number,
  daysAgo: number,
) {
  const started = await (
    await mutate(page, "/study/start", "POST", {
      title,
      category_id: categoryId,
    })
  ).json();
  await mutate(page, `/study/${started.id}/stop`, "POST");
  const start = new Date(
    Date.now() - daysAgo * 86_400_000 - (minutes + 90) * 60_000,
  );
  await mutate(page, `/study/${started.id}`, "PATCH", {
    started_at: start.toISOString(),
    elapsed_seconds: minutes * 60,
    note: "原创动效验收的合成计时记录，不是用户学习经历。",
  });
  return started.id as number;
}

async function openAnalytics(
  page: Page,
  categoryId: number,
  expectedReviews: number,
) {
  await page.goto("/workspace/analytics");
  await page.getByLabel("统计时间范围", { exact: true }).selectOption("90");
  const loaded = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return (
      url.pathname === "/api/analytics" &&
      url.searchParams.get("days") === "90" &&
      url.searchParams.get("category_id") === String(categoryId)
    );
  });
  await page
    .getByLabel("统计分类", { exact: true })
    .selectOption(String(categoryId));
  const response = await loaded;
  expect(response.ok()).toBeTruthy();
  const data = await response.json();
  expect(data.summary.review_count).toBe(expectedReviews);
  const reviewStat = page
    .locator(".stat-card")
    .filter({ has: page.getByText("累计复习", { exact: true }) });
  await expect(reviewStat.locator(".stat-number")).toHaveText(
    new RegExp(`^${expectedReviews}\\s*次$`),
  );
  const chart = page.getByRole("img", {
    name: "每日学习分钟趋势",
    exact: true,
  });
  await expect(chart.locator("canvas").first()).toBeVisible();
  await chart.scrollIntoViewIfNeeded();
  // This is a documented animation baseline, not a network-readiness sleep.
  await page.waitForTimeout(650);
  return { data, chart };
}

async function beginCanvasProbe(tab: Locator) {
  await tab.evaluate((trigger) => {
    const started = performance.now();
    const state = {
      samples: [] as CanvasSample[],
      active: true,
      clicked: false,
      sample,
    };
    (window as any).__chartMotionProbe = state;
    let previous: HTMLCanvasElement | null = null;
    let generation = 0;
    trigger.addEventListener(
      "click",
      () => {
        state.clicked = true;
      },
      { capture: true, once: true },
    );
    function sample(): CanvasSample | null {
      const canvas = document.querySelector<HTMLCanvasElement>(
        '.analytics-charts [role="img"][aria-label="每日学习分钟趋势"] canvas',
      );
      if (!canvas?.width || !canvas.height) return null;
      if (canvas !== previous) {
        generation++;
        previous = canvas;
      }
      const pixels = canvas
        .getContext("2d")!
        .getImageData(0, 0, canvas.width, canvas.height).data;
      let hash = 2166136261,
        painted = false;
      for (let n = 0; n < pixels.length; n += 16) {
        for (let channel = 0; channel < 4; channel++) {
          hash = Math.imul(hash ^ pixels[n + channel], 16777619);
        }
        if (pixels[n + 3]) painted = true;
      }
      return {
        at_ms: performance.now() - started,
        generation,
        after_click: state.clicked,
        hash: (hash >>> 0).toString(16),
        painted,
        width: canvas.width,
        height: canvas.height,
      };
    }
    function read() {
      const observed = sample();
      if (observed) state.samples.push(observed);
      if (state.active && performance.now() - started < 5000)
        requestAnimationFrame(read);
    }
    read(); // Capture the settled daily frame before Playwright dispatches the real click.
  });
}

async function currentCanvas(page: Page): Promise<CanvasSample | null> {
  return page.evaluate(() => (window as any).__chartMotionProbe.sample());
}

async function captureFrames(
  page: Page,
  target: Locator,
  label: string,
  action: () => Promise<unknown>,
) {
  const box = await target.boundingBox();
  expect(box).toBeTruthy();
  // Use page.screenshot with the observed rectangle. Locator screenshots wait
  // for stability and would skip precisely the animation being reviewed.
  const viewport = page.viewportSize()!;
  const x = Math.max(0, box!.x - 5);
  const y = Math.max(0, box!.y - 20);
  const clip = {
    x,
    y,
    width: Math.min(viewport.width - x, box!.width + 10),
    height: Math.min(viewport.height - y, box!.height + 40),
  };
  const started = performance.now();
  await action();
  const frames = [];
  for (const [index, requested] of [0, 90, 190, 330, 570].entries()) {
    const remaining = requested - (performance.now() - started);
    if (remaining > 0) await page.waitForTimeout(remaining);
    const filename = `${label}-${String(index).padStart(2, "0")}.png`;
    const captureStarted = performance.now() - started;
    await page.screenshot({
      path: path.join(evidenceDirectory, filename),
      clip,
      animations: "allow",
      caret: "hide",
    });
    frames.push({
      filename,
      requested_ms: requested,
      capture_started_ms: captureStarted,
      capture_finished_ms: performance.now() - started,
    });
  }
  return frames;
}

test("chart motion · real data, day/week/month, number changes and reduced motion", async ({
  page,
  browser,
}, testInfo) => {
  test.setTimeout(150_000);
  fs.mkdirSync(evidenceDirectory, { recursive: true });
  const initialBuild = buildHash();
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({
    colorScheme: "light",
    reducedMotion: "no-preference",
  });
  // Read-only observation of real numeric element styles after document load.
  // It never supplies statistics, writes DOM nodes or drives an animation.
  await page.addInitScript(() => {
    const samples: NumberSample[] = [];
    (window as any).__chartMotionNumbers = samples;
    const began = performance.now();
    let firstSeen: number | undefined;
    const read = () => {
      const number = document.querySelectorAll<HTMLElement>(
        ".dashboard-stats .stat-number > span",
      )[3];
      if (number) {
        firstSeen ??= performance.now();
        const style = getComputedStyle(number);
        samples.push({
          at_ms: performance.now() - firstSeen,
          text: number.textContent || "",
          opacity: Number(style.opacity),
          translate_y:
            style.transform === "none"
              ? 0
              : new DOMMatrixReadOnly(style.transform).m42,
        });
      }
      if (
        (firstSeen === undefined && performance.now() - began < 10_000) ||
        (firstSeen !== undefined && performance.now() - firstSeen < 1200)
      )
        requestAnimationFrame(read);
    };
    requestAnimationFrame(read);
  });
  await login(page);
  const settings = await (await page.request.get("/api/settings")).json();
  const originalMotion = settings.motion || "standard";
  await setMotion(page, "standard");
  const prefix = unique("图表与数字动效");
  const category = await (
    await mutate(page, "/categories", "POST", { name: prefix })
  ).json();
  const questionIds: number[] = [];
  const titles: string[] = [];
  for (let i = 0; i < 8; i++) {
    const title = `${prefix} · 原创回忆问题 ${i + 1}`;
    const question = await create(page, "question", {
      title,
      category_id: category.id,
      answer: `原创验收答案 ${i + 1}，用于真实复习数据。`,
    });
    questionIds.push(question.id);
    titles.push(title);
    await mutate(page, `/reviews/${question.id}`, "POST", {
      rating: (i % 4) + 1,
      duration_seconds: 20 + i,
      answer: `原创自测回答 ${i + 1}`,
      request_id: `${prefix}-review-${i}`,
    });
  }
  const studyIds = [];
  for (const [index, daysAgo] of [40, 32, 24, 16, 8, 4, 1, 0].entries()) {
    studyIds.push(
      await studyFixture(
        page,
        category.id,
        `${prefix} · 原创计时 ${index + 1}`,
        [12, 18, 22, 28, 36, 42, 45, 50][index],
        daysAgo,
      ),
    );
  }
  const results: any[] = [];
  try {
    for (const mode of ["normal", "reduced"] as const) {
      await page.emulateMedia({
        reducedMotion: mode === "reduced" ? "reduce" : "no-preference",
      });
      expect(
        await page.evaluate(
          () => matchMedia("(prefers-reduced-motion: reduce)").matches,
        ),
      ).toBe(mode === "reduced");
      const expectedReviews = mode === "normal" ? 8 : 9;
      const { data, chart } = await openAnalytics(
        page,
        category.id,
        expectedReviews,
      );
      expect(
        data.trend.reduce((sum: number, row: any) => sum + row.seconds, 0),
      ).toBe(253 * 60);
      const weekTab = page.getByRole("tab", { name: "按周汇总", exact: true });
      const instanceId = await chart.getAttribute("_echarts_instance_");
      expect(instanceId).toBeTruthy();
      await beginCanvasProbe(weekTab);
      const chartFrames = await captureFrames(
        page,
        chart,
        `${mode}-chart`,
        () => weekTab.click(),
      );
      // The chart animates for 400ms. Observe its settled weekly endpoint as well as the transition.
      await page.waitForFunction(() => {
        const after = (
          (window as any).__chartMotionProbe.samples as CanvasSample[]
        ).filter((s) => s.after_click);
        return (
          after.length >= 3 &&
          after.at(-1)!.at_ms - after[0].at_ms >= 650 &&
          after
            .slice(-3)
            .every((s) => s.painted && s.hash === after.at(-1)!.hash)
        );
      });
      const canvasSamples = await page.evaluate(() => {
        (window as any).__chartMotionProbe.active = false;
        return (window as any).__chartMotionProbe.samples as CanvasSample[];
      });
      const generation = Math.max(
        ...canvasSamples.map((sample) => sample.generation),
      );
      expect(generation).toBe(1);
      await expect(chart).toHaveAttribute("_echarts_instance_", instanceId!);
      const before = canvasSamples.filter((sample) => !sample.after_click);
      const afterClick = canvasSamples.filter((sample) => sample.after_click);
      expect(before.length).toBeGreaterThan(0);
      const dailyHash = before[0].hash,
        weeklyHash = afterClick.at(-1)!.hash;
      expect(
        before.every((sample) => sample.painted && sample.hash === dailyHash),
      ).toBeTruthy();
      expect(weeklyHash).not.toBe(dailyHash);
      const firstChange = afterClick.findIndex(
        (sample) => sample.hash !== dailyHash,
      );
      expect(firstChange).toBeGreaterThanOrEqual(0);
      const updating = afterClick.slice(firstChange);
      const intermediates = new Set(
        updating
          .filter(
            (sample) =>
              sample.painted &&
              sample.hash !== dailyHash &&
              sample.hash !== weeklyHash,
          )
          .map((sample) => sample.hash),
      );
      if (mode === "normal") {
        expect(intermediates.size).toBeGreaterThan(1);
      } else {
        expect(
          updating.every(
            (sample) => sample.painted && sample.hash === weeklyHash,
          ),
        ).toBeTruthy();
      }
      await expect(
        page.getByRole("tab", { name: "按周汇总", exact: true }),
      ).toHaveAttribute("aria-selected", "true");
      // All aggregation changes are genuine controls, not ECharts API injection.
      await page.getByRole("tab", { name: "按月汇总", exact: true }).click();
      await expect(
        page.getByRole("tab", { name: "按月汇总", exact: true }),
      ).toHaveAttribute("aria-selected", "true");
      await page.waitForTimeout(650);
      await chart.screenshot({
        path: path.join(evidenceDirectory, `${mode}-month-settled.png`),
      });
      const month = await currentCanvas(page);
      expect(month?.painted).toBeTruthy();
      expect(month!.hash).not.toBe(weeklyHash);
      for (const name of ["按日观察", "按周汇总", "按月汇总"])
        await page.getByRole("tab", { name, exact: true }).click();
      await expect(
        page.getByRole("tab", { name: "按月汇总", exact: true }),
      ).toHaveAttribute("aria-selected", "true");
      await expect(page.locator(".analytics-charts [role='img']")).toHaveCount(
        4,
      );

      await page.waitForTimeout(650);
      const settled = await currentCanvas(page);
      expect(settled?.hash).toBe(month!.hash);
      expect(settled?.generation).toBe(1);
      await expect(chart).toHaveAttribute("_echarts_instance_", instanceId!);

      const reviewStat = page
        .locator(".stat-card")
        .filter({ has: page.getByText("累计复习", { exact: true }) });
      await reviewStat.click();
      await expect(page).toHaveURL(/\/workspace\/reviews$/);
      await page.getByRole("tab", { name: "全部卡片", exact: true }).click();
      await expect(
        page.getByRole("heading", { name: titles[0], exact: true }),
      ).toBeVisible();
      const returned = await openAnalytics(page, category.id, expectedReviews);
      const exitStarted = performance.now();
      await page.getByRole("tab", { name: "按周汇总", exact: true }).click();
      await page.getByRole("link", { name: "工作台概览", exact: true }).click();
      await expect(page).toHaveURL(/\/workspace$/);
      const exitMs = performance.now() - exitStarted;
      await expect(page.locator(".analytics-charts canvas")).toHaveCount(0);
      const beforeStats = await (
        await page.request.get("/api/analytics")
      ).json();
      const number = page
        .locator(".dashboard-stats .stat-number > span")
        .nth(3);
      const numberCard = page.locator(".dashboard-stats .stat-card").nth(3);
      const beforeValue = beforeStats.summary.mastered as number;
      await expect(number).toHaveText(beforeValue.toLocaleString());
      // A new genuine rating changes a controlled question from forgotten to
      // mastered. Unlike "today minutes", this fixture is safe at midnight.
      await mutate(
        page,
        `/reviews/${questionIds[mode === "normal" ? 0 : 4]}`,
        "POST",
        {
          rating: 4,
          duration_seconds: 35,
          answer: `${prefix} · ${mode} 原创第二次回答`,
          request_id: `${prefix}-${mode}-number-update`,
        },
      );
      const after = await (await page.request.get("/api/analytics")).json();
      const afterValue = after.summary.mastered as number;
      expect(afterValue).toBe(beforeValue + 1);
      await page.reload({ waitUntil: "domcontentloaded" });
      await number.waitFor({ state: "attached" });
      const numberFrames = await captureFrames(
        page,
        numberCard,
        `${mode}-number`,
        async () => {},
      );
      await expect(number).toHaveText(afterValue.toLocaleString());
      await page.waitForTimeout(650);
      const numericSamples = await page.evaluate(
        () => (window as any).__chartMotionNumbers as NumberSample[],
      );
      const displayed = numericSamples.filter(
        (sample) => sample.text === afterValue.toLocaleString(),
      );
      expect(displayed.length).toBeGreaterThan(2);
      if (mode === "normal") {
        expect(
          displayed.some(
            (sample) => sample.opacity < 0.95 || sample.translate_y > 0.1,
          ),
        ).toBe(true);
        expect(displayed.at(-1)!.opacity).toBeCloseTo(1, 2);
      } else {
        expect(
          displayed.every(
            (sample) => sample.opacity === 1 && sample.translate_y === 0,
          ),
        ).toBe(true);
      }
      results.push({
        mode,
        review_count: returned.data.summary.review_count,
        study_seconds: data.trend.reduce(
          (sum: number, row: any) => sum + row.seconds,
          0,
        ),
        chart_frames: chartFrames,
        canvas_samples: canvasSamples,
        final_canvas_generation: generation,
        distinct_canvas_states: new Set(
          canvasSamples
            .filter((sample) => sample.painted)
            .map((sample) => sample.hash),
        ).size,
        settled_daily_hash: dailyHash,
        settled_weekly_hash: weeklyHash,
        intermediate_painted_states: intermediates.size,
        settled_monthly_hash: month!.hash,
        rapid_final_hash: settled!.hash,
        same_chart_instance_after_rapid_switches: true,
        number_frames: numberFrames,
        number_label: "已掌握知识",
        number_before: beforeValue,
        number_after: afterValue,
        number_samples: displayed,
        aggregation_tabs: ["day", "week", "month"],
        rapid_sequence: ["day", "week", "month"],
        exit_after_week_click_ms: exitMs,
        review_detail_visible: titles[0],
      });
    }
    expect(errors).toEqual([]);
    expect(buildHash()).toBe(initialBuild);
    const report = {
      generated_at: new Date().toISOString(),
      browser: browser.version(),
      build_index_sha256: initialBuild,
      viewport: { width: 1440, height: 900 },
      source:
        "Actual UI actions and original records via authenticated backend APIs; read-only CSS/canvas sampling and browser PNG captures; no DOM/network/animation simulation",
      fixture: {
        category_id: category.id,
        question_ids: questionIds,
        initial_review_records: 8,
        total_review_records: 10,
        study_ids: studyIds,
        original_synthetic: true,
      },
      page_errors: errors,
      results,
      trace:
        "External Playwright output directory; deliberately not committed because traces may include session headers.",
    };
    const reportPath = path.join(
      evidenceDirectory,
      "chart-motion-results.json",
    );
    fs.writeFileSync(reportPath, JSON.stringify(report, null, 2));
    await testInfo.attach("chart-motion-observations", {
      path: reportPath,
      contentType: "application/json",
    });
  } finally {
    if (originalMotion !== "standard") await setMotion(page, originalMotion);
  }
});
