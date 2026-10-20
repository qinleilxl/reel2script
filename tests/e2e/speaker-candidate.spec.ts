// Historical candidate is raw generation evidence only after the current-draft cutover.
import {
  test,
  expect,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs";
import path from "node:path";
import { root, login } from "./support";
const reportFile = path.join(
  root,
  "var/speaker-optimization/candidate-report.json",
);
test.skip(!fs.existsSync(reportFile), "Needs the historical real observation");
test("old generation evidence has no candidate adoption or version protection controls", async ({
  page,
}) => {
  const report = JSON.parse(fs.readFileSync(reportFile, "utf8"));
  await login(page);
  const job = await (
    await page.request.get("/api/v1/jobs/" + report.job_id)
  ).json();
  const current = await (
    await page.request.get(
      "/api/v1/episodes/" + report.episode_id + "/current-script",
    )
  ).json();
  await page.goto(
    "/projects/" +
      job.project_id +
      "/episodes/" +
      report.episode_id +
      "/editor?job=" +
      report.job_id,
  );
  await expect(
    page.getByRole("region", { name: "剧本生成预览" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: /采用候选|保护合并|锁定版本/ }),
  ).toHaveCount(0);
  const preview = await (
    await page.request.get("/api/v1/jobs/" + report.job_id + "/preview")
  ).json();
  expect(preview).not.toHaveProperty("candidate_only");
  expect(preview).not.toHaveProperty("result_version_id");
  expect(
    await (
      await page.request.get(
        "/api/v1/episodes/" + report.episode_id + "/current-script",
      )
    ).json(),
  ).toEqual(current);
});
