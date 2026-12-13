import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { createServer, type ViteDevServer } from "vite";

const sample = JSON.parse(readFileSync("samples/progress/stale.json", "utf8"));
const endpoint = "/v1/projects/madk/progress";
let server: ViteDevServer;
let origin: string;
test.beforeAll(async () => {
    server = await createServer({
        server: { host: "127.0.0.1", port: 0, hmr: false },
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
for (const width of [1440, 390, 320]) {
    test("同源缓存与失败保留 " + width, async ({ page }) => {
        await enter(page, width);
        let calls = 0;
        let valid = true;
        let reply: any = sample;
        let status = 200;
        await page.route("**/v1/**", async (route) => {
            calls++;
            const r = route.request();
            valid &&=
                r.url() === origin + endpoint &&
                r.method() === "GET" &&
                (await r.headerValue("authorization")) ===
                    "Bearer " + "x".repeat(43) &&
                !(await r.headerValue("cookie"));
            if (!status) return route.abort();
            await route.fulfill({ status, json: reply });
        });
        await page
            .context()
            .addCookies([{ url: origin, name: "demo", value: "cookie" }]);
        await page
            .locator("input[type=file]")
            .setInputFiles("samples/progress/stale.json");
        await expect(page.locator(".gpSource")).toContainText("本地文件");
        expect(calls).toBe(0);
        await submit(page);
        await expect(page.locator(".gpSource")).toContainText("本机缓存");
        await expect(page.locator(".gpOld")).toContainText("已过期");
        await page.getByText("从本机刷新", { exact: true }).click();
        await expect(page.getByLabel("临时演示授权")).toBeFocused();
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        if (process.env.PROGRESS_CAPTURE && width !== 320)
            await page.screenshot({
                path: "../docs/progress-view/refresh-" + width + ".png",
            });
        await page.getByText("取消", { exact: true }).click();
        for (status of [403, 0, 200]) {
            reply = { ...sample, pr_count: 99 };
            await submit(page);
            await expect(page.getByRole("alert")).toContainText(
                status === 403 ? "403" : "刷新失败",
            );
            await expect(page.getByRole("alert")).toContainText("仍显示");
            await expect(page.locator(".gpSha")).toContainText(
                sample.pull_requests[0].head_sha,
            );
        }
        reply = {
            ...sample,
            status: "unknown",
            observed_at: null,
            issues: null,
            pull_requests: null,
            issue_count: null,
            pr_count: null,
        };
        await submit(page);
        await expect(page.locator("h2 span")).toHaveText(["未知", "未知"]);
        reply = {
            ...sample,
            status: "fresh",
            complete: true,
            stale: false,
            error_code: null,
            observed_at: new Date().toISOString(),
            last_attempt_at: sample.observed_at,
            issues: [],
            pull_requests: [],
            issue_count: 0,
            pr_count: 0,
        };
        await submit(page);
        await expect(page.locator("h2 span")).toHaveText(["0", "0"]);
        await expect(page.locator(".gpNew")).toBeVisible();
        await page
            .locator("input[type=file]")
            .setInputFiles("samples/progress/stale.json");
        await expect(page.locator(".gpSource")).toContainText("本地文件");
        expect(valid).toBe(true);
        expect(calls).toBe(6);
    });
}
test("单次提交，返回取消在途刷新", async ({ page }) => {
    await enter(page);
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    let count = 0;
    await page.route(origin + endpoint, async (route) => {
        count++;
        await gate;
        await route.fulfill({ json: sample });
    });
    await page.getByText("从本机刷新", { exact: true }).click();
    await page.getByLabel("临时演示授权").fill("x".repeat(43));
    await page.getByText("确认刷新").evaluate((b: HTMLButtonElement) => {
        b.click();
        b.click();
    });
    await expect.poll(() => count).toBe(1);
    await expect(page.locator(".gpImport")).toBeDisabled();
    await expect(page.getByText("从本机刷新", { exact: true })).toBeDisabled();
    await page.getByText("返回模拟工作台").click();
    await openView(page, 1440);
    release();
    await expect(page.locator(".gpIntro")).toBeVisible();
    await page.getByText("从本机刷新", { exact: true }).click();
    await expect(page.getByLabel("临时演示授权")).toHaveValue("");
    expect(count).toBe(1);
});
test("不转发重定向", async ({ page }) => {
    await enter(page);
    let forwarded = false;
    await page.route("https://invalid.example/**", (route) => {
        forwarded = true;
        return route.abort();
    });
    await page.route(origin + endpoint, (route) =>
        route.fulfill({
            status: 302,
            headers: { location: "https://invalid.example/" },
        }),
    );
    await submit(page);
    await expect(page.getByRole("alert")).toContainText("刷新失败");
    expect(forwarded).toBe(false);
});
test("localhost 禁用本机授权", async ({ page }) => {
    await page.goto("/");
    await openView(page, 1440);
    await expect(page.getByText("从本机刷新", { exact: true })).toBeDisabled();
});
