// Read the existing completed stream record. Never request another generation.
import {
  test,
  expect,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs";
import path from "node:path";
import { root, login, expectNoOverflow } from "./support";
const reportFile = path.join(root, "var/stream-generation/report.json");
test.skip(!fs.existsSync(reportFile), "Needs the recorded real stream");
test("completed stream reopens as read-only evidence and returns to the current draft", async ({
  page,
}) => {
  const report = JSON.parse(fs.readFileSync(reportFile, "utf8"));
  await login(page);
  const job = await (
    await page.request.get("/api/v1/jobs/" + report.runId)
  ).json();
  const current = await (
    await page.request.get(
      "/api/v1/episodes/" + job.episode_id + "/current-script",
    )
  ).json();
  const posts: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST" && /analyze|reanalyze|retry/.test(r.url()))
      posts.push(r.url());
  });
  await page.goto(
    "/projects/" +
      job.project_id +
      "/episodes/" +
      job.episode_id +
      "/editor?job=" +
      report.runId,
  );
  await expect(
    page.getByRole("region", { name: "剧本生成预览" }),
  ).toBeVisible();
  await expect(page.getByRole("list", { name: "剧本条目" })).toHaveCount(0);
  await page.getByRole("button", { name: "返回当前稿", exact: true }).click();
  await expect(page.getByRole("list", { name: "剧本条目" })).toBeVisible();
  await page.getByRole("button", { name: "查看生成记录", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "剧本生成预览" }),
  ).toBeVisible();
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await expectNoOverflow(page);
  }
  const after = await (
    await page.request.get(
      "/api/v1/episodes/" + job.episode_id + "/current-script",
    )
  ).json();
  expect(after).toEqual(current);
  expect(posts).toEqual([]);
});
