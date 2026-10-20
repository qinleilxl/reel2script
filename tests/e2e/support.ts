import {
  expect,
  type Page,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs";
import path from "node:path";
export const root = path.resolve(import.meta.dirname, "../..");
export const accountPath = process.env.R2S_ACCOUNT_FILE ?? path.join(root, "var/local-account.json");
export async function login(page: Page) {
  const account = JSON.parse(fs.readFileSync(accountPath, "utf8"));
  await page.goto("/");
  await page.getByLabel("邮箱", { exact: true }).fill(account.email);
  await page.getByLabel("密码", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "登录工作室", exact: true }).click();
  await page.getByRole("banner").waitFor();
  const me = await (await page.request.get("/api/v1/auth/me")).json();
  return () => ({
    Origin: process.env.R2S_BASE_URL ?? "http://localhost:5173",
    "X-CSRF-Token": me.csrf_token,
    "Idempotency-Key": crypto.randomUUID(),
  });
}
export async function createProject(page: Page, name: string) {
  const headers = await login(page);
  const response = await page.request.post("/api/v1/projects", {
    headers: headers(),
    data: { name },
  });
  expect(response.ok(), await response.text()).toBe(true);
  return { project: (await response.json()).id as string, headers };
}
export async function removeProject(
  page: Page,
  project: string,
  headers: () => Record<string, string>,
) {
  const response = await page.request.delete(`/api/v1/projects/${project}`, {
    headers: headers(),
  });
  expect(response.ok(), await response.text()).toBe(true);
}
export async function expectNoOverflow(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
}
