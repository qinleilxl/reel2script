// Read-only current-draft regression. No regeneration or synthetic provider results.
import {
  test,
  expect,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs";
import path from "node:path";
import {
  root,
  login,
  createProject,
  removeProject,
  expectNoOverflow,
} from "./support";
const reportPath = process.env.R2S_LIVE_REPORT_FILE ?? path.join(root, "var/live-smoke.json");
test("real current draft seeks video and opens the same screenplay projection", async ({
  page,
}) => {
  test.skip(
    !fs.existsSync(reportPath),
    "Needs the previously recorded real episode",
  );
  const report = JSON.parse(fs.readFileSync(reportPath, "utf8"));
  await login(page);
  await page.goto("/studio/" + report.projectId + "/" + report.episodeId);
  await expect(page).toHaveURL(
    "/projects/" +
      report.projectId +
      "/episodes/" +
      report.episodeId +
      "/editor",
  );
  const rows = page.getByRole("list", { name: "剧本条目" }).getByRole("button");
  await rows.first().waitFor();
  const current = await (
    await page.request.get(
      "/api/v1/episodes/" + report.episodeId + "/current-script",
    )
  ).json();
  expect(current).not.toHaveProperty("version_id");
  expect(current.segments.every((s) => !("human_locked" in s))).toBe(true);
  await expect
    .poll(() =>
      page.locator("video").evaluate((v: HTMLVideoElement) => v.readyState),
    )
    .toBeGreaterThan(0);
  await rows.nth(1).click();
  const start = Number(
    await page.getByLabel("开始（毫秒）", { exact: true }).inputValue(),
  );
  await expect
    .poll(() =>
      page
        .locator("video")
        .evaluate((v: HTMLVideoElement) => Math.round(v.currentTime * 1000)),
    )
    .toBeCloseTo(start, -1);
  await page.getByRole("button", { name: "剧本阅读", exact: true }).click();
  const screenplay = await (
    await page.request.get(
      "/api/v1/episodes/" + report.episodeId + "/screenplay",
    )
  ).json();
  await expect(page.locator(".preview-prose")).toHaveText(screenplay.text);
});
test("mobile editor closes visibly and returns focus to its row", async ({
  page,
}) => {
  test.skip(
    !fs.existsSync(reportPath),
    "Needs the previously recorded real episode",
  );
  const report = JSON.parse(fs.readFileSync(reportPath, "utf8"));
  await login(page);
  await page.goto(
    "/projects/" +
      report.projectId +
      "/episodes/" +
      report.episodeId +
      "/editor",
  );
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    const row = page
      .getByRole("list", { name: "剧本条目" })
      .getByRole("button")
      .first();
    await row.click();
    const dialog = page.getByRole("dialog", {
      name: "当前条目详情",
      exact: true,
    });
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "关闭弹窗", exact: true }).click();
    await expect(row).toBeFocused();
    await expectNoOverflow(page);
    await page.getByRole("button", { name: "视频预览", exact: true }).click();
    await expect(page.locator("video")).toBeVisible();
    await page.getByRole("button", { name: "剧本校对", exact: true }).click();
  }
});
test("empty episode does not request a nonexistent current draft", async ({
  page,
}) => {
  const { project, headers } = await createProject(page, "空集请求回归");
  try {
    const response = await page.request.post(
      "/api/v1/projects/" + project + "/episodes",
      { headers: headers(), data: { episode_no: 1 } },
    );
    const episode = await response.json();
    expect(episode.current_script_id).toBe(null);
    const requests: string[] = [];
    page.on("request", (r) => {
      if (r.url().endsWith("/episodes/" + episode.id + "/current-script"))
        requests.push(r.url());
    });
    await page.goto(
      "/projects/" + project + "/episodes/" + episode.id + "/editor",
    );
    await expect(
      page.getByRole("heading", { name: "尚无当前剧本", exact: true }),
    ).toBeVisible();
    expect(requests).toEqual([]);
  } finally {
    await removeProject(page, project, headers);
  }
});
