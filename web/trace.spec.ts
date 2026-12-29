import { test, expect } from "@playwright/test";
for (const width of [360, 1440]) {
    test("授权范围内的协作路径 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 920 });
        let status = 200;
        const project_id = "team",
            revision = "a".repeat(40);
        const session = (session_id: string) => ({
            session_id,
            agent_id: "worker",
            status: "waiting_input",
            freshness: "unknown",
            control_status: "unknown",
        });
        const row = {
            assignment_id: "asg",
            session_id: "run",
            relation: "root",
            previous_session_id: null,
            thread: 1,
            device_id: "laptop",
            shared: false,
            observed_at: new Date().toISOString(),
            activity: "waiting_input",
        };
        const trace = {
            project_id,
            revision,
            repository: "group/work",
            attempts: 1,
            sessions: 2,
            threads: 1,
            unassigned: 0,
            evidence: "verified",
            rows: [
                row,
                {
                    ...row,
                    session_id: "next",
                    relation: "resume",
                    previous_session_id: "run",
                    device_id: "desk",
                },
            ],
        };
        const snapshot = {
            project_id,
            revision,
            event_count: 5,
            checked_at: new Date().toISOString(),
            workers: [
                {
                    agent_id: "worker",
                    membership: "enabled",
                    availability: "unknown",
                    freshness: "unknown",
                    quota_remaining_percent: "unknown",
                },
            ],
            assignments: [
                {
                    agent_id: "worker",
                    assignment_id: "asg",
                    issue_ref: "full/repository#4",
                    status: "active",
                    session_id: "run",
                    lease_status: "held",
                },
            ],
            sessions: [session("run"), session("next")],
            trace,
        };
        await page.route("**/pair/request", (r) =>
            r.fulfill({ json: { handle: "a".repeat(43), code: "12345678" } }),
        );
        await page.route("**/v1/workbench", (r) =>
            r.fulfill({ status, json: status === 200 ? snapshot : {} }),
        );
        await page.goto("/");
        await page.getByText("申请工作台配对").click();
        await page.getByText("读取项目").click();
        const flow = page.getByRole("region", { name: "协作路径" });
        await expect(flow).toContainText("full/repository#4");
        const count = await flow.locator(".traceCount").innerText();
        await flow.locator("summary").click();
        await expect(flow.getByText("run → 续接 next")).toBeVisible();
        await flow.getByRole("button", { name: "列表", exact: true }).click();
        await flow.locator("select").selectOption("desk");
        await expect(flow.locator(".traceCount")).toHaveText(count);
        await expect(flow.locator(".traceRow")).toHaveCount(2);
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBeLessThanOrEqual(width);
        expect(
            await page.evaluate(() =>
                JSON.stringify([localStorage, sessionStorage]),
            ),
        ).not.toContain("laptop");
        trace.project_id = "another";
        await page.getByRole("button", { name: "刷新" }).click();
        await expect(flow).toHaveCount(0);
        await expect(page.getByText(/无法同步项目/)).toBeVisible();
        trace.project_id = project_id;
        await page.getByRole("button", { name: "刷新" }).click();
        await expect(flow).toBeVisible();
        status = 403;
        await page.getByRole("button", { name: "刷新" }).click();
        await expect(flow).toHaveCount(0);
        await expect(page.locator("body")).not.toContainText(
            "full/repository#4",
        );
    });
}
