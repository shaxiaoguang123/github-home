import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { randomBytes, randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { evidencePath } from "./evidence";

const evidence = evidencePath("screenshots");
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
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1366, height: 768 },
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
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
            analytics: true, about: true, pages: true,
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
      const study = await write(page, "/research", {
        request_key: randomUUID(), question: "原创演示 · 如何验证笔记中的结论？", plan: ["查找可验证的原始记录"],
      });
      await write(page, `/research/${study.id}/sources/excerpt`, {title: "原创演示 · 样本记录", body: "先记录测试条件，保存原始观测，再用相同条件重复测量。"});
      const assessment = await write(page, "/practice", {mode: "selftest", question_ids: [question.id]});
      const me = await (await page.request.get("/api/auth/me")).json();
      const uploaded = await page.request.post("/api/import", {
        headers: { "X-CSRF-Token": me.csrf_token },
        multipart: {
          file: {
            name: "mixed-questions.png",
            mimeType: "image/png",
            buffer: fs.readFileSync(
              path.resolve("../tests/fixtures/generated/mixed-questions.png"),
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
        ...[
          ["about", "/about"], ["public-plans", "/plans"], ["public-analytics", "/analytics"],
          ...["notes", "knowledge", "algorithms", "interviews", "pages"].map(k => ["public-" + k, "/" + k]),
          ...["favorites", "wrong", "study", "categories", "research"].map(k => [k, "/workspace/" + k]),
          ...["note", "article", "project", "page"].map(k => ["collection-" + k, "/workspace/content/" + k]),
          ["new-question", "/workspace/new/question"], ["new-note", "/workspace/new/note"],
          ["ai-settings", "/workspace/settings?tab=ai"], ["practice-setup", "/workspace/practice"],
          ["self-interview", "/workspace/practice?session=" + assessment.id],
          ["research-evidence", "/workspace/research?run=" + study.id],
          ["not-found", "/no-such-margin-page"],
        ].map(([key, url]) => ({ key, url })),
        { key: "review-studio", url: "/workspace/import/" + job.id, action: p => p.getByRole("button", {name: "智能拆题与复核", exact: true}).click() },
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
          action: (p) => p.getByRole("button", { name: /^显示答案/ }).click(),
        },
        { key: "reviews", url: "/workspace/reviews" },
        { key: "ocr-upload", url: "/workspace/import" },
        { key: "ocr-correction", url: `/workspace/import/${job.id}`, action: p => p.getByRole("button", { name: "文字校对", exact: true }).click() },
        {
          key: "import-preview",
          url: `/workspace/import/${job.id}`,
          action: (p) => p.getByRole("button", { name: /文字拆分预览/ }).click(),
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
        domContentLoadedMs: number;
        transferBytes: number;
      }[] = [];
      for (const route of routes) {
        await page.goto(route.url);
        await settle(page);
        if (route.action) {
          await route.action(page);
          await settle(page);
        }
        const metrics = await page.evaluate(() => {
          const navigation = performance.getEntriesByType(
            "navigation",
          )[0] as PerformanceNavigationTiming;
          const resources = performance.getEntriesByType(
            "resource",
          ) as PerformanceResourceTiming[];
          return {
            overflow: Math.max(
              0,
              document.documentElement.scrollWidth - window.innerWidth,
            ),
            title: document.title,
            domContentLoadedMs: Math.round(navigation.domContentLoadedEventEnd),
            transferBytes: resources.reduce(
              (total, resource) => total + resource.transferSize,
              0,
            ),
          };
        });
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
  await page.screenshot({ path: path.join(evidence, "motion-menu-open.png") });
  const menuLinks = page.locator(".mega-links a");
  for (let i = 0; i < Math.min(5, await menuLinks.count()); i++)
    await menuLinks.nth(i).hover();
  await expect(page.locator("#explore-menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("#explore-menu")).toHaveCount(0);
  const themeButton = page.getByRole("button", {
    name: "切换深浅主题",
    exact: true,
  });
  for (let i = 0; i < 4; i++) {
    const before = await page.locator("html").getAttribute("data-theme");
    await themeButton.click();
    await expect(page.locator("html")).toHaveAttribute(
      "data-theme",
      before === "dark" ? "light" : "dark",
    );
  }
  for (let i = 0; i < 4; i++) {
    await page.keyboard.press("Control+k");
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
  }
  await page.goto("/workspace/settings");
  for (let i = 0; i < 3; i++) {
    await page.getByRole("button", { name: "收起侧栏", exact: true }).click();
    await expect(page.locator(".workspace")).toHaveClass(/sidebar-collapsed/);
    await page.getByRole("button", { name: "展开侧栏", exact: true }).click();
    await expect(page.locator(".workspace")).not.toHaveClass(
      /sidebar-collapsed/,
    );
  }
  const tab = page.getByRole("tab", { name: "网站信息" });
  await tab.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "公开权限" })).toBeFocused();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(page.locator(".hero h1")).toBeVisible();
  // In reduced motion, characters are fully present on the first readable frame.
  const reducedCharacters = await page
    .locator(".hero .char-mask > span")
    .evaluateAll((nodes) =>
      nodes.map((node) => {
        const style = getComputedStyle(node);
        const transform =
          style.transform === "none"
            ? new DOMMatrix()
            : new DOMMatrix(style.transform);
        return { opacity: Number(style.opacity), offsetY: transform.m42 };
      }),
    );
  expect(reducedCharacters.length).toBeGreaterThan(0);
  expect(
    reducedCharacters.every(
      (character) =>
        character.opacity === 1 && Math.abs(character.offsetY) < 0.01,
    ),
  ).toBe(true);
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

test("interaction · task drag, keyboard alternative and reduced-motion continuity", async ({
  page,
}) => {
  await login(page);
  const title = `原创交互验收任务 ${Date.now()}`;
  const task = await write(page, "/tasks", { title, status: "todo" });
  await page.goto("/workspace/tasks");
  await page.getByRole("tab", { name: "全部任务", exact: true }).click();
  await page.getByRole("button", { name: "看板视图", exact: true }).click();
  const card = page
    .locator(".kanban-card")
    .filter({ has: page.getByRole("heading", { name: title, exact: true }) });
  const destination = page.locator(".kanban-column").filter({
    has: page.locator(".kanban-head strong").filter({ hasText: "已完成" }),
  });
  await card.dragTo(destination);
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/tasks/${task.id}`)).json()).status,
    )
    .toBe("done");
  await expect(
    destination.getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: path.join(evidence, "motion-task-completed.png"),
  });
  const statusControl = page.getByLabel(`移动任务 ${title}`, { exact: true });
  // macOS opens an OS-owned picker on arrows. Native select type-ahead works on all Chromium hosts.
  const input = await page.context().newCDPSession(page);
  const selectByFirstCharacter = async (key: string) => {
    await statusControl.focus();
    await input.send("Input.dispatchKeyEvent", {type: "keyDown", key, text: key});
    await input.send("Input.dispatchKeyEvent", {type: "keyUp", key});
  };
  await selectByFirstCharacter("进");
  await expect(statusControl).toHaveValue("doing");
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/tasks/${task.id}`)).json()).status,
    )
    .toBe("doing");
  const inProgress = page.locator(".kanban-column").filter({
    has: page.locator(".kanban-head strong").filter({ hasText: "进行中" }),
  });
  await expect(
    inProgress.getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload();
  await page.getByRole("tab", { name: "全部任务", exact: true }).click();
  await page.getByRole("button", { name: "看板视图", exact: true }).click();
  await selectByFirstCharacter("已");
  await expect(statusControl).toHaveValue("done");
  await expect
    .poll(
      async () =>
        (await (await page.request.get(`/api/tasks/${task.id}`)).json()).status,
    )
    .toBe("done");
  await expect(
    destination.getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: path.join(evidence, "motion-task-reduced.png"),
  });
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
    evidencePath("accessibility-results.json"),
    JSON.stringify(findings, null, 2),
  );
  await testInfo.attach("axe-results", {
    body: JSON.stringify(findings, null, 2),
    contentType: "application/json",
  });
});
