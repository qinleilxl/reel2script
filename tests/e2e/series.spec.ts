// Current book loads only expanded episodes. No provider calls or ordering changes.
import {
  test,
  expect,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs";
import path from "node:path";
import {
  root,
  login,
  expectNoOverflow,
  createProject,
  removeProject,
} from "./support";
const reportPath = path.join(root, "var/series-generation/report.json");
test("real book is collapsed and loads one screenplay on demand", async ({
  page,
}) => {
  test.skip(
    !fs.existsSync(reportPath),
    "Needs the previously recorded real series",
  );
  const report = JSON.parse(fs.readFileSync(reportPath, "utf8"));
  await login(page);
  const scripts: string[] = [],
    models: string[] = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/screenplay")) scripts.push(r.url());
    if (r.method() === "POST" && /generation-batches|\/analyze$/.test(r.url()))
      models.push(r.url());
  });
  await page.goto("/projects/" + report.projectId + "/scripts");
  const rows = page.locator(".series-episode-heading > button");
  await rows.first().waitFor();
  expect(scripts).toEqual([]);
  await expect(page.locator(".series-expanded-body")).toHaveCount(0);
  await rows.first().click();
  await expect(
    page.locator(".series-expanded-body .preview-prose"),
  ).not.toBeEmpty();
  expect(scripts).toHaveLength(1);
  for (const width of [1920, 1440, 1366, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await expectNoOverflow(page);
  }
  expect(models).toEqual([]);
});
test("empty project generation requires an explicit confirmation", async ({
  page,
}) => {
  const { project, headers } = await createProject(page, "生成确认入口回归");
  try {
    await page.request.post("/api/v1/projects/" + project + "/episodes", {
      headers: headers(),
      data: { episode_no: 1 },
    });
    await page.goto("/projects/" + project + "/scripts");
    await page
      .getByRole("button", { name: "生成缺失剧本", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: "取消", exact: true }).click();
    expect(
      await (
        await page.request.get(
          "/api/v1/projects/" + project + "/generation-batches",
        )
      ).json(),
    ).toEqual([]);
  } finally {
    await removeProject(page, project, headers);
  }
});
