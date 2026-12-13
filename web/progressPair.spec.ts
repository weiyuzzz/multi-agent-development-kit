import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { createServer, type ViteDevServer } from "vite";

const sample = JSON.parse(readFileSync("samples/progress/stale.json", "utf8"));
const endpoint = "/v1/projects/madk/progress";
let server: ViteDevServer;
let origin: string;
test.beforeAll(async () => {
    server = await createServer({
        server: { host: "127.0.0.1", port: 5201, hmr: false },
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

for (const width of [1440, 390, 320]) {
    test("配对读取和退出 " + width, async ({ page }) => {
        await enter(page, width);
        const click = (name: string) =>
            page.getByRole("button", { name, exact: true }).click();
        const calls: string[] = [];
        let valid = true;
        let denied = false;
        const secret = "t".repeat(43);
        await page.route(origin + "/pair/*", async (route) => {
            const req = route.request(),
                path = new URL(req.url()).pathname;
            calls.push(path);
            const logout = path.endsWith("logout");
            valid &&=
                req.method() === "POST" &&
                !req.postData() &&
                !(await req.headerValue("authorization")) &&
                (await req.headerValue("x-madk-session")) ===
                    (logout ? secret : null);
            await route.fulfill({
                json: logout
                    ? { ok: true }
                    : { code: "00123456", handle: secret },
            });
        });
        await page.route(origin + endpoint, async (route) => {
            const req = route.request();
            calls.push("read");
            valid &&=
                req.method() === "GET" &&
                !(await req.headerValue("authorization")) &&
                (await req.headerValue("x-madk-session")) === secret;
            await route.fulfill({ status: denied ? 403 : 200, json: sample });
        });
        await click("申请配对");
        await expect(page.locator(".gpPair b")).toHaveText("00123456");
        expect((await page.content()).includes(secret)).toBe(false);
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        await expect(
            page.getByRole("button", { name: "从本机刷新" }),
        ).toBeDisabled();
        await click("配对刷新");
        await expect(page.locator(".gpSource")).toContainText("本机缓存");
        await page.getByRole("searchbox").fill("#101");
        await click("配对刷新");
        await expect(page.locator(".gpNumber")).toHaveText("#101");
        await click("退出配对");
        await expect(page.locator(".gpPair")).toContainText("已退出");
        expect(calls).toEqual([
            "/pair/request",
            "read",
            "read",
            "/pair/logout",
        ]);
        await click("从本机刷新");
        await click("取消");
        await click("申请配对");
        denied = true;
        await click("配对刷新");
        await expect(page.getByRole("alert")).toContainText("403");
        await expect(page.locator(".gpSource")).toContainText("本机缓存");
        await page
            .locator("input[type=file]")
            .setInputFiles("samples/progress/stale.json");
        await expect(page.locator(".gpSource")).toContainText("本地文件");
        await click("申请配对");
        await expect(page.locator(".gpPair b")).toBeVisible();
        await click("返回模拟工作台");
        await expect.poll(() => calls.at(-1)).toBe("/pair/logout");
        await openView(page, width);
        await expect(page.getByText("申请配对", { exact: true })).toBeVisible();
        expect(valid).toBe(true);
    });
}
test("未启用及拒绝均不降级", async ({ page }) => {
    await enter(page);
    let status = 405;
    await page.route(origin + "/pair/request", (route) =>
        route.fulfill({ status }),
    );
    for (const text of ["未启用", "被拒绝"]) {
        await page.getByText("申请配对", { exact: true }).click();
        await expect(page.locator(".gpPair")).toContainText(text);
        await expect(page.locator("#gpPassword")).toHaveCount(0);
        status = 403;
    }
});
