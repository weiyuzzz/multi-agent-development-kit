import {
    chromium,
    expect,
} from "../../web/node_modules/@playwright/test/index.mjs";
import { createInterface } from "node:readline";
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
async function read() {
    return (await lines.next()).value;
}
const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
});
try {
    const page = await browser.newPage();
    const click = (name) =>
        page.getByRole("button", { name, exact: true }).click();
    console.log("ready");
    await page.goto("http://127.0.0.1:" + (await read()));
    await click("GitHub 进度");
    await expect(page.locator(".gpPair")).toBeVisible();
    console.log("loaded");
    for (let round = 1; round <= 2; round++) {
        const observed = await read();
        await click("申请配对");
        await expect(page.locator(".gpPair b")).toBeVisible();
        console.log(await page.locator(".gpPair b").innerText());
        if ((await read()) !== "confirmed") throw Error();
        const response = page.waitForResponse((r) =>
            r.url().endsWith("/v1/projects/madk/progress"),
        );
        await click("配对刷新");
        const snapshot = await (await response).json();
        expect(snapshot.observed_at).toBe(observed);
        await expect(page.locator(".gpMeta")).toContainText(
            observed.slice(0, 19).replace("T", " "),
        );
        await expect(page.locator("h2 span")).toHaveText([
            String(snapshot.pr_count),
            String(snapshot.issue_count),
        ]);
        await click("退出配对");
        await expect(page.locator(".gpPair")).toContainText("已退出");
        console.log("ok");
    }
} finally {
    await browser.close();
    process.stdin.destroy();
}
