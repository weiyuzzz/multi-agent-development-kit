import { createInterface } from "node:readline";
import { chromium } from "../../web/node_modules/@playwright/test/index.mjs";

const lines = createInterface({input: process.stdin})[Symbol.asyncIterator]();
const origin = "http://127.0.0.1:" + (await lines.next()).value;
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
const requireOk = ok => { if (!ok) throw Error(); };
async function terminal(command) {
    process.stdout.write(command + "\n");
    requireOk((await lines.next()).value === "ok");
}
let stage = "start";
try {
    const page = await browser.newPage();
    page.setDefaultTimeout(7000);
    await page.goto(origin + "/pair");
    const paths = {read:"/v1/projects/madk/progress",pair:"/pair/request",exit:"/pair/logout"};
    async function click(id,status) {
        stage = id + " " + status;
        const response = page.waitForResponse(origin + paths[id]);
        await page.locator("#"+id).click();
        requireOk((await response).status() === status);
        await page.waitForSelector("#pair:enabled");
    }
    const read = status => click("read",status);
    async function pair(bad=false) {
        await terminal("pair");
        await read(403);
        await click("pair",200);
        const code = await page.locator("output").textContent();
        requireOk(/^\d{8}$/.test(code));
        await terminal(bad ? "bad" : code);
        await read(bad ? 403 : 200);
        if (!bad) requireOk((await page.locator("pre").textContent()).includes("synthetic"));
    }
    await click("pair",403);
    await pair(true);
    await pair();
    await read(200);
    await pair();
    await click("exit",200);
    await read(403);
    await pair();
    await terminal("revoke");
    await read(403);
    await pair();
    await new Promise(resolve=>setTimeout(resolve,61000));
    await read(403);
    process.stdout.write("quit\n");
} catch {
    console.error("Failed at",stage);
    process.exitCode = 1;
} finally {
    await browser.close();
    process.stdin.destroy();
}
