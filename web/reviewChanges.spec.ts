import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { createServer, type ViteDevServer } from "vite";

const sample = JSON.parse(readFileSync("samples/review/example.json", "utf8"));
const items = ["new", "updated", "status_changed", "duplicate"].map(
    (change, i) => ({
        ...sample.items[0],
        pr: 12 + i,
        head: String(i + 1).repeat(40),
        change,
    }),
);
let server: ViteDevServer;
test.beforeAll(async () => {
    server = await createServer({
        server: { host: "127.0.0.1", port: 5211, hmr: false },
        logLevel: "error",
    });
    await server.listen();
});
test.afterAll(async () => {
    await server?.close();
});

for (const width of [1440, 320]) {
    test("新增和 HEAD 变动与编号求交，保留刷新证据 " + width, async ({ page }) => {
        const origin = server.resolvedUrls!.local[0];
        await page.setViewportSize({ width, height: 900 });
        await page.goto(origin);
        const button = (name: string) =>
            page.getByRole("button", { name, exact: true });
        if (width === 320) await button("切换菜单").click();
        await button("待审 PR").click();
        await page.locator("input[type=file]").setInputFiles({
            name: "report.json",
            mimeType: "application/json",
            buffer: Buffer.from(JSON.stringify({ ...sample, items })),
        });
        const input = page.getByLabel("PR 编号", { exact: true });
        const toggle = page.getByRole("checkbox", { name: "只看新增或 HEAD 变动" });
        const clear = button("清除筛选");
        const links = page.locator("article a");
        const count = page.locator(".rvFilter span");
        const checkLayout = async (state: string) => {
            expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
            if (process.env.CHANGES_CAPTURE)
                await page.screenshot({
                    path: process.env.CHANGES_CAPTURE + "/" + state + "-" + width + ".png",
                    fullPage: true,
                });
        };
        await expect(links).toHaveCount(4);
        const requests: string[] = [];
        page.on("request", (request) => requests.push(request.url()));
        await input.focus();
        await page.keyboard.press("Tab");
        await expect(toggle).toBeFocused();
        const box = await toggle.boundingBox();
        expect(box?.width).toBe(18);
        expect(box?.height).toBe(18);
        expect((await page.locator(".rvChanges").boundingBox())?.height).toBeGreaterThanOrEqual(44);
        await page.keyboard.press("Space");
        await expect(links).toHaveText(["PR #12", "PR #13"]);
        await expect(count).toHaveText("匹配 2 条");
        await expect(page.locator(".rvMeta")).toContainText("历史报告");
        await expect(page.locator(".rvSource")).toContainText("本地文件");
        await checkLayout("changes");
        await input.fill("#13");
        await expect(links).toHaveText(["PR #13"]);
        await input.fill("14");
        await expect(links).toHaveCount(0);
        await expect(count).toContainText("匹配 0 条");
        await clear.press("Enter");
        await expect(toggle).not.toBeChecked();
        await expect(input).toHaveValue("");
        await expect(links).toHaveCount(4);
        await toggle.check();
        await input.fill("#12");
        await expect(links).toHaveText(["PR #12"]);
        expect(requests).toEqual([]);

        await page.route(origin + "pair/*", (route) =>
            route.fulfill({ json: { handle: "z".repeat(43), code: "12345678" } }),
        );
        let reads = 0;
        await page.route(origin + "v1/projects/madk/reviews", (route) => {
            if (++reads > 1) return route.fulfill({ status: 503 });
            return route.fulfill({
                headers: {
                    "X-MADK-Review-Status": "fresh",
                    "X-MADK-Review-Max-Age": "300",
                },
                json: {
                    ...sample,
                    observed_at: new Date().toISOString(),
                    items: [{ ...items[0], change: "duplicate" }, items[1]],
                },
            });
        });
        await button("申请待审配对").click();
        await expect(page.locator(".rvPair")).toContainText("confirm-reviews");
        const refresh = button("刷新待审报告");
        await refresh.click();
        await expect(page.locator(".rvSource")).toContainText("本机服务");
        await expect(input).toHaveValue("#12");
        await expect(toggle).toBeChecked();
        await expect(count).toContainText("匹配 0 条");
        await expect(links).toHaveCount(0);
        await refresh.click();
        const alert = page.getByRole("alert");
        await expect(alert).toContainText("历史参考");
        await expect(page.locator(".rvSource")).toContainText("本机服务");
        await checkLayout("changes-empty");
        await input.fill("");
        await expect(links).toHaveText(["PR #13"]);
        await clear.click();
        await expect(links).toHaveCount(2);
        await expect(alert).toContainText("历史参考");
        await expect(page.locator(".rvSource")).toContainText("本机服务");
        expect(reads).toBe(2);
        expect(requests).toHaveLength(3);
    });
}
