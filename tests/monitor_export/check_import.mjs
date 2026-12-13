// Run from the repository root after building web/. No Web source changes.
import { chromium, expect } from "../../web/node_modules/@playwright/test/index.mjs";
import { preview } from "../../web/node_modules/vite/dist/node/index.js";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../web/", import.meta.url));
const directory = mkdtempSync(join(tmpdir(), "monitor-export-"));
let server, browser;
try {
    server = await preview({ root, preview: { host: "127.0.0.1", port: 0, strictPort: true } });
    browser = await chromium.launch({
        executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium",
    });
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto("http://127.0.0.1:" + server.httpServer.address().port);
    await page.getByRole("button", { name: "导入快照" }).click();
    const requests = [];
    page.on("request", request => requests.push(request.method()));
    for (const project of ["alpha", "beta"]) {
        const path = join(directory, project + ".json");
        execFileSync("python", ["-m", "madk_core.monitor_export", "--project", project, "--output", path]);
        await page.getByLabel("预期项目 ID").fill(project);
        await page.locator('input[type="file"]').setInputFiles(path);
        await expect(page.locator(".snapMeta")).toContainText(project);
        await expect(page.locator("article h2")).toHaveText(project + "-worker");
        await expect(page.locator("article")).toHaveCount(1);
        await expect(page.getByRole("alert")).toHaveCount(0);
        console.log(project, "imported one worker");
    }
    expect(requests).toEqual([]);
    console.log("No browser requests during import");
} finally {
    await browser?.close();
    await server?.close();
    rmSync(directory, { recursive: true, force: true });
}
