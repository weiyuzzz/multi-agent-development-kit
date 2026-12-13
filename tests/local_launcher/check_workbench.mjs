import {createInterface} from "node:readline";
import {chromium, expect} from "../../web/node_modules/@playwright/test/index.mjs";

const lines = createInterface({input:process.stdin})[Symbol.asyncIterator]();
const {port,grant,expected} = JSON.parse((await lines.next()).value);
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
try {
    const page = await browser.newPage();
    const origin = "http://127.0.0.1:"+port;
    await page.goto(origin);
    await page.getByRole("button",{name:"GitHub 进度"}).click();
    async function refresh(status) {
        await page.getByText("从本机刷新",{exact:true}).click();
        await page.locator("#gpPassword").fill(grant);
        const response = page.waitForResponse(origin+"/v1/projects/madk/progress");
        await page.getByText("确认刷新").click();
        const result=await response;
        expect(result.status()).toBe(status);
        if(status===200) expect(await result.json()).toEqual(expected);
    }
    await refresh(200);
    await expect(page.locator(".gpSource")).toContainText("本机缓存");
    const item = [...expected.issues,...expected.pull_requests][0];
    await page.getByRole("searchbox").fill("#"+item.number);
    await expect(page.locator(".gpNumber").getByText("#"+item.number,{exact:true}).or(
        page.locator(".gpNumber").filter({hasText:new RegExp("^#"+item.number+"$")})
    )).toBeVisible();
    console.log("revoke");
    if ((await lines.next()).value!=="revoked") throw Error();
    await refresh(403);
    await expect(page.getByRole("alert")).toContainText("仍显示");
    await expect(page.getByText(item.title,{exact:true}).first()).toBeVisible();
    console.log("passed");
} finally {
    await browser.close();
    process.stdin.destroy();
}
