import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";

const report = JSON.parse(readFileSync("samples/review/example.json", "utf8"));
const first = report.items[0];
const second = { ...first, pr: 124, head: "0123456789".repeat(4) };

for (const width of [1440, 320]) {
    test("键盘复制各行完整 HEAD，失败可手选 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 });
        await page.goto("/");
        if (width === 320)
            await page.getByRole("button", { name: "切换菜单" }).click();
        await page.getByRole("button", { name: "待审 PR" }).press("Enter");
        const chooser = page.waitForEvent("filechooser");
        await page.locator(".rvTitle button").click();
        await (await chooser).setFiles({
            name: "report.json",
            mimeType: "application/json",
            buffer: Buffer.from(JSON.stringify({ ...report, items: [first, second] })),
        });
        const rows = page.locator("article");
        await expect(rows).toHaveCount(2);
        const traffic: string[] = [];
        page.on("request", (r) => traffic.push(r.url()));
        const writes: string[] = [];
        await page.exposeFunction("saveHead", (value: string) => writes.push(value));
        await page.evaluate(() => {
            Object.defineProperty(navigator, "clipboard", {
                configurable: true,
                value: { writeText: (window as any).saveHead },
            });
        });
        for (const [i, item] of [first, second].entries()) {
            const row = rows.nth(i);
            await row.getByRole("link").focus();
            await page.keyboard.press("Tab");
            await expect(row.getByRole("button", { name: "复制 HEAD（PR #" + item.pr + "）" })).toBeFocused();
            await page.keyboard.press(i ? "Space" : "Enter");
            await expect(row.locator(".rvHeadCopy span")).toHaveText("已复制完整 HEAD");
        }
        expect(writes).toEqual([first.head, second.head]);
        for (const missing of [false, true]) {
            await page.evaluate((absent) => {
                Object.defineProperty(navigator, "clipboard", {
                    configurable: true,
                    value: absent ? undefined : { writeText: async () => { throw Error(); } },
                });
            }, missing);
            const row = rows.nth(Number(missing));
            await row.getByRole("button").click();
            await expect(row.locator(".rvHeadCopy span")).toHaveText("未能复制，请手动选取上方完整 HEAD。");
            const hint = row.locator(".rvHeadCopy span");
            expect(await hint.evaluate((el) => getComputedStyle(el).position)).toBe("static");
            await row.locator("code").click();
            expect(await page.evaluate(() => getSelection()?.toString())).toBe(missing ? second.head : first.head);
            expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
        }
        expect(traffic).toEqual([]);
        if (process.env.HEAD_CAPTURE)
            await page.screenshot({ path: process.env.HEAD_CAPTURE + "/" + width + ".png", fullPage: true });
    });
}
