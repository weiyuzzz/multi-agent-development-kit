import { test, expect, type Page } from "@playwright/test";

async function connect(page: Page) {
    const worker = {
        agent_id: "windows-01",
        availability: "online",
        membership: "enabled",
        freshness: "fresh",
        quota_remaining_percent: 0,
    };
    const task = {
        agent_id: worker.agent_id,
        assignment_id: "asg_workbench_28",
        issue_ref: "acme/console#28",
        status: "active",
        session_id: "run-28",
        lease_status: "held",
    };
    const session = {
        agent_id: worker.agent_id,
        session_id: "run-28",
        status: "running",
        control_status: "ready",
        freshness: "fresh",
    };
    const snapshot = {
        project_id: "workbench-test",
        revision: "a".repeat(40),
        checked_at: new Date().toISOString(),
        event_count: 8,
        workers: [worker],
        sessions: [session],
        assignments: [
            task,
            {
                ...task,
                assignment_id: "asg_other",
                agent_id: "other",
                issue_ref: "acme/console#31",
                status: "blocked",
            },
        ],
        business: {
            repository: "acme/console",
            issues: {
                limited: false,
                rows: [
                    {
                        number: 28,
                        title: "核对跨设备心跳与工作台在线状态",
                        updated_at: new Date().toISOString(),
                    },
                ],
            },
            pulls: { limited: false, rows: [] },
        },
    };
    let status = 200;
    await page.route("**/pair/request", (r) =>
        r.fulfill({ json: { handle: "a".repeat(43), code: "12345678" } }),
    );
    await page.route("**/v1/workbench", (r) =>
        r.fulfill({ status, json: status === 200 ? snapshot : {} }),
    );
    await page.goto("/");
    await page.getByText("申请工作台配对").click();
    await page.getByText("读取项目").click();
    await expect(page.locator(".wbColumns")).toBeVisible();
    return {
        snapshot,
        task,
        worker,
        session,
        setStatus: (n: number) => {
            status = n;
        },
    };
}
for (const width of [1440, 390, 320]) {
    test("详情联动、键盘返回与列表定位 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 844 });
        await connect(page);
        const ref = page
            .locator(".wbRecord summary > span:first-child")
            .first();
        expect(
            await ref.evaluate((el) => {
                const range = document.createRange();
                range.selectNodeContents(el.firstChild!);
                return range.getClientRects().length;
            }),
        ).toBe(1);
        const search = page.getByLabel("搜索记录");
        await search.fill("心跳");
        const trigger = page.getByRole("button", {
            name: "任务详情 asg_workbench_28",
        });
        await trigger.press("Enter");
        const dialog = page.getByRole("dialog");
        await expect(dialog).toHaveAccessibleName("任务详情");
        await expect(dialog.getByRole("link")).toHaveAttribute(
            "href",
            "https://github.com/acme/console/issues/28",
        );
        await expect(dialog).toContainText("核对跨设备心跳");
        await dialog.getByRole("button", { name: /windows-01/ }).click();
        await expect(dialog).toHaveAccessibleName("成员详情");
        await expect(dialog).toContainText("0%");
        await dialog.getByRole("button", { name: /^run-28/ }).click();
        await expect(dialog).toHaveAccessibleName("会话详情");
        await expect(dialog).toContainText("就绪");
        await expect(dialog).not.toContainText("asg_other");
        expect(
            await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true);
        await dialog.getByRole("button", { name: /asg_workbench_28/ }).click();
        await expect(dialog).toHaveAccessibleName("任务详情");
        await dialog.getByRole("button", { name: "返回上一条详情" }).click();
        await expect(dialog).toHaveAccessibleName("会话详情");
        await page.keyboard.press("Escape");
        await expect(dialog).toHaveCount(0);
        await expect(trigger).toBeFocused();
        await expect(search).toHaveValue("心跳");
        await search.clear();
        await page.getByRole("button", { name: "任务详情 asg_other" }).click();
        await expect(dialog).toContainText("未找到与该成员匹配的会话");
        await expect(
            dialog.getByRole("button", { name: /run-28/ }),
        ).toHaveCount(0);
        await dialog.getByRole("button", { name: "关闭详情" }).click();
        await expect(dialog).toHaveCount(0);
    });
}
test("详情随刷新更新、提示失效并在授权撤销时清空", async ({ page }) => {
    await page.clock.install();
    const data = await connect(page);
    await page
        .getByRole("button", { name: "任务详情 asg_workbench_28" })
        .click();
    const dialog = page.getByRole("dialog");
    data.task.lease_status = "released";
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("已释放");
    data.setStatus(503);
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("同步失败");
    data.setStatus(200);
    data.snapshot.assignments.shift();
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("已找不到此记录");
    await expect(dialog).not.toContainText("asg_workbench_28");
    data.setStatus(403);
    await page.clock.fastForward(31000);
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText("申请工作台配对")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("windows-01");
});
test("从会话、租约和 Issue 进入同一任务", async ({ page }) => {
    await connect(page);
    const dialog = page.getByRole("dialog");
    const click = (name: string) =>
        page.getByRole("button", { name, exact: true }).click();
    await click("Codex 会话");
    await click("会话详情 run-28");
    await dialog.getByRole("button", { name: /asg_workbench_28/ }).click();
    await expect(dialog).toHaveAccessibleName("任务详情");
    await click("关闭详情");
    await click("租约核查");
    await page.locator("summary").filter({ hasText: "#28" }).click();
    await click("查看任务详情");
    await expect(dialog).toContainText("asg_workbench_28");
    await click("关闭详情");
    await click("Issue 与 PR");
    await page.locator("summary").filter({ hasText: "#28" }).click();
    await page.getByRole("button", { name: /asg_workbench_28/ }).click();
    await expect(dialog).toContainText("asg_workbench_28");
});
