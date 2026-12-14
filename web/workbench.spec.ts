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
