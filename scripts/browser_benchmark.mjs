// Real-browser companion to browser_benchmark.py. Credentials arrive only on
// stdin; no authentication secrets, storage state or request headers are saved.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(path.join(root, "frontend/package.json"));
const { chromium, expect } = require("@playwright/test");
const playwrightVersion = require("@playwright/test/package.json").version;
let input = "";
for await (const chunk of process.stdin) input += chunk;
const config = JSON.parse(input);
fs.mkdirSync(config.screenshots, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  args: ["--no-sandbox"],
});
const context = await browser.newContext({
  baseURL: config.baseURL,
  viewport: { width: 1440, height: 900 },
  locale: "zh-CN",
  timezoneId: "Asia/Shanghai",
  colorScheme: "light",
  reducedMotion: "no-preference",
});
const page = await context.newPage();
page.setDefaultTimeout(30_000);
const pageErrors = [];
page.on("pageerror", (error) => pageErrors.push(error.message));
const round = (number) => Math.round(number * 1000) / 1000;
const apiMatch = (url, pathname, query = {}) => {
  const parsed = new URL(url);
  return (
    parsed.pathname === pathname &&
    Object.entries(query).every(
      ([key, value]) => (parsed.searchParams.get(key) || "") === String(value),
    )
  );
};
async function frames() {
  await page.evaluate(
    () =>
      new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(resolve));
      }),
  );
}
async function waitContent(payload, expectedPage = 1) {
  assert(payload.items.length > 0, "Expected real nonempty content response");
  await page.waitForFunction(
    ({ total, title, count, pageNumber }) => {
      const rows = document.querySelectorAll(".question-row");
      return (
        document.querySelector(".filter-total")?.textContent?.trim() ===
          `${total} 条` &&
        rows.length === count &&
        rows[0]?.querySelector(".question-title")?.textContent === title &&
        document.querySelector(".pagination > span")?.textContent?.trim() ===
          `第 ${pageNumber} 页`
      );
    },
    {
      total: payload.total,
      title: payload.items[0].title,
      count: payload.items.length,
      pageNumber: expectedPage,
    },
    { polling: "raf" },
  );
  await frames();
}
async function requestMeasurement(action, pathname, query, ready) {
  const at = new Date().toISOString();
  const start = performance.now();
  let responseMs;
  const pending = page
    .waitForResponse(
      (response) =>
        response.request().method() === "GET" &&
        apiMatch(response.url(), pathname, query),
    )
    .then((response) => {
      responseMs = performance.now() - start;
      return response;
    });
  await action();
  const response = await pending;
  assert.equal(response.status(), 200, `${pathname} must succeed`);
  const payload = await response.json();
  await ready(payload);
  const duration = performance.now() - start;
  await response.finished();
  const timing = response.request().timing();
  const network =
    timing.responseEnd >= 0 && timing.requestStart >= 0
      ? timing.responseEnd - timing.requestStart
      : null;
  return {
    at,
    duration_ms: round(duration),
    api_response_observed_ms: round(responseMs),
    api_request_to_body_end_ms: network === null ? null : round(network),
    request_started_after_action_ms: round(timing.startTime - Date.parse(at)),
    response_total: payload.total ?? null,
    response_items: payload.items?.length ?? null,
    first_title: payload.items?.[0]?.title ?? null,
    review_count: payload.summary?.review_count ?? null,
  };
}
async function listLoad() {
  const sample = await requestMeasurement(
    () =>
      page.goto("/workspace/content/question", {
        waitUntil: "domcontentloaded",
      }),
    "/api/content",
    { kind: "question", page: 1, q: "" },
    (payload) => waitContent(payload),
  );
  assert.equal(sample.response_total, config.questions);
  assert.equal(sample.response_items, 30);
  return sample;
}
async function pageChange() {
  await listLoad(); // Untimed preparation; full navigation clears query cache.
  const oldTitle = await page.locator(".question-title").first().textContent();
  const sample = await requestMeasurement(
    () => page.getByRole("button", { name: "下一页", exact: true }).click(),
    "/api/content",
    { kind: "question", page: 2, q: "" },
    (payload) => waitContent(payload, 2),
  );
  assert.notEqual(sample.first_title, oldTitle);
  assert.equal(sample.response_total, config.questions);
  assert.equal(sample.response_items, 30);
  return sample;
}
async function search(query) {
  await listLoad(); // Neither previous results nor query cache satisfy readiness.
  const sample = await requestMeasurement(
    () =>
      page.getByRole("textbox", { name: "搜索内容", exact: true }).fill(query),
    "/api/content",
    { kind: "question", page: 1, q: query },
    (payload) => waitContent(payload),
  );
  assert(sample.response_total > 0 && sample.response_total < config.questions);
  sample.query = query;
  sample.visible_total_text = await page.locator(".filter-total").innerText();
  return sample;
}
async function analytics() {
  return requestMeasurement(
    () => page.goto("/workspace/analytics", { waitUntil: "domcontentloaded" }),
    "/api/analytics",
    { days: 30 },
    async (payload) => {
      assert.equal(payload.summary.review_count, 120);
      await page.waitForFunction(
        (reviews) => {
          const stat = [...document.querySelectorAll(".stat-card")].find(
            (element) =>
              element.querySelector(".stat-label")?.textContent === "累计复习",
          );
          if (
            stat
              ?.querySelector(".stat-number")
              ?.textContent?.replace(/\s/g, "") !== `${reviews}次`
          )
            return false;
          if (
            !document.querySelector(
              ".heatmap-grid .heat-cell:not(.heat-future)",
            )
          )
            return false;
          const charts = [
            ...document.querySelectorAll(".analytics-charts [role='img']"),
          ];
          return (
            charts.length === 4 &&
            charts.every((chart) => {
              const canvas = chart.querySelector("canvas");
              if (!canvas || canvas.width === 0 || canvas.height === 0)
                return false;
              const drawing = canvas.getContext("2d");
              if (!drawing) return false;
              const pixels = drawing.getImageData(
                0,
                0,
                canvas.width,
                canvas.height,
              ).data;
              for (let i = 3; i < pixels.length; i += 16) {
                if (pixels[i] !== 0) return true;
              }
              return false;
            })
          );
        },
        payload.summary.review_count,
        { polling: "raf" },
      );
      await frames();
    },
  );
}

try {
  await page.goto("/login");
  await page
    .getByLabel("用户名", { exact: true })
    .fill(config.credentials.username);
  await page
    .getByLabel("密码", { exact: true })
    .fill(config.credentials.password);
  const loginStart = performance.now();
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/\/workspace/);
  const loginMs = performance.now() - loginStart;
  const definitions = [
    ["questions_load", "题库完整导航", listLoad, "browser-question-list.png"],
    ["questions_page_change", "题库第一页→第二页", pageChange, null],
    [
      "search_cpp",
      "C++ 防抖搜索",
      () => search("C++"),
      "browser-search-cpp.png",
    ],
    [
      "search_chinese",
      "中文「内存」防抖搜索",
      () => search("内存"),
      "browser-search-chinese.png",
    ],
    [
      "analytics_render",
      "统计数据与图形首次就绪",
      analytics,
      "browser-analytics.png",
    ],
  ];
  const results = [];
  let countText;
  for (const [name, label, run, screenshot] of definitions) {
    const warmupSamples = [];
    const samples = [];
    for (let n = 0; n < config.warmups; n++) warmupSamples.push(await run());
    for (let n = 0; n < config.samples; n++) samples.push(await run());
    if (name === "questions_load")
      countText = await page.locator(".filter-total").innerText();
    if (screenshot)
      await page.screenshot({
        path: path.join(config.screenshots, screenshot),
        fullPage: false,
      });
    results.push({ name, label, warmup_samples: warmupSamples, samples });
    console.log(
      `${name}: ${samples.map((sample) => sample.duration_ms.toFixed(1)).join(", ")} ms`,
    );
  }
  assert.equal(countText.trim(), `${config.questions} 条`);
  assert.deepEqual(pageErrors, [], "No browser page errors are permitted");
  fs.writeFileSync(
    config.output,
    JSON.stringify(
      {
        version: browser.version(),
        playwright_version: playwrightVersion,
        viewport: { width: 1440, height: 900 },
        headless: true,
        theme: "light",
        reduced_motion: false,
        visible_question_count: countText.trim(),
        rows_per_page: 30,
        login_ms: round(loginMs),
        page_errors: pageErrors,
        results,
      },
      null,
      2,
    ),
  );
} finally {
  await context.close();
  await browser.close();
}
