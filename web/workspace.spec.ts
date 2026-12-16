import { test, expect, type Page } from "@playwright/test";
const summaries = [
    { id: "one", name: "同名", memberCount: 2 },
    { id: "two", name: "同名", memberCount: 3 },
];
const projects = summaries.map((p) => ({
    ...p,
    repos: ["org/" + p.id],
    leader: null,
    members: {},
    available: false,
    issues: [],
    state: "empty",
    confirmed: null,
}));
async function start(page: Page, role: string) {
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "集成测试",
                csrf: "fixture",
                expiresIn: 600,
            },
        }),
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({
            json: {
                role,
                projects: summaries,
                workspaceEnabled: true,
                usageEnabled: role !== "worker",
                accountAdmin: role === "admin",
            },
        }),
    );
    await page.goto("/login/");
}
test("Worker 仅显示项目摘要，撤除项目后清除原范围", async ({ page }) => {
    const calls: string[] = [];
    page.on("request", (r) => {
        if (r.url().includes("/api/")) calls.push(new URL(r.url()).pathname);
    });
    await page.clock.install();
    await start(page, "worker");
    await expect(page.getByRole("heading", { name: "同名" })).toHaveCount(2);
    await expect(page.getByRole("navigation").getByRole("button")).toHaveCount(
        1,
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({
            json: { role: "worker", projects: [], workspaceEnabled: true },
        }),
    );
    await page.clock.fastForward(31000);
    await expect(page.getByText("暂无可见项目。")).toBeVisible();
    await expect(page.getByText("同名")).toHaveCount(0);
    expect([...new Set(calls)]).toEqual(["/api/access"]);
});
test("同名项目从任务进入成员与导入，审计仅管理员可读", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    const snapshot = {
        mode: "isolated",
        accounts: [],
        audit: [],
        version: 0,
        projects,
    };
    for (const path of ["accounts", "registry", "tasks"])
        await page.route("**/api/" + path, (r) =>
            r.fulfill({ json: snapshot }),
        );
    await page.route("**/api/access-log", (r) =>
        r.fulfill({
            json: {
                records: [
                    {
                        id: 4,
                        time: "2026-01-01 00:00:00",
                        actor: "operator",
                        target: null,
                        operation: "catalogue",
                        status: 403,
                    },
                ],
            },
        }),
    );
    await start(page, "admin");
    await page.getByRole("button", { name: "任务", exact: true }).click();
    await page.locator(".pr-item").filter({ hasText: "two" }).click();
    await page.getByText("成员与导入").click();
    await expect(page.getByText("org/two")).toBeVisible();
    await expect(page.getByText("org/one")).toHaveCount(0);
    await page.getByRole("button", { name: "访问审计" }).click();
    await expect(page.getByText("403 拒绝")).toBeVisible();
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
});
test("Leader 只读任务随授权范围变化收起，不回退到其他项目", async ({
    page,
}) => {
    await page.clock.install();
    await page.route("**/api/usage", (r) =>
        r.fulfill({ json: { mode: "isolated", projects: [] } }),
    );
    await page.route("**/api/tasks", (r) =>
        r.fulfill({
            json: {
                mode: "isolated",
                projects: [{ ...projects[0], state: "stale" }],
            },
        }),
    );
    await start(page, "leader");
    await page.getByRole("button", { name: "项目", exact: true }).click();
    await page.getByText("查看任务").last().click();
    await expect(page.getByText("当前项目没有可见的任务清单。")).toBeVisible();
    await page.getByText("返回任务列表").click();
    await expect(page.getByText(/项目或清单已变更/)).toBeVisible();
    await expect(page.getByText("成员与导入")).toHaveCount(0);
    await page.route("**/api/access", (r) =>
        r.fulfill({
            json: { role: "leader", usageEnabled: true, projects: [] },
        }),
    );
    await page.clock.fastForward(31000);
    await expect(page.locator(".ws-info")).toHaveCount(0);
});

test("账号写入回读前不能切换到旧项目状态", async ({ page }) => {
    let release!: () => void;
    const waiting = new Promise<void>((resolve) => (release = resolve));
    let posted = false;
    await page.route("**/api/accounts", async (r) => {
        if (r.request().method() === "POST") {
            posted = true;
            return r.fulfill({ json: { version: 2, event: "e" } });
        }
        if (posted) await waiting;
        return r.fulfill({
            json: {
                mode: "isolated",
                version: posted ? 2 : 1,
                accounts: [
                    {
                        username: "隔离账号",
                        platform: "cloud",
                        platform_account_id: "sample",
                        account_id: "a",
                        status: posted ? "suspending" : "active",
                    },
                ],
                audit: posted
                    ? [
                          {
                              id: "e",
                              version: 2,
                              account_id: "a",
                              action: "suspend",
                              actor: "operator",
                              time: "2026-01-01T00:00:00Z",
                          },
                      ]
                    : [],
            },
        });
    });
    await start(page, "admin");
    await page.getByRole("button", { name: "暂停", exact: true }).click();
    await page.getByRole("button", { name: "确认暂停" }).click();
    const projects = page.getByRole("button", { name: "项目", exact: true });
    await expect.poll(() => posted).toBe(true);
    await expect(projects).toBeDisabled();
    release();
    await expect(page.getByText("暂停中", { exact: true })).toBeVisible();
    await expect(projects).toBeEnabled();
});
