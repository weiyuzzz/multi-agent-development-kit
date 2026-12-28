import { test, expect } from "@playwright/test";
for (const width of [1440, 390, 320]) {
    test("项目工作台 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 });
        let status = 200;
        const worker = {
            agent_id: "worker-a",
            availability: "unknown",
            membership: "enabled",
            freshness: "unknown",
            quota_remaining_percent: 0,
        };
        const row = {
            agent_id: "worker-a",
            assignment_id: "asg_1",
            issue_ref: "owner/repo#1",
            status: "active",
            session_id: null,
            lease_status: "unknown",
        };
        const snapshot = {
            outcomes: {
                milestone: "V1",
                baseline: "B1",
                candidate: "c".repeat(40),
                release_missing: ["QA-2"],
                accepted: 1,
                total: 3,
                percent: 40,
                execution_authorized: false,
                items: {
                    "owner/repo#1": {
                        priority: 1,
                        budget: 8,
                        reason: "dependency",
                        missing: ["AUTH-1"],
                        stale: ["QA-2"],
                        dependencies: ["owner/repo#8"],
                        alerts: ["stalled"],
                        spent: 4,
                        remaining: null,
                    },
                },
            },
            project_id: "project-test",
            revision: "a".repeat(40),
            checked_at: new Date().toISOString(),
            event_count: 8,
            activity: Array(60).fill(0),
            workers: [worker],
            assignments: [
                row,
                { ...row, assignment_id: "asg_2", issue_ref: "owner/repo#2" },
                {
                    ...row,
                    assignment_id: "asg_3",
                    issue_ref: "owner/repo#3",
                    status: "blocked",
                    session_id: "run-2",
                },
            ],
            sessions: [],
        };
        await page.route("**/pair/request", (r) =>
            r.fulfill({ json: { handle: "a".repeat(43), code: "12345678" } }),
        );
        await page.route("**/v1/workbench", (r) => {
            expect(r.request().headers()["x-madk-session"]).toBe(
                "a".repeat(43),
            );
            return r.fulfill({ status, json: status === 200 ? snapshot : {} });
        });
        await page.goto("/");
        await expect(page.locator("body")).not.toContainText(
            /星云商城|模拟数据|演示账号/,
        );
        await page.getByText("申请工作台配对").click();
        await page.getByText("读取项目").click();
        await expect(page.getByText(/有多条活跃派单/)).toBeVisible();
        const outcomes = page.getByRole("region", { name: "验收与决策" });
        for (const text of [
            "加权 40%",
            "候选版本 cccccccccc",
            "等待前置验收",
            "AUTH-1",
            "QA-2",
            "验收停滞",
            "剩余 未知",
        ]) {
            await expect(outcomes).toContainText(text);
        }
        await expect(page.locator(".plot span")).toHaveCount(60);
        await page.getByLabel("派单状态").selectOption("blocked");
        await expect(page.locator("details summary").first()).toContainText(
            "#3",
        );
        await page.locator("summary").first().press("Enter");
        await expect(page.getByText(/run-2/)).toBeVisible();
        await page.locator("summary").last().click();
        await expect(page.getByText(/剩余额度 0%/)).toBeVisible();
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBeLessThanOrEqual(width);
        status = 503;
        await page.getByRole("button", { name: "刷新" }).click();
        await expect(page.getByText(/无法同步项目/)).toBeVisible();
        await expect(page.getByText(/run-2/)).toBeVisible();
        status = 403;
        await page.getByRole("button", { name: "刷新" }).click();
        await expect(page.getByText(/run-2/)).toHaveCount(0);
        await expect(page.getByText("申请工作台配对")).toBeVisible();
    });
}
test("业务仓库状态与任务关联，CI 单独刷新", async ({ page }) => {
    const issue = {
        number: 42,
        title: "真实待办标题",
        updated_at: "2026-01-01T00:00:00Z",
    };
    const pull = {
        ...issue,
        number: 43,
        title: "<img src=x>标题",
        head_sha: "c".repeat(40),
        ci: "failure",
    };
    const business = {
        repository: "acme/app",
        issues: { rows: [issue], limited: false },
        pulls: { rows: [pull], limited: true },
    };
    const snapshot = {
        project_id: "project-a",
        leader: "worker",
        paused: false,
        revision: "a".repeat(40),
        checked_at: new Date().toISOString(),
        event_count: 1,
        business,
        workers: [],
        sessions: [],
        assignments: [
            {
                assignment_id: "asg_1",
                agent_id: "worker",
                issue_ref: "acme/app#42",
                status: "active",
                lease_status: "unknown",
                session_id: null,
            },
        ],
    };
    await page.route("**/pair/request", (r) =>
        r.fulfill({ json: { handle: "a".repeat(43), code: "12345678" } }),
    );
    await page.route("**/v1/workbench", (r) => r.fulfill({ json: snapshot }));
    await page.goto("/");
    await page.getByText("申请工作台配对").click();
    await page.getByText("读取项目").click();
    await page.getByText("真实待办标题").click();
    await expect(page.getByRole("alert")).toContainText("当前 Leader");
    await page.getByRole("button", { name: /CI 失败 1/ }).click();
    await expect(page.locator(".wb img")).toHaveCount(0);
    await page.getByText(/#43/).click();
    await expect(page.getByText(pull.head_sha)).toBeVisible();
    await expect(page.getByText("1 条派单")).toBeVisible();
    pull.ci = "success";
    await page.getByRole("button", { name: "刷新" }).click();
    await expect(page.getByText("CI 通过")).toBeVisible();
    await page.getByLabel("CI 状态").selectOption("failure");
    await expect(page.getByText("没有匹配的 PR")).toBeVisible();
});
