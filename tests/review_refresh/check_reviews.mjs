// Run only in a private terminal. The page is the sole owner of session handles.
import {
    chromium,
    expect,
} from "../../web/node_modules/@playwright/test/index.mjs";
import { createInterface } from "node:readline/promises";
import { readFileSync } from "node:fs";
import { join } from "node:path";
const [port, folder, mode] = process.argv.slice(2);
const origin = "http://127.0.0.1:" + Number(port);
const terminal = createInterface({
    input: process.stdin,
    output: process.stdout,
});
const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
});
try {
    const page = await browser.newPage();
    const click = (name) =>
        page.getByRole("button", { name, exact: true }).click();
    await page.goto(origin);
    await click("待审 PR");
    const report = join(
        folder,
        readFileSync(join(folder, "CURRENT"), "utf8").trim(),
        "report.json",
    );
    const data = JSON.parse(readFileSync(report, "utf8"));
    await page.locator("input[type=file]").setInputFiles(report);
    await expect(page.locator(".rvSource")).toContainText("本地文件");
    await click("申请待审配对");
    await expect(page.locator(".rvPair b")).toBeVisible();
    await terminal.question(
        "核对码 " +
            (await page.locator(".rvPair b").innerText()) +
            "，请用 " +
            (mode === "denied" ? "confirm" : "confirm-reviews") +
            " 确认后回车 ",
    );
    async function refresh(status) {
        const request = page.waitForResponse(
            origin + "/v1/projects/madk/reviews",
        );
        await click("刷新待审报告");
        const response = await request;
        expect(response.status()).toBe(status);
        if (status === 200) expect(await response.json()).toEqual(data);
        await expect(page.locator(".rvTitle button")).toBeEnabled();
    }
    if (mode === "denied" || mode === "stale") {
        await refresh(mode === "denied" ? 403 : 503);
        await expect(page.getByRole("alert")).toContainText(
            mode === "denied" ? "403" : "503",
        );
        await expect(page.locator(".rvSource")).toContainText("本地文件");
        console.log("Denied / unavailable, file preserved");
    } else {
        for (const width of [1440, 390, 320]) {
            await page.setViewportSize({
                width,
                height: width === 1440 ? 900 : 844,
            });
            await refresh(200);
            await expect(page.locator(".rvSource")).toContainText("本机服务");
            await expect(page.locator("article")).toHaveCount(
                data.items.length,
            );
            await expect(page.locator("article code")).toHaveText(
                data.items.map((row) => row.head),
            );
            expect(
                await page.evaluate(() => document.documentElement.scrollWidth),
            ).toBe(width);
            if (mode === "capture")
                await page.screenshot({
                    path: "docs/review-view/refresh-" + width + ".png",
                });
        }
        await terminal.question("三次读取一致，终端 revoke 后回车 ");
        await refresh(403);
        await expect(page.getByRole("alert")).toContainText("403");
        await expect(page.locator(".rvSource")).toContainText("本机服务");
        console.log("Revoked 403, report preserved");
    }
} finally {
    terminal.close();
    await browser.close();
}
