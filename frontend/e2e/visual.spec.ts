import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const evidence = path.resolve("../docs/testing/screenshots");
const credentialsFile = path.resolve("../data/e2e/credentials.json");
fs.mkdirSync(path.dirname(credentialsFile), { recursive: true });
const credentials = process.env.E2E_PASSWORD
  ? {
      username: process.env.E2E_USERNAME || "verification-admin",
      password: process.env.E2E_PASSWORD,
    }
  : fs.existsSync(credentialsFile)
    ? JSON.parse(fs.readFileSync(credentialsFile, "utf8"))
    : {
        username: "verification-admin",
        password: randomBytes(24).toString("base64url") + "aA9!",
      };
if (!fs.existsSync(credentialsFile) && !process.env.E2E_PASSWORD)
  fs.writeFileSync(credentialsFile, JSON.stringify(credentials), {
    mode: 0o600,
  });
const sizes = [
  { width: 1920, height: 1080 },
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
];
const themes = ["light", "dark"] as const;
async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("用户名", { exact: true }).fill(credentials.username);
  await page.getByLabel("密码", { exact: true }).fill(credentials.password);
  await expect(
    page.getByRole("button", { name: /^(创建我的空间|登录)$/ }),
  ).toBeEnabled();
  await page.getByRole("button", { name: /^(创建我的空间|登录)$/ }).click();
  await expect(page).toHaveURL(/\/workspace/);
}
async function write(page: Page, url: string, data: unknown, method = "POST") {
  const me = await (await page.request.get("/api/auth/me")).json();
  const result = await page.request.fetch("/api" + url, {
    method,
    data,
    headers: { "X-CSRF-Token": me.csrf_token },
  });
  expect(result.ok(), `${url}: ${await result.text()}`).toBeTruthy();
  return result.json();
}
async function settle(page: Page) {
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready);
  await expect(
    page.getByText("页面遇到了一点问题", { exact: true }),
  ).toHaveCount(0);
  await page.waitForTimeout(650); // Capture the settled state after the documented 200–600ms transitions.
}

for (const size of sizes) {
  for (const theme of themes) {
    test(`visual matrix · ${size.width}×${size.height} · ${theme}`, async ({
      page,
    }, testInfo) => {
      test.setTimeout(240000);
      fs.mkdirSync(evidence, { recursive: true });
      await page.setViewportSize(size);
      await page.emulateMedia({ colorScheme: theme });
      await page.addInitScript(
        (t) => localStorage.setItem("margin-theme", t),
        theme,
      );
      const errors: string[] = [];
      page.on("pageerror", (e) => errors.push(e.message));
      await login(page);
      await write(page, "/admin/seed-demo", {});
      const settings = await (await page.request.get("/api/settings")).json();
      await write(
        page,
        "/settings",
        {
          modules: {
            ...settings.modules,
            projects: true,
            articles: true,
            notes: true,
            questions: true,
            algorithms: true,
            interviews: true,
            plans: true,
          },
        },
        "PATCH",
      );
      const list = await (
        await page.request.get("/api/content?page_size=200")
      ).json();
      const project = list.items.find(
        (x: { kind: string }) => x.kind === "project",
      );
      const article = list.items.find(
        (x: { kind: string }) => x.kind === "article",
      );
      const note = list.items.find((x: { kind: string }) => x.kind === "note");
      const question = list.items.find(
        (x: { kind: string }) => x.kind === "question",
      );
      const practice = await write(page, "/practice", {
        mode: "recall",
        question_ids: [question.id],
        limit: 1,
      });
      const me = await (await page.request.get("/api/auth/me")).json();
      const uploaded = await page.request.post("/api/import", {
        headers: { "X-CSRF-Token": me.csrf_token },
        multipart: {
          file: {
            name: `visual-${size.width}-${theme}.md`,
            mimeType: "text/markdown",
            buffer: Buffer.from(
              `# 原创视觉验收 ${size.width} ${theme}\n\n1. 什么是 RAII？\n答：让资源的生命周期跟随对象。\n\n2. TCP 为什么需要确认？\n答：确认接收进度，支持可靠传输。`,
            ),
          },
        },
      });
      expect(uploaded.ok()).toBeTruthy();
      const job = await uploaded.json();
      await expect
        .poll(
          async () =>
            (await (await page.request.get(`/api/import/${job.id}`)).json())
              .status,
          { timeout: 60000 },
        )
        .toBe("ready");
      await write(page, `/import/${job.id}/split`, { mode: "numbered" });
      const routes: {
        key: string;
        url: string;
        action?: (p: Page) => Promise<unknown>;
      }[] = [
        { key: "home", url: "/" },
        { key: "projects", url: "/projects" },
        { key: "project-detail", url: `/projects/${project.id}` },
        { key: "blog", url: "/blog" },
        { key: "article-detail", url: `/blog/${article.id}` },
        { key: "markdown-editor", url: `/workspace/editor/${note.id}` },
        { key: "dashboard", url: "/workspace" },
        { key: "knowledge", url: "/workspace/content/question" },
        {
          key: "active-recall",
          url: `/workspace/practice?session=${practice.id}`,
        },
        {
          key: "answer-revealed",
          url: `/workspace/practice?session=${practice.id}`,
          action: (p) =>
            p.getByRole("button", { name: "显示答案", exact: true }).click(),
        },
        { key: "reviews", url: "/workspace/reviews" },
        { key: "ocr-upload", url: "/workspace/import" },
        { key: "ocr-correction", url: `/workspace/import/${job.id}` },
        {
          key: "import-preview",
          url: `/workspace/import/${job.id}`,
          action: (p) => p.getByRole("button", { name: /导入预览/ }).click(),
        },
        { key: "algorithms", url: "/workspace/content/algorithm" },
        { key: "interviews", url: "/workspace/content/interview" },
        { key: "long-plans", url: "/workspace/plans" },
        {
          key: "short-plans",
          url: "/workspace/plans",
          action: (p) => p.getByRole("tab", { name: /短期计划/ }).click(),
        },
        { key: "tasks", url: "/workspace/tasks" },
        { key: "calendar", url: "/workspace/calendar" },
        { key: "analytics", url: "/workspace/analytics" },
        { key: "admin", url: "/workspace/settings" },
        {
          key: "privacy",
          url: "/workspace/settings",
          action: (p) => p.getByRole("tab", { name: "公开权限" }).click(),
        },
        { key: "files", url: "/workspace/files" },
        { key: "login", url: "/login" },
        {
          key: "command-search",
          url: "/workspace",
          action: (p) => p.keyboard.press("Control+k"),
        },
      ];
      const observations: {
        page: string;
        path: string;
        overflow: number;
        title: string;
      }[] = [];
      for (const route of routes) {
        await page.goto(route.url);
        await settle(page);
        if (route.action) {
          await route.action(page);
          await settle(page);
        }
        const metrics = await page.evaluate(() => ({
          overflow: Math.max(
            0,
            document.documentElement.scrollWidth - window.innerWidth,
          ),
          title: document.title,
        }));
        const filename = `${route.key}-${size.width}x${size.height}-${theme}.png`;
        await page.screenshot({
          path: path.join(evidence, filename),
          fullPage: false,
          animations: "allow",
        });
        observations.push({ page: route.key, path: filename, ...metrics });
        expect
          .soft(
            metrics.overflow,
            `${route.key}: unintended document horizontal overflow`,
          )
          .toBeLessThanOrEqual(2);
      }
      fs.writeFileSync(
        path.join(evidence, `matrix-${size.width}-${theme}.json`),
        JSON.stringify(
          { viewport: size, theme, observations, pageErrors: errors },
          null,
          2,
        ),
      );
      await testInfo.attach("visual-observations", {
        body: JSON.stringify(observations, null, 2),
        contentType: "application/json",
      });
      expect(errors).toEqual([]);
    });
  }
}

test("interaction · rapid menus, dialogs, keyboard tabs and reduced motion", async ({
  page,
}) => {
  await login(page);
  await page.goto("/");
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const explore = page.getByRole("button", { name: "探索" });
  for (let i = 0; i < 6; i++) {
    await explore.click();
  }
  await expect(explore).toHaveAttribute("aria-expanded", "false");
  await explore.click();
  await expect(page.locator("#explore-menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("#explore-menu")).toHaveCount(0);
  for (let i = 0; i < 4; i++) {
    await page.keyboard.press("Control+k");
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
  }
  await page.goto("/workspace/settings");
  const tab = page.getByRole("tab", { name: "网站信息" });
  await tab.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "公开权限" })).toBeFocused();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await settle(page);
  expect(
    await page.evaluate(
      () => matchMedia("(prefers-reduced-motion: reduce)").matches,
    ),
  ).toBe(true);
  await page.screenshot({
    path: path.join(evidence, "home-reduced-motion.png"),
  });
  expect(errors).toEqual([]);
});

test("accessibility · core pages automated critical/serious checks", async ({
  page,
}, testInfo) => {
  test.setTimeout(180000);
  await login(page);
  const findings = [];
  for (const url of [
    "/",
    "/login",
    "/workspace",
    "/workspace/content/question",
    "/workspace/settings",
    "/workspace/import",
  ]) {
    await page.goto(url);
    await settle(page);
    const result = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    const violations = result.violations.filter((x) =>
      ["critical", "serious"].includes(x.impact || ""),
    );
    findings.push({ url, violations });
    expect
      .soft(
        violations.map((v) => ({
          id: v.id,
          impact: v.impact,
          nodes: v.nodes.map((n) => n.target),
        })),
        url,
      )
      .toEqual([]);
  }
  fs.writeFileSync(
    path.resolve("../docs/testing/accessibility-results.json"),
    JSON.stringify(findings, null, 2),
  );
  await testInfo.attach("axe-results", {
    body: JSON.stringify(findings, null, 2),
    contentType: "application/json",
  });
});
