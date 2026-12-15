import { test, expect } from "@playwright/test";
for (const width of [1440, 390]) {
    test("终端确认与租约核查 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 });
        const revision = "b".repeat(40);
        const worker = {
            agent_id: "worker-a",
            freshness: "unknown",
            membership: "enabled",
            availability: "unknown",
            quota_remaining_percent: 0,
            quota: { state: "known", hint: "pause" },
        };
        const task = {
            agent_id: "worker-a",
            assignment_id: "asg_pending",
            issue_ref: "org/app#1",
            status: "active",
            session_id: "session-1",
            lease_status: "unknown",
            evidence: {
                repository: "org/app",
                kind: "delivery",
                checkpoint: "a".repeat(40),
                report: "matched",
            },
        };
        let receipt: null | {
            action: string;
            request_id: string;
            status: string;
        } = null;
        const snapshot = {
            paused: false,
            revision,
            leader: "leader",
            project_id: "demo",
            workers: [worker],
            sessions: [],
            event_count: 3,
            checked_at: new Date().toISOString(),
            assignments: [
                task,
                {
                    ...task,
                    assignment_id: "released",
                    issue_ref: "org/app#2",
                    lease_status: "released",
                },
            ],
        };
        await page.route("**/pair/request", (r) =>
            r.fulfill({ json: { handle: "a".repeat(43), code: "12345678" } }),
        );
        await page.route("**/v1/workbench", (r) =>
            r.fulfill({
                json: { ...snapshot, management: { quota: true, receipt } },
            }),
        );
        const sent: unknown[] = [];
        await page.route("**/v1/workbench/proposals", (r) => {
            const body = r.request().postDataJSON();
            expect(r.request().headers()["x-madk-session"]).toBe(
                "a".repeat(43),
            );
            sent.push(body);
            receipt = {
                action: body.action,
                request_id: "pending-" + sent.length,
                status: "pending",
            };
            return r.fulfill({ status: 202, json: receipt });
        });
        await page.goto("/");
        const click = (name: string) =>
            page.getByRole("button", { name, exact: true }).click();
        const open = async (name: string) => {
            if (width < 1081) await click("切换菜单");
            await click(name);
        };
        await click("申请工作台配对");
        await click("读取项目");
        await expect(page.locator(".wbColumns")).toBeVisible();
        await page.getByRole("button", { name: /活跃派单.*1/ }).click();
        await expect(
            page.getByRole("heading", { name: "派单队列 · 1" }),
        ).toBeVisible();
        await expect(page.getByText("org/app#2")).toHaveCount(0);
        await open("租约核查");
        await expect(page.getByText(/已交付，待核实释放/)).toBeVisible();
        await expect(page.getByText("org/app#2")).toHaveCount(0);
        await open("项目管理");
        await click("申请暂停派单");
        await expect(page.getByText(/等待私人终端确认/)).toBeVisible();
        await expect(
            page.getByRole("button", { name: "申请暂停派单" }),
        ).toBeDisabled();
        expect(sent).toEqual([{ action: "pause", revision }]);
        receipt = {
            action: "pause",
            request_id: "pending-1",
            status: "verified",
        };
        snapshot.paused = true;
        await click("刷新");
        await expect(page.getByText(/写入已回读/)).toBeVisible();
        await expect(
            page.getByRole("button", { name: "申请恢复派单" }),
        ).toBeEnabled();
        await open("成员额度");
        await expect(page.getByText(/多条活跃派单/)).toHaveCount(0);
        await page
            .getByRole("combobox", { name: "成员", exact: true })
            .selectOption("worker-a");
        await page.getByLabel("剩余百分比").fill("0");
        await page.getByLabel("重置时间").fill("2000-01-01T12:00");
        await click("申请登记额度");
        await expect(page.getByRole("alert")).toHaveText(
            "请选择未来的重置时间。",
        );
        expect(sent).toHaveLength(1);
        await page.getByLabel("重置时间").fill("2099-01-01T12:00");
        await expect(page.getByText("请选择未来的重置时间。")).toHaveCount(0);
        await click("申请登记额度");
        await expect(page.getByText("pending-2")).toBeVisible();
        const status = page
            .getByRole("status")
            .filter({ hasText: "pending-2" });
        await expect(status).toHaveCSS("position", "static");
        await expect(status).toContainText("在额度重置前");
        await expect(
            page.getByRole("button", { name: "申请登记额度" }),
        ).toBeDisabled();
        expect(sent[1]).toMatchObject({
            action: "quota",
            agent: "worker-a",
            remaining: 0,
            revision,
        });
        await page.locator("details summary").first().click();
        await expect(page.getByText(/建议暂停派单/)).toBeVisible();
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBeLessThanOrEqual(width);
        receipt = {
            action: "quota",
            request_id: "pending-2",
            status: "expired",
        };
        await click("刷新");
        await expect(status).toContainText("请求已过期");
        await expect(
            page.getByRole("button", { name: "申请登记额度" }),
        ).toBeEnabled();
        worker.membership = "disabled";
        await click("刷新");
        await expect(page.getByText(/没有已启用的成员/)).toBeVisible();
        await expect(page.getByRole("combobox", { name: "成员" })).toHaveCount(
            0,
        );
        expect(sent).toHaveLength(2);
    });
}
