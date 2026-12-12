import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

async function enter(page: Page, width = 1440) {
    await page.setViewportSize({ width, height: width < 680 ? 844 : 900 });
    await page.goto("/");
    if (width < 1081)
        await page.getByRole("button", { name: "切换菜单" }).click();
    await page.getByRole("button", { name: "导入快照" }).press("Enter");
    await expect(page.getByLabel("预期项目 ID")).toBeFocused();
    await expect(page.getByText("选择 JSON 文件")).toBeDisabled();
    await page.getByLabel("预期项目 ID").fill("demo");
}
async function load(page: Page, name: string) {
    const chooser = page.waitForEvent("filechooser");
    await page.locator(".snapForm button").click();
    await (await chooser).setFiles("samples/" + name + ".json");
    await expect(page.locator(".snapMeta")).toContainText("demo");
    await expect(page.locator(".snapForm button")).toHaveText("更换文件");
}
for (const width of [1440, 390, 320]) {
    test("只读导入 " + width, async ({ page }) => {
        await enter(page, width);
        const requests: string[] = [];
        page.on("request", (r) => requests.push(r.method()));
        for (const [name, label] of [
            ["cached-10", "当时在线"],
            ["cached-11", "未知 · 心跳过期"],
            ["stopped", "已停止"],
            ["reconnected", "当时在线"],
        ]) {
            await load(page, name);
            await expect(page.locator("article strong")).toHaveText(label);
            await expect(page.locator(".snapshot")).not.toContainText(
                /星云商城|Atlas|运行总览|审批|模拟数据/,
            );
            const meta = await page.locator(".snapMeta").boundingBox();
            const heading = await page.locator(".snapCount").boundingBox();
            expect(meta!.y + meta!.height).toBeLessThanOrEqual(heading!.y);
            await expect(page.getByRole("button")).toHaveCount(3);
            expect(
                await page.evaluate(() => document.documentElement.scrollWidth),
            ).toBeLessThanOrEqual(width);
            if (name === "cached-11" && process.env.CAPTURE && width !== 320) {
                await page.screenshot({
                    path: "screenshots/import-" + width + ".png",
                    fullPage: true,
                });
            }
        }
        await expect(page.getByText("关闭", { exact: true })).toBeVisible();
        await load(page, "empty");
        await expect(page.locator("article")).toHaveCount(0);
        await expect(
            page.getByText("这份快照中没有执行者记录。"),
        ).toBeVisible();
        expect(requests).toEqual([]);
        await page.getByText("返回模拟工作台").click();
        await expect(page.locator("h1")).toHaveText("运行总览");
    });
}
test("拒绝错误文件并保留有效结果", async ({ page }) => {
    await enter(page);
    const doc = JSON.parse(readFileSync("samples/online.json", "utf8"));
    const row = doc.data[0];
    async function send(text: string) {
        await page
            .locator("input[type=file]")
            .setInputFiles({
                name: "test.json",
                mimeType: "application/json",
                buffer: Buffer.from(text),
            });
        await expect(page.getByRole("alert")).toBeVisible();
    }
    await send("{");
    await expect(page.locator("article")).toHaveCount(0);
    await load(page, "paused");
    await expect(page.getByText("关闭", { exact: true })).toBeVisible();
    for (const bad of [
        { ...doc, project_id: "other" },
        { ...doc, data: [{ ...row, project_id: "other" }] },
        { ...doc, data: [row, row] },
        {
            ...doc,
            data: [{ ...row, host: { ...row.host, workspace: "private" } }],
        },
        { ...doc, as_of: "2026-02-30T01:02:03Z" },
        { ...doc, schema_version: "2.0" },
        { error: "forbidden", schema_version: "1.0" },
    ]) {
        await send(JSON.stringify(bad));
        await expect(page.getByRole("alert")).toContainText("仍显示上次");
        await expect(page.locator("article")).toContainText("worker-a");
    }
    await send(" ".repeat(2 ** 20 + 1));
    await load(page, "cached-11");
    await expect(page.getByRole("alert")).toHaveCount(0);
});
test("历史快照保守降级并支持无 Host 的多条记录", async ({ page }) => {
    await enter(page, 390);
    await page.getByRole("button", { name: "切换主题" }).click();
    const doc = JSON.parse(readFileSync("samples/online.json", "utf8"));
    const row = doc.data[0];
    const data = [
        row,
        {
            ...row,
            agent_id: "worker-b",
            host: { ...row.host, online_status: "unknown" },
        },
        {
            ...row,
            agent_id: "worker-c",
            host: { ...row.host, stale_after_seconds: null },
        },
        { ...row, agent_id: "worker-d", host: undefined },
        {
            ...row,
            agent_id: "worker-e",
            host: { ...row.host, online_status: "stopped" },
        },
    ];
    const response = { ...doc, data, as_of: "2023-11-14T22:13:30.000001Z" };
    await page
        .locator("input[type=file]")
        .setInputFiles({
            name: "multi.json",
            mimeType: "application/json",
            buffer: Buffer.from(JSON.stringify(response)),
        });
    await expect(page.locator("article strong")).toHaveText([
        "未知 · 心跳过期",
        "未知 · 心跳过期",
        "未知",
        "当时在线",
        "已停止",
    ]);
    await expect(page.locator(".snapshot.dark")).toBeVisible();
    await page.getByText("返回模拟工作台").click();
    await page.getByRole("button", { name: "切换菜单" }).click();
    await page.getByText("导入快照").click();
    await expect(page.locator("article")).toHaveCount(0);
    await expect(page.getByLabel("预期项目 ID")).toHaveValue("");
});
