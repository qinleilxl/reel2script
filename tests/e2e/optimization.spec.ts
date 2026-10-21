// Explicit real local metadata/UI regression; no media upload or model request.
import { test, expect } from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs";
import { accountPath, createProject, removeProject, expectNoOverflow } from "./support";

test.skip(!fs.existsSync(accountPath), "Needs an explicitly supplied local account");
test("split product routes and owner operations panel load without page errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const { project, headers } = await createProject(page, "工程优化路由回归");
  try {
    for (const [route, heading] of [
      ["characters", "项目角色库"],
      ["export", "导出中心"],
      ["activity", "项目任务与最近修改"],
      ["settings", "基本信息"],
    ]) {
      await page.goto(`/projects/${project}/${route}`);
      await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
      await expect(page.getByText("页面暂时无法打开", { exact: true })).toHaveCount(0);
      await expectNoOverflow(page);
    }
    await page.goto(`/projects/${project}/activity`);
    await expect(page.getByRole("region", { name: "账户运行状况" })).toContainText("当前账户");
    await page.setViewportSize({ width: 320, height: 900 });
    await expectNoOverflow(page);
    expect(errors).toEqual([]);
  } finally {
    await removeProject(page, project, headers);
  }
});
