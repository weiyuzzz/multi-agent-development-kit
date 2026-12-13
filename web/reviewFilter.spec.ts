import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { createServer, type ViteDevServer } from "vite";

const sample = JSON.parse(readFileSync("samples/review/example.json", "utf8"));
let server: ViteDevServer;
test.beforeAll(async () => {
    server = await createServer({
        server: { host: "127.0.0.1", port: 5210, hmr: false },
        logLevel: "error",
    });
    await server.listen();
});
test.afterAll(async () => { await server?.close(); });

for (const width of [1440, 320]) {
    test("精确筛选、清除与刷新后复制 " + width, async ({ page }) => {
        const origin = server.resolvedUrls!.local[0];
        await page.setViewportSize({ width, height: 900 });
        await page.goto(origin);
        if (width === 320)
            await page.getByRole("button", { name: "切换菜单" }).click();
        const button = (name: string) => page.getByRole("button", { name, exact: true });
        await button("待审 PR").click();
        const item = sample.items[0];
        const small = { ...item, pr: 12, head: "a".repeat(40) };
        const updated = "c".repeat(40);
        const data = { ...sample, items: [item, small] };
        await page.locator("input[type=file]").setInputFiles({
            name: "report.json",
            mimeType: "application/json",
            buffer: Buffer.from(JSON.stringify(data)),
        });
        const input = page.getByLabel("PR 编号", { exact: true });
        const count = page.locator(".rvFilter span");
        const links = page.locator("article a");
        await expect(count).toHaveText("匹配 2 条");
        const requests: string[] = [];
        page.on("request", (req) => requests.push(req.url()));
        const fit = async () => expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        await input.fill("12");
        await expect(links).toHaveText(["PR #12"]);
        await expect(count).toHaveText("匹配 1 条");
        await input.fill("#123");
        await expect(links).toHaveText(["PR #123"]);
        await input.fill("#1");
        await expect(links).toHaveCount(0);
        await expect(count).toContainText("匹配 0 条");
        await fit();
        if (process.env.FILTER_CAPTURE)
            await page.screenshot({
                path: process.env.FILTER_CAPTURE + "/empty-" + width + ".png",
                fullPage: true,
            });
        await button("清除筛选").click();
        await expect(input).toBeFocused();
        await expect(links).toHaveCount(2);
        await input.fill("12x");
        await expect(links).toHaveCount(0);
        await input.press("Escape");
        await expect(input).toHaveValue("");
        await input.fill("#12");
        await expect(links).toHaveText(["PR #12"]);
        expect(requests).toEqual([]);
        if (process.env.FILTER_CAPTURE)
            await page.screenshot({
                path: process.env.FILTER_CAPTURE + "/filter-" + width + ".png",
                fullPage: true,
            });

        await page.route(origin + "pair/*", (r) =>
            r.fulfill({ json: { handle: "x".repeat(43), code: "12345678" } }),
        );
        await page.route(origin + "v1/projects/madk/reviews", (r) =>
            r.fulfill({
                headers: {
                    "X-MADK-Review-Status": "fresh",
                    "X-MADK-Review-Max-Age": "300",
                },
                json: {
                    ...data,
                    observed_at: new Date().toISOString(),
                    items: [{ ...small, head: updated }, item],
                },
            }),
        );
        await button("申请待审配对").click();
        await expect(page.locator(".rvPair")).toContainText("confirm-reviews");
        await button("刷新待审报告").click();
        await expect(page.locator("article code")).toHaveText([updated]);
        await expect(input).toHaveValue("#12");
        await expect(count).toHaveText("匹配 1 条");
        await fit();
        const writes: string[] = [];
        await page.exposeFunction("recordHead", (value: string) => writes.push(value));
        await page.evaluate(() => Object.defineProperty(navigator, "clipboard", {
            value: { writeText: (window as any).recordHead },
        }));
        await button("复制 HEAD（PR #12）").click();
        await expect.poll(() => writes).toEqual([updated]);
        await button("清除筛选").click();
        await expect(links).toHaveCount(2);
        expect(requests).toHaveLength(2);
    });
}
