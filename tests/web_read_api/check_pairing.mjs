import {createInterface} from "node:readline";
import {chromium} from "../../web/node_modules/@playwright/test/index.mjs";

const lines = createInterface({input:process.stdin})[Symbol.asyncIterator]();
const origin = "http://127.0.0.1:" + (await lines.next()).value;
const api = origin + "/v1/projects/madk/progress";
let stage = "start";
const ensure = ok => { if (!ok) throw new Error("check failed"); };
async function terminal(action) {
    process.stdout.write(JSON.stringify(action) + "\n");
    ensure((await lines.next()).value === "ok");
}
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH || "/usr/bin/chromium"});
try {
    const page = await browser.newPage();
    let unsafe = false;
    page.on("pageerror", () => unsafe = true);
    page.on("request", r => {
        const url = new URL(r.url());
        if (url.search || url.hash || url.origin !== origin) unsafe = true;
    });
    page.setDefaultTimeout(5000);
    await page.goto(origin + "/pair");
    async function click(id, url, status) {
        stage = id + " " + status;
        const wait = page.waitForResponse(url);
        await page.locator("#" + id).click();
        const response = await wait;
        ensure(response.status() === status);
        await page.waitForSelector("#pair:enabled");
        return response;
    }
    const read = status => click("read",api,status);
    async function pair() {
        await terminal("begin");
        const r = await click("pair",origin + "/pair/request",200);
        const code = await page.locator("output").textContent();
        ensure(/^\d{8}$/.test(code));
        await read(403);
        await terminal(code);
        await read(200);
        ensure((await page.locator("pre").textContent()).includes("synthetic"));
        return (await r.json()).handle;
    }
    await click("pair",origin + "/pair/request",403);
    const key = await pair();
    await read(200);
    stage = "concurrent reads";
    const statuses = await page.evaluate(key => Promise.all(Array.from({length:6}, async () =>
        (await fetch("/v1/projects/madk/progress", {headers:{"X-MADK-Session":key}})).status)),key);
    ensure(statuses.every(s => s === 200));
    stage = "foreign origin";
    const foreign = await browser.newPage();
    await foreign.route("http://127.0.0.1:12345/foreign", route => route.fulfill({contentType:"text/html",body:"<form method=post></form>"}));
    stage = "foreign navigation";
    await foreign.goto("http://127.0.0.1:12345/foreign");
    stage = "foreign form";
    const denied = foreign.waitForResponse(origin + "/pair/request", {timeout:5000});
    await foreign.evaluate(url => {
        const form = document.querySelector("form");
        form.action = url;
        form.submit();
    },origin+"/pair/request");
    stage = "foreign status";
    ensure((await denied).status() === 400);
    await terminal("revoke");
    await read(403);
    await pair();
    await terminal("expire");
    await read(403);
    await pair();
    await click("exit",origin + "/pair/logout",200);
    await read(403);
    ensure(!unsafe && page.url() === origin + "/pair");
    ensure(await page.evaluate(()=>!localStorage.length && !sessionStorage.length && !document.cookie));
    process.stdout.write('"done"\n');
} catch {
    console.error("Browser failure at",stage);
    process.exitCode = 1;
} finally {
    await browser.close();
    process.stdin.destroy();
}
