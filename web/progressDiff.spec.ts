import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { createServer, type ViteDevServer } from "vite";

const sample = JSON.parse(readFileSync("samples/progress/stale.json", "utf8"));
const endpoint = "/v1/projects/madk/progress";
let server: ViteDevServer;
let origin: string;
test.beforeAll(async () => {
    server = await createServer({
        server: { host: "127.0.0.1", port: 5198, hmr: false },
        logLevel: "error",
    });
    await server.listen();
    origin = server.resolvedUrls!.local[0].replace(/\/$/, "");
});
test.afterAll(async () => {
    await server?.close();
});
async function enter(page: Page, width = 1440) {
    await page.setViewportSize({ width, height: width === 1440 ? 900 : 844 });
    await page.goto(origin);
    await openView(page, width);
}
async function openView(page: Page, width: number) {
    if (width < 1081)
        await page.getByRole("button", { name: "切换菜单" }).click();
    await page.getByRole("button", { name: "GitHub 进度" }).click();
}
async function submit(page: Page) {
    await page.getByText("从本机刷新", { exact: true }).click();
    const input = page.getByLabel("临时演示授权");
    await expect(input).toHaveValue("");
    await input.fill("x".repeat(43));
    await page.getByText("确认刷新").click();
    await expect(input).toHaveCount(0);
}
async function upload(page: Page, data: unknown) {
    await page.locator("input[type=file]").setInputFiles({
        name: "public.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(data)),
    });
    await expect(page.locator(".gpSource")).toContainText("本地文件");
}

function snap(seconds: number) {
    const at = new Date(Date.now() - seconds * 1000).toISOString();
    return {
        ...sample,
        status: "fresh",
        complete: true,
        stale: false,
        error_code: null,
        observed_at: at,
        last_attempt_at: at,
    };
}
const first = snap(90);
const second = {
    ...snap(50),
    issues: [{ ...sample.issues[0], number: 201, title: "新增任务" }],
    pull_requests: [
        {
            ...sample.pull_requests[0],
            title: "更新标题",
            head_sha: "b".repeat(40),
        },
    ],
};
for (const width of [1440, 390, 320]) {
    test("四类变化与离线搜索 " + width, async ({ page }) => {
        await enter(page, width);
        const requests: string[] = [];
        page.on("request", (r) => requests.push(r.url()));
        await upload(page, first);
        await expect(page.locator(".gpDiff")).toContainText("首次读取");
        await upload(page, second);
        await expect(page.locator(".gpTotals b")).toHaveText([
            "1",
            "1",
            "1",
            "1",
        ]);
        await page.locator("summary").last().press("Enter");
        await expect(page.locator(".gpEntry").last()).toContainText(
            "b".repeat(40),
        );
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        if (process.env.DIFF_CAPTURE)
            await page.screenshot({
                path: "../docs/progress-view/diff-" + width + ".png",
                fullPage: true,
            });
        await page.getByRole("searchbox").fill("新增任务");
        await expect(page.locator(".gpNumber")).toHaveText("#201");
        await upload(page, second);
        await expect(page.locator(".gpDiff")).toContainText("观测时间相同");
        await upload(page, { ...second, observed_at: snap(20).observed_at });
        await expect(page.locator(".gpDiff")).toContainText("未发现变化");
        expect(requests).toEqual([]);
    });
}
test("异常或过期快照不改基准，空列表可作基准", async ({ page }) => {
    await enter(page);
    await upload(page, first);
    await upload(page, { ...sample, issue_count: 2 });
    await expect(page.getByRole("alert")).toBeVisible();
    await upload(page, {
        ...sample,
        status: "unknown",
        observed_at: null,
        issues: null,
        pull_requests: null,
        issue_count: null,
        pr_count: null,
    });
    await expect(page.locator(".gpDiff")).toContainText("未更新基准");
    await upload(page, {
        ...second,
        stale: true,
        status: "stale",
        complete: false,
        error_code: "busy",
        last_attempt_at: snap(10).observed_at,
    });
    await expect(page.locator(".gpDiff")).toContainText("未更新基准");
    await upload(page, { ...second, stale: true, status: "stale" });
    await expect(page.locator(".gpDiff")).toContainText("未更新基准");
    await upload(page, snap(400));
    await expect(page.locator(".gpDiff")).toContainText("已过期");
    await upload(page, snap(120));
    await expect(page.locator(".gpDiff")).toContainText("倒退");
    await upload(page, second);
    await expect(page.locator(".gpTotals b")).toHaveText(["1", "1", "1", "1"]);
    await upload(page, {
        ...snap(30),
        issues: [],
        pull_requests: [],
        issue_count: 0,
        pr_count: 0,
    });
    await expect(page.locator(".gpTotals b")).toHaveText(["0", "2", "0", "0"]);
    await upload(page, snap(10));
    await expect(page.locator(".gpTotals b")).toHaveText(["2", "0", "0", "0"]);
});
test("分来源基准、重复刷新、403 恢复", async ({ page }) => {
    await enter(page);
    await upload(page, first);
    let data = first,
        status = 200;
    await page.route(origin + endpoint, (r) =>
        r.fulfill({ json: data, status }),
    );
    await submit(page);
    await expect(page.locator(".gpDiff")).toContainText("首次读取");
    await submit(page);
    await expect(page.locator(".gpDiff")).toContainText("观测时间相同");
    status = 403;
    await submit(page);
    await expect(page.getByRole("alert")).toContainText("403");
    status = 200;
    data = second;
    await submit(page);
    await expect(page.locator(".gpTotals b")).toHaveText(["1", "1", "1", "1"]);
    await upload(page, second);
    await expect(page.locator(".gpTotals b")).toHaveText(["1", "1", "1", "1"]);
});
const a = process.env.DIFF_FIRST,
    b = process.env.DIFF_SECOND;
if (a && b)
    test("公开快照对照", async ({ page }) => {
        await enter(page);
        const older = JSON.parse(readFileSync(a, "utf8")),
            newer = JSON.parse(readFileSync(b, "utf8"));
        await upload(page, older);
        await expect(page.locator(".gpDiff")).toContainText("首次读取");
        await upload(page, newer);
        await expect(page.locator(".gpDiff")).toContainText(older.observed_at);
        const rows = (snapshot: typeof older) => [
            ...snapshot.issues,
            ...snapshot.pull_requests,
        ];
        const before = rows(older),
            after = rows(newer);
        const counts = [
            after.filter((x) => !before.some((y) => y.number === x.number))
                .length,
            before.filter((x) => !after.some((y) => y.number === x.number))
                .length,
            ...["title", "head_sha"].map(
                (key) =>
                    after.filter((x) =>
                        before.some(
                            (y) => y.number === x.number && y[key] !== x[key],
                        ),
                    ).length,
            ),
        ];
        await expect(page.locator(".gpTotals b")).toHaveText(
            counts.map(String),
        );
        console.log("Public diff counts", counts);
    });
