// Real API/private R2; upload is deliberately separate from generation. No AI requests.
import {
  test,
  expect,
} from "../../apps/web/node_modules/@playwright/test/index.mjs";
import fs from "node:fs/promises";
import path from "node:path";
const root = path.resolve(import.meta.dirname, "../..");
const source =
  process.env.R2S_TEST_VIDEO ?? "";
const out = path.join(root, "var/import-workspace");
test.skip(process.env.R2S_RUN_UPLOAD_TESTS !== "1" || !source, "Requires R2S_RUN_UPLOAD_TESTS=1 and R2S_TEST_VIDEO");
async function login(page) {
  const account = JSON.parse(
    await fs.readFile(process.env.R2S_ACCOUNT_FILE ?? path.join(root, "var/local-account.json"), "utf8"),
  );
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

test("uploads then continues in one real list, drag reorders, saves all numbers and retains titles on reload without starting AI", async ({
  page,
}) => {
  test.setTimeout(180000);
  await fs.mkdir(out, { recursive: true });
  const files = [path.join(out, "第1集.mp4"), path.join(out, "第2集.mp4")];
  for (const f of files) await fs.copyFile(source, f);
  const headers = await login(page);
  const errors: string[] = [],
    ai: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (
      r.method() === "POST" &&
      /generation-batches|import-confirmations|\/analyze$/.test(r.url())
    )
      ai.push(r.url());
  });
  const created = await page.request.post("/api/v1/projects", {
    headers: headers(),
    data: {
      name: "统一素材真实验收 " + Date.now(),
    },
  });
  expect(created.ok()).toBe(true);
  const project = (await created.json()).id;
  try {
    await page.goto(`/projects/${project}/import`);
    await expect(
      page.getByRole("button", { name: "选择多个视频", exact: true }),
    ).toBeEnabled();
    await page.getByLabel("选择多个视频文件").setInputFiles(files[0]);
    await page
      .getByRole("button", { name: "上传 1 个视频", exact: true })
      .click();
    await expect(page.locator(".batch-row.state-uploaded")).toHaveCount(1, {
      timeout: 120000,
    });
    await expect(
      page.getByRole("button", { name: "确认顺序并生成剧本", exact: true }),
    ).toBeEnabled();
    const first = (
      await (
        await page.request.get(`/api/v1/projects/${project}/episodes`)
      ).json()
    )[0];
    await page.getByLabel("选择多个视频文件").setInputFiles(files[1]);
    await expect(page.locator(".batch-row")).toHaveCount(2);
    await expect(
      page.locator(".batch-row").first().locator(".import-status"),
    ).toContainText(/已上传|已导入/);
    await expect(
      page.locator(".batch-row").last().locator(".import-status"),
    ).toHaveText("新增 · 待上传");
    expect(await page.locator(".batch-row-status a").count()).toBe(0);
    await page
      .getByRole("button", { name: "上传 1 个视频", exact: true })
      .click();
    await expect(page.locator(".batch-row.state-uploaded")).toHaveCount(2, {
      timeout: 120000,
    });
    const original = await (
      await page.request.get(`/api/v1/projects/${project}/episodes`)
    ).json();
    expect(original[0].id).toBe(first.id);
    expect(original).toHaveLength(2);
    const handle = page.getByRole("button", {
      name: "拖动第 2 集排序",
      exact: true,
    });
    const from = await handle.boundingBox(),
      to = await page.locator(".batch-row").first().boundingBox();
    await page.mouse.move(
      from!.x + from!.width / 2,
      from!.y + from!.height / 2,
    );
    await page.mouse.down();
    await page.mouse.move(from!.x + from!.width / 2, to!.y + to!.height / 2, {
      steps: 14,
    });
    await page.mouse.up();
    await expect(page.locator(".batch-row").first()).toHaveAttribute(
      "data-file",
      "第2集.mp4",
    );
    await page.getByLabel("第2集.mp4 的标题").fill("调整后的开篇");
    await page.screenshot({ path: path.join(out, "01-unified-reordered.png") });
    await page
      .getByRole("button", { name: "保存顺序与标题", exact: true })
      .click();
    await expect(
      page.getByText("全部剧集顺序与标题已更新，现有剧本和人工修改保留。", {
        exact: true,
      }),
    ).toBeVisible();
    const current = await (
      await page.request.get(`/api/v1/projects/${project}/episodes`)
    ).json();
    expect(current.map((e) => e.id)).toEqual(
      original.map((e) => e.id).reverse(),
    );
    expect(current.map((e) => e.episode_no)).toEqual([1, 2]);
    expect(current[0].title).toBe("调整后的开篇");
    await page.reload();
    await expect(page.locator(".batch-row")).toHaveCount(2);
    await expect(page.getByLabel("第2集.mp4 的标题")).toHaveValue(
      "调整后的开篇",
    );
    for (const width of [1440, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
    }
    await page
      .getByRole("button", { name: "第 1 集下移", exact: true })
      .click();
    await expect(page.locator(".batch-row").first()).toHaveAttribute(
      "data-file",
      "第1集.mp4",
    );
    await page.screenshot({ path: path.join(out, "02-mobile-order.png") });
    expect(
      await (
        await page.request.get(`/api/v1/projects/${project}/generation-batches`)
      ).json(),
    ).toEqual([]);
    expect(ai).toEqual([]);
    expect(errors).toEqual([]);
    await fs.writeFile(
      path.join(out, "report.json"),
      JSON.stringify(
        {
          projectId: project,
          realUploads: 2,
          unifiedList: true,
          dragSorted: true,
          allNumbersUpdated: true,
          refreshRestored: true,
          aiRequests: ai,
          browserErrors: errors,
          cleanupRequested: true,
        },
        null,
        2,
      ),
    );
  } finally {
    const removed = await page.request.delete(`/api/v1/projects/${project}`, {
      headers: headers(),
    });
    expect(removed.ok()).toBe(true);
  }
});

test("parallel upload pause restores original associations, continues after a real PUT failure and never generates before confirmation", async ({
  page,
  context,
}) => {
  test.setTimeout(240000);
  await fs.mkdir(out, { recursive: true });
  const files = [path.join(out, "第1集.mp4"), path.join(out, "第2集.mp4")];
  for (const f of files) await fs.copyFile(source, f);
  const headers = await login(page);
  const created = await page.request.post("/api/v1/projects", {
    headers: headers(),
    data: {
      name: "新流程续传验收 " + Date.now(),
    },
  });
  const project = (await created.json()).id;
  const cdp = await context.newCDPSession(page);
  try {
    await page.goto(`/projects/${project}/import`);
    await expect(
      page.getByRole("button", { name: "选择多个视频", exact: true }),
    ).toBeEnabled();
    await page.getByLabel("选择多个视频文件").setInputFiles(files);
    await cdp.send("Network.enable");
    await cdp.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: 0,
      downloadThroughput: -1,
      uploadThroughput: 140000,
    });
    await page.getByRole("button", { name: "上传 2 个视频" }).click();
    await expect(page.locator(".state-uploading")).toHaveCount(2);
    await page.getByRole("button", { name: "暂停上传", exact: true }).click();
    await expect(page.locator(".state-paused")).toHaveCount(2);
    await cdp.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: 0,
      downloadThroughput: -1,
      uploadThroughput: -1,
    });
    await page.reload();
    await expect(page.locator(".batch-row")).toHaveCount(2);
    await expect(
      page.getByRole("button", { name: "继续上传未完成项" }),
    ).toBeDisabled();
    await page.getByLabel("选择多个视频文件").setInputFiles(files);
    let fail = true;
    await page.route(/^https:\/\//, async (route) => {
      if (fail && route.request().method() === "PUT") {
        fail = false;
        await route.abort("connectionfailed");
      } else await route.continue();
    });
    await page.getByRole("button", { name: "继续上传未完成项" }).click();
    await expect(page.locator(".state-failed")).toHaveCount(1);
    await expect(page.locator(".state-uploaded")).toHaveCount(1, {
      timeout: 120000,
    });
    await page.getByRole("button", { name: "重试上传", exact: true }).click();
    await expect(page.locator(".state-uploaded")).toHaveCount(2, {
      timeout: 120000,
    });
    expect(
      await (
        await page.request.get(`/api/v1/projects/${project}/episodes`)
      ).json(),
    ).toHaveLength(2);
    expect(
      await (
        await page.request.get(`/api/v1/projects/${project}/generation-batches`)
      ).json(),
    ).toEqual([]);
  } finally {
    await cdp.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: 0,
      downloadThroughput: -1,
      uploadThroughput: -1,
    });
    expect(
      (
        await page.request.delete(`/api/v1/projects/${project}`, {
          headers: headers(),
        })
      ).ok(),
    ).toBe(true);
  }
});
