import { createInterface } from "node:readline";
import { chromium } from "../../web/node_modules/@playwright/test/index.mjs";

const lines = createInterface({input:process.stdin})[Symbol.asyncIterator]();
const origin = "http://127.0.0.1:" + (await lines.next()).value;
const browser = await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
const ensure = ok => { if (!ok) throw Error(); };
async function terminal(command) {
    process.stdout.write(command+"\n");
    ensure((await lines.next()).value==="ok");
}
let stage = "start";
try {
    const page = await browser.newPage();
    page.setDefaultTimeout(7000);
    await page.goto(origin+"/pair");
    const read = (key,resource="reviews") => page.evaluate(async ({key,resource})=>{
        const response = await fetch("/v1/projects/madk/"+resource,{
            headers:key ? {"X-MADK-Session":key} : {},credentials:"omit",mode:"same-origin",
            redirect:"error",referrerPolicy:"no-referrer",cache:"no-store"
        });
        const data = await response.json();
        return [response.status,response.headers.get("X-MADK-Review-Status"),data.items?.[0]?.pr];
    },{key,resource});
    async function pair(review=true) {
        await terminal("pair");
        const wait = page.waitForResponse(origin+"/pair/request");
        await page.locator("#pair").click();
        const {handle,code} = await (await wait).json();
        ensure((await read(handle))[0]===403);
        await terminal((review?"review ":"")+code);
        return handle;
    }
    stage = "scope";
    ensure((await read(null))[0]===403);
    const progress = await pair(false);
    ensure((await read(progress))[0]===403 && (await read(progress,"progress"))[0]===200);
    const key = await pair();
    ensure((await read(key,"progress"))[0]===403 && (await read(key))[2]===7);
    stage = "replacement";
    const pending = Array.from({length:6},()=>read(key));
    await terminal("publish");
    for(const [status,fresh,pr] of await Promise.all(pending))
        ensure(status===200 && fresh==="fresh" && pr===7);
    stage = "reports";
    await terminal("stale");
    ensure((await read(key))[1]==="stale");
    await terminal("damage");
    ensure((await read(key))[1]==="unknown");
    await terminal("publish");
    ensure((await read(key))[0]===200);
    await terminal("revoke");
    ensure((await read(key))[0]===403);
    stage = "logout";
    const exitKey = await pair();
    const logout = page.waitForResponse(origin+"/pair/logout");
    await page.locator("#exit").click();
    ensure((await logout).status()===200 && (await read(exitKey))[0]===403);
    stage = "expiry";
    const expiring = await pair();
    ensure((await read(expiring))[0]===200);
    await new Promise(resolve=>setTimeout(resolve,61000));
    ensure((await read(expiring))[0]===403);
    process.stdout.write("quit\n");
} catch {
    console.error("Failed at",stage);
    process.exitCode=1;
} finally {
    await browser.close();
    process.stdin.destroy();
}
