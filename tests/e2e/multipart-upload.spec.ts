// Real multipart transport of an explicitly labelled authorized looped clip. AI stays disabled.
import {
  test,
  expect,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs/promises";
import { existsSync } from "node:fs";
import path from "node:path";
const root = path.resolve(import.meta.dirname, "../..");
const source = process.env.R2S_MULTIPART_VIDEO ?? "";
test.skip(
  process.env.R2S_RUN_UPLOAD_TESTS !== "1" || !source || !existsSync(source),
  "Requires R2S_RUN_UPLOAD_TESTS=1 and R2S_MULTIPART_VIDEO (three-part video)",
);
test("real private R2 multipart uses three overlapping PUTs and finalizes a playable video without AI", async ({
  page,
}) => {
  test.setTimeout(180000);
  const account = JSON.parse(
    await fs.readFile(process.env.R2S_ACCOUNT_FILE ?? path.join(root, "var/local-account.json"), "utf8"),
  );
  const errors: string[] = [],
    ai: string[] = [];
  const puts = new Map<string, { part: number; start: number; end?: number }>();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (r.method() === "PUT") {
      const part = Number(new URL(r.url()).searchParams.get("partNumber"));
      if (part) puts.set(r.url(), { part, start: Date.now() });
    }
    if (r.method() === "POST" && /generation-batches|\/analyze$/.test(r.url()))
      ai.push(r.url());
  });
  page.on("requestfinished", (r) => {
    const part = puts.get(r.url());
    if (part) part.end = Date.now();
  });
  await page.goto("/");
  await page.getByLabel("邮箱", { exact: true }).fill(account.email);
  await page.getByLabel("密码", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "登录工作室", exact: true }).click();
  await page.getByRole("banner").waitFor();
  const me = await (await page.request.get("/api/v1/auth/me")).json();
  const headers = () => ({
    Origin: process.env.R2S_BASE_URL ?? "http://localhost:5173",
    "X-CSRF-Token": me.csrf_token,
    "Idempotency-Key": crypto.randomUUID(),
  });
  const created = await page.request.post("/api/v1/projects", {
    headers: headers(),
    data: { name: "真实分片传输测试 " + Date.now() },
  });
  expect(created.ok()).toBe(true);
  const project = (await created.json()).id;
  try {
    await page.goto(`/projects/${project}/import`);
    await expect(
      page.getByRole("button", { name: "选择多个视频", exact: true }),
    ).toBeEnabled();
    await page.getByLabel("选择多个视频文件").setInputFiles(source);
    const initiated = page.waitForResponse(
      (r) =>
        r.request().method() === "POST" &&
        r.url().endsWith("/uploads/initiate"),
    );
    const started = Date.now();
    await page.getByRole("button", { name: "上传 1 个视频" }).click();
    const response = await initiated;
    expect(response.ok()).toBe(true);
    const plan = await response.json();
    expect(plan.strategy).toBe("multipart");
    expect(plan.parts).toHaveLength(3);
    await expect.poll(() => puts.size).toBe(3);
    await page.screenshot({
      path: path.join(root, "var/series-generation/09-real-multipart.png"),
    });
    await expect(page.locator(".batch-row.state-uploaded")).toHaveCount(1, {
      timeout: 120000,
    });
    const uploaded = Date.now();
    await expect(
      page.locator(".batch-row-status > span").filter({ hasText: "可生成" }),
    ).toHaveCount(1, { timeout: 120000 });
    const episodes = await (
      await page.request.get(`/api/v1/projects/${project}/episodes`)
    ).json();
    expect(episodes[0].duration_ms).toBeGreaterThan(440000);
    const events = [...puts.values()];
    const overlap =
      Math.max(...events.map((p) => p.start)) <
      Math.min(...events.map((p) => p.end ?? Infinity));
    expect(overlap).toBe(true);
    expect(errors).toEqual([]);
    expect(ai).toEqual([]);
    const report = {
      real: true,
      fileBytes: (await fs.stat(source)).size,
      explicitLoopedCopy: true,
      projectId: project,
      episodeId: episodes[0].id,
      partCount: 3,
      threeWayOverlap: overlap,
      uploadElapsedMs: uploaded - started,
      totalPreparationMs: Date.now() - started,
      puts: events,
      aiRequests: ai,
      browserErrors: errors,
      cleanupRequested: true,
    };
    await fs.writeFile(
      path.join(root, "var/series-generation/multipart-report.json"),
      JSON.stringify(report, null, 2),
    );
  } finally {
    const deleted = await page.request.delete(`/api/v1/projects/${project}`, {
      headers: headers(),
    });
    expect(deleted.ok()).toBe(true);
  }
});
