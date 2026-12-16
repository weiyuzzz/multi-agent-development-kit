import { test, expect, type Page } from "@playwright/test";
const project = {
    id: "demo",
    name: "示例项目",
    repos: ["org/web", "org/api"],
    members: {},
    leader: null,
};
const base = {
    mode: "isolated",
    projects: [project],
    audit: [],
    version: 1,
    accounts: [],
};
async function start(page: Page) {
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "管理",
                csrf: "fixture",
                expiresIn: 600,
            },
        }),
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({ json: { role: "admin", accountAdmin: true } }),
    );
    await page.route("**/api/accounts", (r) => r.fulfill({ json: base }));
    await page.goto("/login/");
    await page.getByRole("button", { name: "项目", exact: true }).click();
}
test("项目配置冲突后重新读取，不自动重试", async ({ page }) => {
    let writes = 0;
    await page.route("**/api/registry", (r) => {
        if (r.request().method() === "POST") {
            writes++;
            expect(r.request().postDataJSON()).toEqual({
                project: "demo",
                action: "configure",
                version: 1,
                name: "变更",
                repos: project.repos,
            });
            return r.fulfill({ status: 409, json: { error: "conflict" } });
        }
        return r.fulfill({
            json: writes
                ? {
                      ...base,
                      version: 2,
                      projects: [{ ...project, name: "外部修改" }],
                  }
                : base,
        });
    });
    await start(page);
    expect(
        await page
            .locator(".pr-item")
            .evaluate((el) => el.getBoundingClientRect().top),
    ).toBeGreaterThan(180);
    await page.getByText("修改配置").click();
    await page.getByLabel("项目名称").fill("变更");
    await page.getByText("核对配置").click();
    expect(writes).toBe(0);
    await page.getByText("确认保存").click();
    await expect(page.getByRole("status")).toContainText("冲突");
    await expect(page.getByRole("heading", { name: "外部修改" })).toBeVisible();
    expect(writes).toBe(1);
});
test("窄屏创建时拒绝重复仓库，取消不写入", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    let writes = 0;
    await page.route("**/api/registry", (r) => {
        if (r.request().method() === "POST") writes++;
        return r.fulfill({ json: base });
    });
    await start(page);
    expect(
        await page
            .locator(".pr-item")
            .evaluate((el) => el.getBoundingClientRect().top),
    ).toBeGreaterThan(180);
    await page.getByRole("button", { name: "创建项目" }).click();
    await page.getByLabel("项目 ID").fill("demo-2");
    await page.getByLabel("项目名称").fill("新项目");
    await page.getByLabel("业务仓库").fill("Org/web\norg/web");
    await page.getByText("核对配置").click();
    await expect(page.getByRole("alert")).toContainText("不同");
    await page.getByText("取消").click();
    expect(writes).toBe(0);
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
});
