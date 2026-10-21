// Real local API and metadata only. No video or model transmission.
import {
  test,
  expect,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs";
import { accountPath, login, removeProject, expectNoOverflow } from "./support";
test.skip(!fs.existsSync(accountPath), "Needs the local account");
test("name-only project creation and real project metadata", async ({
  page,
}) => {
  const headers = await login(page);
  let project;
  try {
    await page.goto("/projects/new");
    await expect(page.getByLabel("素材授权范围", { exact: true })).toHaveCount(
      0,
    );
    const name = "产品页面回归 " + crypto.randomUUID().slice(0, 8);
    await page.getByLabel("项目名称", { exact: true }).fill(name);
    await page.getByRole("button", { name: "仅创建项目", exact: true }).click();
    await page.waitForURL((url) => /^\/projects\/[0-9a-f-]{36}$/.test(url.pathname));
    project = new URL(page.url()).pathname.split("/")[2];
    await expect(
      page.getByRole("heading", { name, exact: true }).first(),
    ).toBeVisible();
    await expect(
      page.getByRole("navigation", { name: "项目导航" }).getByRole("link"),
    ).toHaveCount(5);
    await page.getByRole("link", { name: "项目设置", exact: true }).click();
    await page.getByLabel("项目简介", { exact: true }).fill("真实资料回归");
    await page
      .getByRole("combobox", { name: /默认生成方式/ })
      .selectOption("fast");
    await page
      .getByRole("button", { name: "保存项目信息", exact: true })
      .click();
    await expect(page.getByText("真实资料回归", { exact: true })).toBeVisible();
    const row = await (
      await page.request.get("/api/v1/projects/" + project)
    ).json();
    expect(row.description).toBe("真实资料回归");
    expect(row.default_quality).toBe("fast");
    expect(row).not.toHaveProperty("authorized_use_scope");
    await page.getByRole("link", { name: "添加剧集", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "选择多个视频", exact: true }),
    ).toBeEnabled();
    await expect(page.getByRole("checkbox")).toHaveCount(0);
    await page.getByRole("button", { name: "从链接导入", exact: true }).click();
    await expect(page.getByLabel("视频链接")).toBeVisible();
  } finally {
    if (project) await removeProject(page, project, headers);
  }
});
test("mobile navigation and name-only form fit small screens", async ({
  page,
}) => {
  await login(page);
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    const toggle = page.getByRole("button", { name: "打开导航", exact: true });
    await toggle.click();
    await expect(
      page.getByRole("button", { name: "收起导航", exact: true }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(toggle).toBeFocused();
    await page.goto("/projects/new");
    await expect(page.getByLabel("项目名称", { exact: true })).toBeVisible();
    await expectNoOverflow(page);
    await page.goto("/projects");
  }
});
