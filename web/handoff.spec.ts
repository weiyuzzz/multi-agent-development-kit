import { expect, test, type Page } from "@playwright/test";

const sha = "93e9fabc184c2d23aaec4079083f82c2daba890f";
async function openProject(page: Page) {
    await page.clock.install({ time: new Date("2026-12-15T08:12:00Z") });
    const now = "2026-12-15T08:12:00Z";
    const worker = {
        agent_id: "worker-east",
        membership: "enabled",
        availability: "online",
        heartbeat_source: "synced",
        heartbeat_at: now,
        stale_after_seconds: 60,
        freshness: "fresh",
        quota_remaining_percent: "unknown",
    };
    const session = {
        agent_id: worker.agent_id,
        session_id: "session-042",
        status: "ended",
        control_status: "unknown",
        freshness: "unknown",
    };
    const evidence = {
        branch: "feature/28-review",
        repository: "example/console",
        created_at: "2026-12-15T07:40:00Z",
        reported_at: "2026-12-15T08:08:00Z",
        kind: "delivery",
        report: "matched",
        pull: 42,
        checkpoint: sha,
        files: 6,
        tests: 12,
        previous: "asg-027",
        lease_id: "lease-042",
    };
    const task = {
        agent_id: worker.agent_id,
        assignment_id: "asg-028",
        issue_ref: "example/console#28",
        status: "active",
        session_id: session.session_id,
        lease_status: "held",
        evidence,
    };
    const old = {
        ...task,
        agent_id: "worker-west",
        assignment_id: "asg-027",
        status: "handed_off",
        session_id: "session-041",
        lease_status: "unknown",
        evidence: {
            ...evidence,
            kind: "handoff",
            handoff_id: "handoff-027",
            created_at: "2026-12-15T07:00:00Z",
            reported_at: "2026-12-15T07:35:00Z",
            checkpoint: "e".repeat(40),
            next: task.assignment_id,
            previous: undefined,
            remaining: 2,
            blockers: 0,
            lease_id: undefined,
            pull: undefined,
        },
    };
    const issue = {
        number: 28,
        title: "核对跨设备心跳与交接记录",
        updated_at: now,
    };
    const pull = { ...issue, number: 42, head_sha: sha, ci: "success" };
    const snapshot = {
        project_id: "example-project",
        revision: "a".repeat(40),
        checked_at: now,
        event_count: 14,
        workers: [worker, { ...worker, agent_id: old.agent_id }],
        sessions: [
            session,
            { ...session, session_id: old.session_id, agent_id: old.agent_id },
        ],
        assignments: [
            task,
            {
                ...task,
                status: "reserved",
                assignment_id: "asg-031",
                session_id: null,
                lease_status: "unknown",
                issue_ref: "example/console#31",
                evidence: { repository: evidence.repository },
            },
            old,
        ],
        business: {
            repository: evidence.repository,
            issues: { limited: false, rows: [issue] },
            pulls: { limited: false, rows: [pull] },
        },
    };
    await page.route("**/pair/request", (r) =>
        r.fulfill({ json: { handle: "b".repeat(43), code: "12345678" } }),
    );
    await page.route("**/v1/workbench", (r) => r.fulfill({ json: snapshot }));
    await page.goto("/");
    await page.getByText("申请工作台配对").click();
    await page.getByText("读取项目").click();
    await expect(page.locator(".wbColumns")).toBeVisible();
    return { snapshot, task, pull, old };
}

for (const width of [1440, 390, 320]) {
    test("Worker 核查与交接链 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 });
        await openProject(page);
        const dialog = page.getByRole("dialog");
        await page
            .getByRole("button", { name: "成员详情 worker-east" })
            .press("Enter");
        await expect(dialog).toContainText("Active · 1");
        await expect(dialog).toContainText("Reserved · 1");
        await expect(dialog).toContainText("预留不占用租约");
        await expect(dialog).not.toContainText("asg-027");
        await page.clock.fastForward(61000);
        await expect(dialog).toContainText("设备心跳已过期");
        await expect(dialog).toContainText("租约 持有");
        await expect(
            dialog.getByRole("button", { name: /asg-028/ }),
        ).toContainText("session-042");
        await dialog.getByRole("button", { name: /asg-028/ }).press("Enter");
        await expect(dialog).toContainText("会话已停止，待 Leader 确认");
        await expect(dialog).toContainText("未见匹配的释放事件");
        await expect(dialog.getByRole("link", { name: sha })).toHaveAttribute(
            "href",
            "https://github.com/example/console/commit/" + sha,
        );
        await expect(
            dialog.getByRole("link", { name: /CI 通过/ }),
        ).toHaveAttribute(
            "href",
            "https://github.com/example/console/pull/42/checks",
        );
        await expect(dialog).toContainText("12 条测试记录");
        expect(
            await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
        ).toBe(true);
        await dialog.getByRole("button", { name: /asg-027/ }).click();
        await expect(dialog).toContainText("handoff-027");
        await expect(dialog).toContainText("接手人 · worker-east");
        await expect(dialog).toContainText("2 项剩余工作");
        await expect(dialog).not.toContainText("CI 通过");
        await dialog.getByRole("button", { name: /asg-028/ }).click();
        await expect(dialog).toContainText("原派单 · worker-west");
        await page.keyboard.press("Escape");
        await expect(dialog).toHaveCount(0);
    });
}

test("从 PR 回查交付，区分同号仓库、HEAD 变化和报告缺失", async ({ page }) => {
    const { task, pull, snapshot } = await openProject(page);
    await page.getByRole("button", { name: "Issue 与 PR" }).click();
    await page.locator("summary").filter({ hasText: "#42" }).click();
    await page.getByRole("button", { name: /asg-028/ }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("CI 通过");
    pull.head_sha = "f".repeat(40);
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("HEAD 已变化");
    await expect(dialog).not.toContainText("CI 通过");
    snapshot.business.repository = "other/console";
    pull.head_sha = sha;
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("合并状态与 CI 未知");
    await expect(dialog).not.toContainText("核对跨设备心跳");
    snapshot.business.repository = "example/console";
    Object.assign(task.evidence, { checkpoint: null, report: "incomplete" });
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("缺少完整 SHA");
    await expect(dialog.getByRole("link", { name: /PR #42/ })).toHaveCount(0);
    Object.assign(task, {
        project_id: "other-project",
        assignment_id: "private-foreign",
    });
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("同步失败");
    await expect(page.locator("body")).not.toContainText("private-foreign");
});

test("会话停止、交付与明确释放分别显示", async ({ page }) => {
    const { task } = await openProject(page);
    await page.getByRole("button", { name: "交接中心" }).click();
    await page.getByLabel("搜索记录").fill(sha.slice(0, 12));
    await page.getByRole("button", { name: "任务详情 asg-028" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("待 Leader 确认");
    Object.assign(task, { status: "in_review", lease_status: "released" });
    Object.assign(task.evidence, {
        released_by: "leader",
        released_at: "2026-12-15T08:12:20Z",
        release_id: "lease-042",
    });
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("leader 已确认 session-042");
    await expect(dialog).toContainText("已释放");
    await expect(dialog).not.toContainText("释放待核实");
});

test("只链接同仓库同任务的接手派单，评论随独立刷新撤回", async ({ page }) => {
    const { old, task, snapshot } = await openProject(page);
    Object.assign(old.evidence, {
        comment: "matched",
        comment_id: 6789,
        written_at: "2026-12-15T07:31:00Z",
    });
    await page.clock.fastForward(31000);
    await page.getByRole("button", { name: "交接中心" }).click();
    await page.getByLabel("搜索记录").fill("接手派单");
    await page.getByRole("button", { name: "任务详情 asg-027" }).press("Enter");
    const dialog = page.getByRole("dialog");
    const comment = dialog.getByRole("link", { name: /与项目报告一致/ });
    await expect(comment).toHaveAttribute(
        "href",
        "https://github.com/example/console/issues/28#issuecomment-6789",
    );
    await expect(dialog).toContainText("接手人 · worker-east");
    Object.assign(old.evidence, {
        comment: "duplicate",
        comment_id: undefined,
    });
    task.issue_ref = "other/console#28";
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("交接标记重复");
    await expect(comment).toHaveCount(0);
    await expect(dialog).not.toContainText("worker-east");
    await expect(dialog).toContainText("未找到可核实的后续派单");
    snapshot.assignments.pop();
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("已找不到此记录");
    await expect(dialog.getByRole("link")).toHaveCount(0);
});

test("同名成员切到另一项目时清除整份记录", async ({ page }) => {
    const { snapshot } = await openProject(page);
    await page.getByRole("button", { name: "成员详情 worker-east" }).click();
    snapshot.project_id = "foreign";
    snapshot.business.issues.rows[0].title = "foreign-title";
    await page.clock.fastForward(31000);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText(/worker-east|foreign/);
    await expect(page.getByRole("alert")).toContainText("项目标识已变化");
});

test("已启用控制时，Worker 和交接核查仍只读", async ({ page }) => {
    const { snapshot, task } = await openProject(page);
    Object.assign(snapshot, {
        paused: true,
        management: {
            quota: false,
            receipt: null,
            control: {
                agent: task.agent_id,
                assignment: task.assignment_id,
                session: task.session_id,
                turn: "turn1",
                ticket: "ticket1",
                paused: false,
            },
        },
    });
    await page.clock.fastForward(31000);
    const dialog = page.getByRole("dialog");
    const openTask = page.getByRole("button", { name: "任务详情 asg-028" });
    await openTask.click();
    await expect(dialog.getByText("申请暂停任务")).toBeVisible();
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "成员详情 worker-east" }).click();
    await dialog.getByRole("button", { name: /asg-028/ }).press("Enter");
    await expect(dialog).toContainText("持有");
    await expect(dialog.getByText("申请暂停任务")).toHaveCount(0);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "交接中心" }).click();
    await openTask.click();
    await expect(dialog.getByText("申请暂停任务")).toHaveCount(0);
    snapshot.business.pulls.rows.length = 0;
    await page.clock.fastForward(31000);
    await expect(dialog).toContainText("合并状态与 CI 未知");
    await expect(dialog).toContainText("持有");
});
