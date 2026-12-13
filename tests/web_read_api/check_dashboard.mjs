import { readFileSync } from "node:fs";
import { chromium, expect } from "../../web/node_modules/@playwright/test/index.mjs";

const { port, grant, expected } = JSON.parse(readFileSync(0, "utf8"));
const origin = "http://127.0.0.1:" + port;
const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium",
});
try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.name));
    const responses = [];
    page.on("response", response => responses.push(response.status()));
    let external = false;
    await page.route("**/*", route => {
        if (new URL(route.request().url()).origin !== origin) {
            external = true;
            return route.abort();
        }
        return route.continue();
    });
    await page.goto(origin);
    console.log("Page responses", responses, "runtime errors", errors);
    await expect(page.locator("h1")).toHaveText("运行总览");
    await page.getByRole("button", {name: "GitHub 进度"}).click();
    await expect(page.locator(".gpImport")).toBeVisible();
    const results = await page.evaluate(async token => {
        const path = "/v1/projects/madk/progress";
        const denied = await fetch(path);
        const reads = await Promise.all(Array.from({length: 4}, async () => {
            const res = await fetch(path, {headers: {Authorization: "Bearer " + token}});
            return [res.status, await res.json()];
        }));
        return {denied: denied.status, reads};
    }, grant);
    expect(results.denied).toBe(403);
    for (const [status, snapshot] of results.reads) {
        expect(status).toBe(200);
        expect(snapshot).toEqual(expected);
    }
    expect(errors).toEqual([]);
    expect(external).toBe(false);
    console.log("Chromium", browser.version(), "dashboard and progress UI; anonymous 403; 4 same-origin snapshots matched");
} finally {
    await browser.close();
}
