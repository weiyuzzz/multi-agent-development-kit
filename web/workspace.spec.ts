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
test("Leader 在窄屏核对点数和标签建议，不提供演练入口", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 820 });
    const issue = {
        ref: "org/one#1",
        title: "[Worker] fix: 交接",
        priority: "P3",
        suggestion: null,
        labels: [],
        points: null,
        planning: {
            labels: ["type:bug", "area:worker"],
            points: 3,
            basis: "module",
        },
    };
    await page.route("**/api/tasks", (r) =>
        r.fulfill({
            json: {
                mode: "isolated",
                projects: [
                    { ...projects[0], state: "imported", issues: [issue] },
                ],
            },
        }),
    );
    await start(page, "leader");
    await page.getByRole("button", { name: "任务", exact: true }).click();
    const row = page.locator(".ws-row");
    await expect(row).toContainText("所有者优先级 P3");
    await expect(row).toContainText("建议标签 type:bug · area:worker");
    await expect(row).toContainText("建议点数 3");
    await expect(row).toContainText("单模块");
    await expect(row.getByRole("button")).toHaveCount(0);
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
});

test("Leader 只读任务随授权范围变化收起，不回退到其他项目", async ({
    page,
}) => {
    await page.clock.install();
    await page.route("**/api/usage", (r) =>
        r.fulfill({
            json: {
                mode: "isolated",
                generated_at: new Date().toISOString(),
                projects: [],
            },
        }),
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

test("窄屏撤销与恢复必须确认并回读，冲突后刷新", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    let revoked = false,
        writes = 0;
    await page.route("**/api/accounts", (r) =>
        r.fulfill({
            json: { accounts: [], audit: [], version: 0, mode: "isolated" },
        }),
    );
    await page.route("**/api/access-log", (r) => {
        const request = r.request();
        if (request.method() === "POST") {
            expect(request.headers()["x-madk-csrf"]).toBe("fixture");
            expect(request.postDataJSON()).toEqual({
                action: revoked ? "restore" : "revoke",
                target: "dev",
            });
            writes++;
            if (writes === 2) return r.fulfill({ status: 409 });
            revoked = !revoked;
            return r.fulfill({ json: { event: writes } });
        }
        return r.fulfill({
            json: { records: [], targets: [{ actor: "dev", revoked }] },
        });
    });
    await start(page, "admin");
    const click = (name: string) =>
        page.getByRole("button", { name, exact: true }).click();
    await click("访问审计");
    await click("撤销访问");
    await click("取消");
    expect(writes).toBe(0);
    await click("撤销访问");
    await click("确认变更");
    await expect(page.getByText("已撤销", { exact: true })).toBeVisible();
    await click("恢复访问");
    await click("确认变更");
    await expect(page.getByRole("status")).toContainText("状态已变化");
    await click("恢复访问");
    await click("确认变更");
    await expect(page.getByText("未撤销", { exact: true })).toBeVisible();
    expect(writes).toBe(3);
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(320);
});
test("项目授权按当前业务仓库核对", async ({ page }) => {
    for (const path of ["accounts", "registry"])
        await page.route("**/api/" + path, (r) =>
            r.fulfill({
                json: {
                    mode: "isolated",
                    accounts: [],
                    audit: [],
                    version: 0,
                    projects,
                    githubApp: {
                        state: "observed",
                        observed: 1767225600,
                        repos: { "org/one": "match", "org/two": "review" },
                    },
                },
            }),
        );
    await start(page, "admin");
    await page.getByRole("button", { name: "项目", exact: true }).click();
    await page.getByText(/GitHub App ·/).click();
    await expect(page.getByText("符合权限清单")).toBeVisible();
    await page.locator(".pr-item").filter({ hasText: "two" }).click();
    await page.getByText(/GitHub App ·/).click();
    await expect(page.getByText("权限需复核")).toBeVisible();
    await expect(page.getByText("符合权限清单")).toHaveCount(0);
});
