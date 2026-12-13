import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
const sample = JSON.parse(readFileSync("samples/progress/stale.json", "utf8"));

async function enter(page: Page, width = 1440) {
    await page.setViewportSize({ width, height: width < 680 ? 844 : 900 });
    await page.goto("/");
    if (width < 1081)
        await page.getByRole("button", { name: "切换菜单" }).click();
    await page.getByRole("button", { name: "GitHub 进度" }).press("Enter");
    await expect(page.locator(".gpImport")).toBeFocused();
}
async function upload(page: Page, value: unknown) {
    const chooser = page.waitForEvent("filechooser");
    await page.locator(".gpImport").click();
    await (
        await chooser
    ).setFiles({
        name: "进度.json",
        mimeType: "application/json",
        buffer: Buffer.from(
            typeof value === "string" ? value : JSON.stringify(value),
        ),
    });
    await expect(page.locator(".gpImport")).toBeEnabled();
}
for (const width of [1440, 390, 320]) {
    test("进度离线与标题安全 " + width, async ({ page }) => {
        await enter(page, width);
        const requests: string[] = [];
        page.on("request", (r) => requests.push(r.url()));
        const title = "<img src=x onerror=alert(1)>" + "x".repeat(200);
        await upload(page, {
            ...sample,
            issues: [{ ...sample.issues[0], title }],
        });
        await expect(page.locator("bdi").last()).toHaveText(title);
        await expect(page.locator(".gp img")).toHaveCount(0);
        await expect(page.locator(".gpOld")).toContainText("已过期");
        await expect(page.locator(".gpSha")).toContainText(
            sample.pull_requests[0].head_sha,
        );
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        await upload(page, {
            ...sample,
            issues: [],
            pull_requests: [],
            pr_count: 0,
            issue_count: 0,
        });
        await expect(page.locator("h2 span")).toHaveText(["0", "0"]);
        await upload(page, {
            ...sample,
            status: "unknown",
            observed_at: null,
            issues: null,
            pull_requests: null,
            issue_count: null,
            pr_count: null,
        });
        await expect(page.locator("h2 span")).toHaveText(["未知", "未知"]);
        expect(requests).toEqual([]);
        await page.getByText("返回模拟工作台").click();
        await expect(page.locator(".gp")).toHaveCount(0);
    });
}
test("无效文件保留上次结果", async ({ page }) => {
    await enter(page);
    await upload(page, sample);
    for (const patch of [
        { issue_count: 2 },
        { pr_count: 0 },
        { repository: "other" },
        { last_attempt_at: "2020-01-01T00:00:00Z" },
        { observed_at: "2099-01-01T00:00:00Z" },
        { issues: [{ ...sample.issues[0], number: 102 }] },
        { pull_requests: [{ ...sample.pull_requests[0], head_sha: "abc" }] },
        null,
    ]) {
        await upload(page, patch ? { ...sample, ...patch } : "{");
        await expect(page.getByRole("alert")).toContainText("仍显示");
        await expect(page.locator(".gpSha")).toContainText(
            sample.pull_requests[0].head_sha,
        );
        await upload(page, sample);
        await expect(page.getByRole("alert")).toHaveCount(0);
    }
});
test("五分钟后过期，重新导入仍过期", async ({ page }) => {
    await page.clock.install({ time: new Date(sample.observed_at) });
    await enter(page);
    const fresh = {
        ...sample,
        complete: true,
        last_attempt_at: sample.observed_at,
        status: "fresh",
        stale: false,
        error_code: null,
    };
    await upload(page, fresh);
    await expect(page.locator(".gpNew")).toBeVisible();
    await page.clock.fastForward(300000);
    await expect(page.locator(".gpOld")).toBeVisible();
    await upload(page, fresh);
    await expect(page.locator(".gpOld")).toBeVisible();
});
const path = process.env.PROGRESS_FILE;
if (path)
    for (const width of [1440, 390]) {
        test("公开快照核验 " + width, async ({ page }) => {
            const data = JSON.parse(readFileSync(path, "utf8"));
            await enter(page, width);
            await page.locator("input[type=file]").setInputFiles(path);
            await expect(page.locator("h2 span")).toHaveText([
                String(data.pr_count),
                String(data.issue_count),
            ]);
            const items = [...data.pull_requests, ...data.issues];
            await expect(page.locator(".gpNumber")).toHaveText(
                items.map((x) => "#" + x.number),
            );
            await expect(page.locator("bdi")).toHaveText(
                items.map((x) => x.title),
            );
            await expect(page.locator(".gpSha code")).toHaveText(
                items.filter((x) => x.head_sha).map((x) => x.head_sha),
            );
            expect(
                await page.evaluate(() => document.documentElement.scrollWidth),
            ).toBe(width);
            await page.screenshot({
                path: "../docs/progress-view/" + width + ".png",
            });
        });
    }
