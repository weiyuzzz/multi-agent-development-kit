// Interactive acceptance against a separate, private web_read_api terminal.
import {
    chromium,
    expect,
} from "../../web/node_modules/@playwright/test/index.mjs";
import { createInterface } from "node:readline/promises";
const port = Number(process.argv[2]);
const origin = "http://127.0.0.1:" + port;
const terminal = createInterface({
    input: process.stdin,
    output: process.stdout,
});
const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
});
try {
    const page = await browser.newPage();
    await page.goto(origin);
    const click = (name) =>
        page.getByRole("button", { name, exact: true }).click();
    await click("GitHub 进度");
    await click("申请配对");
    if (process.argv[3] === "disabled") {
        await expect(page.locator(".gpPair")).toContainText("未启用");
        console.log("disabled OK");
    } else {
        await expect(page.locator(".gpPair b")).toBeVisible();
        await terminal.question(
            "核对码 " +
                (await page.locator(".gpPair b").innerText()) +
                "，终端确认后回车 ",
        );
        for (const width of [1440, 390, 320]) {
            await page.setViewportSize({ width, height: 844 });
            await click("配对刷新");
            await expect(page.locator(".gpSource")).toContainText("本机缓存");
            await expect(page.locator(".gpImport")).toBeEnabled();
            await expect(page.getByRole("alert")).toHaveCount(0);
            if (width !== 1440)
                await expect(page.locator(".gpDiff")).toContainText(
                    "观测时间相同",
                );
            expect(
                await page.evaluate(() => document.documentElement.scrollWidth),
            ).toBe(width);
            await page.screenshot({
                path: "docs/progress-view/pair-" + width + ".png",
            });
        }
        await terminal.question("三次刷新通过，终端撤销或到期后回车 ");
        await click("配对刷新");
        await expect(page.getByRole("alert")).toContainText("403");
        await expect(page.locator(".gpSource")).toContainText("本机缓存");
        console.log("403 retained");
    }
} finally {
    terminal.close();
    await browser.close();
}
