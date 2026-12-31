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
    await page.getByRole("button", { name: "取消" }).click();
    expect(writes).toBe(0);
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
});

test("Leader 交接确认和审计，撤权清除成员详情", async ({ page }) => {
    await page.clock.install();
    const before = {
        ...project,
        members: { first: "a", second: "b" },
        leader: "first",
    };
    const after = { ...before, leader: "second" };
    let writes = 0;
    await page.route("**/api/registry", (r) => {
        if (r.request().method() === "POST") {
            writes++;
            expect(r.request().postDataJSON()).toEqual({
                action: "leader",
                agent: "second",
                project: "demo",
                version: 1,
            });
            return r.fulfill({ json: { event: "handoff", version: 2 } });
        }
        return r.fulfill({
            json: {
                ...base,
                projects: [writes ? after : before],
                version: writes ? 2 : 1,
                accounts: ["a", "b"].map((account_id) => ({
                    account_id,
                    username: "隔离用户" + account_id,
                    status: "active",
                    credential: "unknown",
                })),
                audit: writes
                    ? [
                          {
                              id: "handoff",
                              actor: "admin",
                              action: "leader",
                              version: 2,
                              project: "demo",
                              before,
                              after,
                              time: "2026-01-01T00:00:00Z",
                          },
                      ]
                    : [],
            },
        });
    });
    await start(page);
    await page.getByText("交接 Leader", { exact: true }).click();
    await expect(page.getByRole("dialog")).toContainText("first 将转为 Worker");
    expect(writes).toBe(0);
    await page.getByText("确认变更").click();
    await expect(page.getByRole("status")).toContainText("已核实指定 Leader");
    await expect(
        page
            .locator(".pr-member")
            .filter({ hasText: "second" })
            .getByText("Leader", { exact: true }),
    ).toBeVisible();
    const audit = page
        .locator("details")
        .filter({ hasText: "指定 Leader · v2" });
    await audit.locator("summary").click();
    await expect(audit).toContainText("Leader first");
    await expect(audit).toContainText("Leader second");
    await page.route("**/api/access", (r) => r.fulfill({ status: 403 }));
    await page.clock.fastForward(31000);
    await expect(page.getByText(/授权已变化/)).toBeVisible();
    await expect(page.locator(".pr-member, details")).toHaveCount(0);
    expect(writes).toBe(1);
});

test("已有 Issue 导入与首次派单演练分开确认，建议不升级为正式优先级", async ({
    page,
}) => {
    let active = true;
    const writes: string[] = [];
    await page.route("**/api/registry", (r) => r.fulfill({ json: base }));
    const issue = {
        ref: "org/web#7",
        labels: ["type:bug"],
        points: 3,
        title: "保留优先级",
        priority: "P3",
        suggestion: null,
    };
    await page.route("**/api/intake/demo", (r) => {
        if (r.request().method() === "POST") {
            const body = r.request().postDataJSON();
            expect(body.digest).toBe("sample");
            expect(body.ref).toBe(writes.length ? issue.ref : null);
            writes.push(body.action);
            return r.fulfill({ json: { event: body.action } });
        }
        return r.fulfill({
            json: {
                mode: "isolated",
                version: 1,
                digest: "sample",
                github: {
                    repo: "org/web",
                    observed: 1767225600,
                    pulls: [
                        { ref: "org/web#8", title: "更新说明", labels: [] },
                    ],
                },
                leader: "first",
                active,
                issues: [
                    issue,
                    {
                        ...issue,
                        ref: "org/api#7",
                        title: "[Web] fix: 缺少优先级",
                        points: null,
                        planning: {
                            labels: ["area:web"],
                            points: 3,
                            basis: "module",
                        },
                        priority: null,
                        suggestion: "P1",
                    },
                ],
                records: writes.map((action) => ({
                    event: action,
                    action,
                    actor: "owner",
                    ref: action === "import" ? null : issue.ref,
                    time: "2026-01-01T00:00:00Z",
                })),
            },
        });
    });
    await start(page);
    const panel = page.locator(".intake");
    const click = (name: string) =>
        panel.getByRole("button", { name, exact: true }).click();
    await click("预览清单");
    await expect(panel).toContainText("P3");
    await panel.getByText("开放 PR（1）").click();
    await expect(
        panel.getByRole("link", { name: "#8 · 更新说明" }),
    ).toHaveAttribute("href", "https://github.com/org/web/pull/8");
    await expect(panel.locator(".issue-preview")).toHaveCount(2);
    await expect(panel).toContainText("P1");
    const rows = panel.locator(".issue-preview");
    await expect(rows.first()).not.toContainText("建议点数");
    await expect(rows.last()).toContainText("建议点数 3");
    await expect(rows.last()).toContainText("建议标签 area:web");
    await expect(rows.last()).toContainText("所有者优先级 未指定");
    await click("导入清单");
    expect(writes).toEqual([]);
    await click("确认导入");
    await expect(panel.getByText("核对首次派单")).toHaveCount(1);
    const offsets = await panel
        .locator(".issue-preview > div:nth-child(2)")
        .evaluateAll((cells) =>
            cells.map((cell) => cell.getBoundingClientRect().left),
        );
    expect(offsets).toHaveLength(2);
    expect(offsets[0]).toBe(offsets[1]);
    await click("核对首次派单");
    await click("取消");
    expect(writes).toEqual(["import"]);
    await click("核对首次派单");
    await click("确认演练");
    await expect(panel).toContainText("已确认演练");
    await expect(panel.getByText("核对首次派单")).toHaveCount(0);
    await page.route("**/api/tasks", (r) =>
        r.fulfill({
            json: {
                mode: "isolated",
                projects: [
                    {
                        ...project,
                        leader: "first",
                        available: active,
                        issues: [issue],
                        state: "imported",
                        confirmed: issue.ref,
                    },
                ],
            },
        }),
    );
    for (active of [false, true]) {
        await page.getByRole("button", { name: "任务", exact: true }).click();
        await expect(page.locator(".ws-row")).toContainText("已确认演练");
        await expect(page.getByText(/Leader first（不可用）/)).toHaveCount(
            active ? 0 : 1,
        );
        await page.getByText("成员与导入").click();
        await click("预览清单");
        await expect(panel).toContainText("已确认演练");
        await expect(panel.getByText(/Leader first（不可用）/)).toHaveCount(
            active ? 0 : 1,
        );
        await expect(panel.getByText("核对首次派单")).toHaveCount(0);
    }
    expect(writes).toEqual(["import", "confirm"]);
});

test("管理员读取指定 GitHub App 仓库后预览，无需手工登记", async ({ page }) => {
    let reads = 0;
    const repo = "example/private";
    await page.route("**/api/registry", (r) =>
        r.fulfill({
            json: {
                ...base,
                githubSources: { demo: repo },
                projects: reads ? [{ ...project, repos: [repo] }] : [],
                version: reads,
            },
        }),
    );
    await page.route("**/api/github-import/demo", (r) => {
        expect(r.request().postDataJSON()).toBe(0);
        reads++;
        return r.fulfill({ json: { issues: 0, pulls: 0, observed: 123 } });
    });
    await start(page);
    await page.getByRole("button", { name: "读取 " + repo }).click();
    await expect(page.getByRole("status")).toContainText("0 条 Issue");
    await expect(page.getByRole("button", { name: "预览清单" })).toBeVisible();
    expect(reads).toBe(1);
});

test("键盘取消创建和修改配置后回到原按钮，不保存草稿", async ({ page }) => {
    let writes = 0;
    await page.route("**/api/registry", (route) => {
        if (route.request().method() !== "GET") writes++;
        return route.fulfill({ json: base });
    });
    await start(page);
    const dialog = page.getByRole("dialog");
    for (const name of ["创建项目", "修改配置"]) {
        const trigger = page.getByRole("button", { name, exact: true });
        await expect(trigger).toBeEnabled();
        await trigger.press("Enter");
        await expect(dialog).toBeVisible();
        await page.keyboard.press("Escape");
        await expect(dialog).toHaveCount(0);
        await expect(trigger).toBeFocused();
        await page.keyboard.press("Enter");
        await expect(dialog).toBeVisible();
        if (name === "创建项目") {
            await page.getByLabel("项目 ID").fill("draft");
            await page.getByLabel("项目名称").fill("待核对");
            await page.getByLabel("业务仓库").fill("org/web");
        }
        await dialog.getByRole("button", { name: "核对配置" }).press("Enter");
        await expect(dialog).toHaveAccessibleName("确认变更");
        await dialog.getByRole("button", { name: "取消" }).press("Enter");
        await expect(dialog).toHaveCount(0);
        await expect(trigger).toBeFocused();
    }
    expect(writes).toBe(0);
});
