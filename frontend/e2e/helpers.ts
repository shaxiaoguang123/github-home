import { expect, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
const directory = path.resolve("../data/e2e");
fs.mkdirSync(directory, { recursive: true });
const file = path.join(directory, "credentials.json");
const credentials = process.env.E2E_PASSWORD
  ? {
      username: process.env.E2E_USERNAME || "verification-admin",
      password: process.env.E2E_PASSWORD,
    }
  : fs.existsSync(file)
    ? JSON.parse(fs.readFileSync(file, "utf8"))
    : {
        username: "verification-admin",
        password: randomBytes(24).toString("base64url") + "aA9!",
      };
if (!fs.existsSync(file) && !process.env.E2E_PASSWORD)
  fs.writeFileSync(file, JSON.stringify(credentials), { mode: 0o600 });
export const unique = (label: string) =>
  `原创验收 · ${label} · ${randomBytes(12).toString("hex")}`;
export async function login(page: Page) {
  await page.goto("/login");
  await submitLogin(page);
}
export async function submitLogin(page: Page) {
  await page.getByLabel("用户名", { exact: true }).fill(credentials.username);
  await page.getByLabel("密码", { exact: true }).fill(credentials.password);
  const submit = page.getByRole("button", { name: /^(创建我的空间|登录)$/ });
  await expect(submit).toBeEnabled();
  await submit.click();
  await expect(page).toHaveURL(/\/workspace/);
}
export async function csrf(page: Page) {
  const response = await page.request.get("/api/auth/me");
  expect(response.ok()).toBeTruthy();
  return (await response.json()).csrf_token as string;
}
export async function mutate(
  page: Page,
  url: string,
  method: string,
  data?: unknown,
) {
  const response = await page.request.fetch("/api" + url, {
    method,
    data,
    headers: { "X-CSRF-Token": await csrf(page) },
  });
  expect(
    response.ok(),
    `${method} ${url}: ${await response.text()}`,
  ).toBeTruthy();
  return response;
}
export async function create(
  page: Page,
  kind: string,
  fields: Record<string, unknown> = {},
) {
  return (
    await mutate(page, "/content", "POST", {
      kind,
      title: unique(kind),
      body: "原创验收内容",
      ...fields,
    })
  ).json();
}
export async function fillEditor(page: Page, value: string, index = 0) {
  const editor = page.locator(".cm-content").nth(index);
  await editor.click();
  await editor.fill(value);
}

export async function showImportExecution(page: Page) {
  const section = page.locator("details.import-execution");
  await expect(section).toBeAttached();
  if (!(await section.evaluate((node) => node.hasAttribute("open"))))
    await section.locator(":scope > summary").click();
}

/** Use the mobile source/text switch before exercising source geometry. */
export async function showImportSource(page: Page) {
  const source = page.getByRole("button", { name: "对照原文", exact: true });
  if (await source.isVisible()) await source.click();
}
