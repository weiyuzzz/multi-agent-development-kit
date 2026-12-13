import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { createServer, type ViteDevServer } from "vite";

const sample = JSON.parse(readFileSync("samples/review/example.json", "utf8"));
const endpoint = "/v1/projects/madk/reviews";
let server: ViteDevServer;
let origin: string;
test.beforeAll(async () => {
    server = await createServer({
        server: { host: "127.0.0.1", port: 5203, hmr: false },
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
    await page.getByRole("button", { name: "待审 PR" }).click();
}

for (const width of [1440, 390, 320]) {
    test("待审刷新、切换与撤销 " + width, async ({ page }) => {
        await enter(page, width);
        const button = (name: string) =>
            page.getByRole("button", { name, exact: true });
        const secret = "q".repeat(43);
        let valid = true,
            reads = 0,
            logouts = 0;
        let state = "fresh";
        let data = { ...sample, observed_at: new Date().toISOString() };
        await page.route(origin + "/pair/*", async (r) => {
            const req = r.request(),
                logout = req.url().endsWith("logout");
            if (logout) logouts++;
            valid &&=
                req.method() === "POST" &&
                !req.postData() &&
                (await req.headerValue("x-madk-session")) ===
                    (logout ? secret : null);
            await r.fulfill({
                json: logout
                    ? { ok: true }
                    : { handle: secret, code: "00123456" },
            });
        });
        await page.route(origin + endpoint, async (r) => {
            reads++;
            const req = r.request();
            valid &&=
                req.method() === "GET" &&
                req.url() === origin + endpoint &&
                (await req.headerValue("x-madk-session")) === secret &&
                !(await req.headerValue("authorization")) &&
                !(await req.headerValue("cookie"));
            await r.fulfill({
                status:
                    state === "denied" ? 403 : state === "fresh" ? 200 : 503,
                headers: {
                    "X-MADK-Review-Status": state,
                    "X-MADK-Review-Max-Age": "300",
                },
                json: data,
            });
        });
        const upload = () =>
            page
                .locator("input[type=file]")
                .setInputFiles("samples/review/example.json");
        await upload();
        await expect(page.locator(".rvSource")).toContainText("本地文件");
        expect(reads).toBe(0);
        await button("申请待审配对").click();
        await expect(page.locator(".rvPair")).toContainText("confirm-reviews");
        expect((await page.content()).includes(secret)).toBe(false);
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        const refresh = button("刷新待审报告");
        await refresh.evaluate((b: HTMLButtonElement) => {
            b.click();
            b.click();
        });
        await expect(page.locator(".rvSource")).toContainText("本机服务");
        expect(reads).toBe(1);
        await expect(page.locator(".rvPair b")).toHaveCount(0);
        for (const [result, message] of [
            ["stale", "已过期"],
            ["unknown", "不可用"],
            ["denied", "403"],
        ]) {
            state = result;
            await refresh.click();
            await expect(page.getByRole("alert")).toContainText(message);
            await expect(page.locator(".rvSource")).toContainText("本机服务");
            await expect(page.locator("code")).toHaveText(sample.items[0].head);
        }
        await upload();
        await expect(page.locator(".rvSource")).toContainText("本地文件");
        await button("申请待审配对").click();
        state = "fresh";
        data = sample;
        await refresh.click();
        await expect(page.getByRole("alert")).toContainText("已过期");
        await expect(page.locator(".rvSource")).toContainText("本地文件");
        data = { ...sample, observed_at: new Date().toISOString(), items: [] };
        await refresh.click();
        await expect(page.getByText("本次报告没有 PR 记录。")).toBeVisible();
        await button("退出配对").click();
        await expect(page.locator(".rvPair")).toContainText("已退出");
        await button("申请待审配对").click();
        await expect(refresh).toBeVisible();
        await button("返回模拟工作台").click();
        await expect.poll(() => logouts).toBe(2);
        expect(valid).toBe(true);
    });
}
test("离线读取不请求授权或报告", async ({ page }) => {
    await enter(page);
    const calls: string[] = [];
    page.on("request", (r) => calls.push(r.method()));
    await page
        .locator("input[type=file]")
        .setInputFiles("samples/review/example.json");
    await expect(page.locator(".rvSource")).toContainText("本地文件");
    expect(calls).toEqual([]);
});

test("观测满五分钟自动转历史，失败保留文件，拒绝跳转", async ({ page }) => {
    await page.clock.install({ time: new Date("2026-12-01T10:00:00Z") });
    await enter(page);
    const report = { ...sample, observed_at: "2026-12-01T10:00:00Z" };
    await page
        .locator("input[type=file]")
        .setInputFiles({
            name: "report.json",
            mimeType: "application/json",
            buffer: Buffer.from(JSON.stringify(report)),
        });
    await expect(page.locator(".rvMeta")).toContainText("10:00:00 UTC");
    await expect(page.locator(".rvMeta")).not.toContainText("历史报告");
    await page.clock.fastForward(300000);
    await expect(page.locator(".rvMeta")).toContainText("历史报告");
    let forwarded = false;
    await page.route(origin + "/pair/request", (r) =>
        r.fulfill({ json: { code: "12345678", handle: "r".repeat(43) } }),
    );
    await page.route(origin + endpoint, (r) =>
        r.fulfill({
            status: 302,
            headers: { location: "https://invalid.example/" },
        }),
    );
    await page.route("https://invalid.example/**", (r) => {
        forwarded = true;
        return r.abort();
    });
    await page.getByText("申请待审配对", { exact: true }).click();
    await page.getByText("刷新待审报告", { exact: true }).click();
    await expect(page.getByRole("alert")).toContainText("刷新失败");
    await expect(page.locator(".rvSource")).toContainText("本地文件");
    expect(forwarded).toBe(false);
});
