import { test, expect } from "@playwright/test";

for (const width of [1440, 390, 320]) {
    test("终端绑定的本机 Codex 控制 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 880 });
        const agent_id = "worker-01";
        const session_id = "session-28";
        const assignment_id = "asg-28";
        const revision = "b".repeat(40);
        const turn = "11111111-1111-1111-1111-111111111111";
        const binding = {
            agent: agent_id,
            session: session_id,
            assignment: assignment_id,
            turn,
            ticket: "ticket-1",
            paused: false,
        };
        let available = true;
        let receipt: {
            action: string;
            request_id: string;
            status: string;
            evidence?: string;
        } | null = null;
        const task = {
            agent_id,
            assignment_id,
            issue_ref: "acme/app#28",
            status: "active",
            lease_status: "unknown",
            session_id: null,
        };
        const project = {
            project_id: "workbench-test",
            revision,
            checked_at: new Date().toISOString(),
            event_count: 8,
            workers: [
                {
                    agent_id,
                    availability: "online",
                    membership: "enabled",
                    freshness: "fresh",
                    quota_remaining_percent: "unknown",
                },
            ],
            sessions: [
                {
                    agent_id,
                    session_id,
                    status: "unknown",
                    control_status: "unknown",
                    freshness: "unknown",
                },
            ],
            assignments: [
                task,
                {
                    ...task,
                    assignment_id: "other",
                    issue_ref: "acme/app#31",
                    status: "blocked",
                },
            ],
        };
        const requests: unknown[] = [];
        await page.route("**/pair/request", (r) =>
            r.fulfill({ json: { handle: "a".repeat(43), code: "12345678" } }),
        );
        await page.route("**/v1/workbench", (r) =>
            r.fulfill({
                json: {
                    ...project,
                    management: {
                        quota: false,
                        control: available ? binding : null,
                        receipt,
                    },
                },
            }),
        );
        await page.route("**/v1/workbench/proposals", (r) => {
            expect(r.request().headers()["x-madk-session"]).toBe(
                "a".repeat(43),
            );
            const body = r.request().postDataJSON();
            requests.push(body);
            receipt = {
                action: body.action,
                request_id: "req-" + requests.length,
                status: "pending",
            };
            return r.fulfill({ status: 202, json: receipt });
        });
        await page.goto("/");
        if (width === 320)
            await page.getByRole("button", { name: "切换主题" }).click();
        const click = (name: string) =>
            page.getByRole("button", { name, exact: true }).click();
        await click("申请工作台配对");
        await click("读取项目");
        const dialog = page.getByRole("dialog");
        await click("任务详情 other");
        await expect(dialog.getByText("申请暂停任务")).toHaveCount(0);
        await click("关闭详情");
        await click("任务详情 asg-28");
        await expect(dialog).toContainText("本机 Codex · 运行中");
        await expect(dialog).not.toContainText("尚未绑定会话");
        const post = dialog.getByRole("button", { name: "申请追加指令" });
        await expect(post).toBeDisabled();
        await dialog.getByLabel("追加指令").fill("先运行工作台测试");
        await post.click();
        await expect(dialog.getByRole("status")).toContainText("req-1");
        await expect(dialog.getByLabel("追加指令")).toHaveValue("");
        await expect(
            dialog.getByRole("button", { name: "申请暂停任务" }),
        ).toBeDisabled();
        expect(requests).toEqual([
            {
                revision,
                action: "turn_append",
                turn,
                ticket: "ticket-1",
                message: "先运行工作台测试",
            },
        ]);
        receipt = {
            action: "turn_append",
            request_id: "req-1",
            status: "accepted",
            evidence: turn,
        };
        binding.ticket = "ticket-2";
        await click("刷新状态");
        await expect(dialog.getByRole("status")).toContainText(
            "尚未核实执行结果",
        );
        await expect(dialog.getByLabel("追加指令")).toHaveValue("");
        await click("申请暂停任务");
        await expect(dialog.getByRole("status")).toContainText("req-2");
        receipt = {
            action: "turn_pause",
            request_id: "req-2",
            status: "interrupted",
            evidence: turn,
        };
        binding.ticket = "ticket-3";
        binding.paused = true;
        await click("刷新状态");
        await expect(dialog).toContainText("已核实本轮中断");
        await expect(post).toHaveCount(0);
        await expect(dialog).toContainText("开启新一轮");
        await dialog.getByRole("button", { name: /session-28/ }).click();
        await expect(dialog).toHaveAccessibleName("会话详情");
        await click("申请继续任务");
        await expect(dialog.getByRole("status")).toContainText("req-3");
        expect(requests.slice(1)).toEqual([
            { revision, turn, action: "turn_pause", ticket: "ticket-2" },
            { revision, turn, action: "turn_resume", ticket: "ticket-3" },
        ]);
        receipt = {
            action: "turn_resume",
            request_id: "req-3",
            status: "started",
            evidence: "turn-new",
        };
        Object.assign(binding, {
            paused: false,
            turn: "turn-new",
            ticket: "ticket-4",
        });
        await click("刷新状态");
        await expect(dialog.getByRole("status")).toContainText("新轮次启动");
        await expect(dialog.getByText("申请暂停任务")).toBeEnabled();
        expect(
            await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true);
        available = false;
        await click("刷新状态");
        await expect(dialog).toContainText("本机控制未就绪");
        await expect(post).toHaveCount(0);
        expect(requests).toHaveLength(3);
    });
}
