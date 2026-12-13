import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";

const sha = "a".repeat(40);
const ci = Object.fromEntries(
    ["ubuntu", "windows", "macos"].flatMap((os) =>
        ["3.11", "3.12"].map((v) => [
            "test (" + os + "-latest, " + v + ")",
            "success",
        ]),
    ),
);
const item = {
    task: "MADK-53-R9",
    assignment: 1,
    status: "草稿待审",
    reason: "observed",
    pr: 126,
    sha,
    events: [
        { comment_id: 2, statements: ["ACCEPTED"] },
        { comment_id: 3, statements: ["DELIVERED", "STOPPED"], pr: 126, sha },
    ],
    current: { head: sha, draft: true, target: "main", ci, reasons: ["draft"] },
};
const sample = {
    version: 1,
    worker: "cloud-codex-02",
    issue: 53,
    merge_authorized: false,
    items: [item],
};

test("交付格式与来源隔离", async ({ page }) => {
    await page.goto("/");
    const parseDelivery = (data: unknown) =>
        page.evaluate(
            async (value) =>
                (await import("/delivery.ts")).parseDelivery(value),
            data,
        );
    expect(await parseDelivery(sample)).toEqual(sample);
    for (const invalid of [
        { issue: 52 },
        { merge_authorized: true },
        { repository: "other" },
        { items: [item, item] },
        { items: [{ ...item, sha: "bad" }] },
        { items: [{ ...item, pr: 1.2 }] },
        { items: [{ ...item, current: { ...item.current, ci: {} } }] },
        {
            items: [
                { ...item, current: { ...item.current, head: "b".repeat(40) } },
            ],
        },
    ])
        await expect(
            parseDelivery({ ...sample, ...invalid }),
        ).rejects.toThrow();
});
for (const width of [320, 1440]) {
    test("交付本地文件 " + width, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 });
        await page.goto("/");
        if (width < 1081)
            await page.getByRole("button", { name: "切换菜单" }).click();
        await page.getByRole("button", { name: "待审 PR" }).click();
        const input = page.locator("input[type=file]");
        const upload = (text: string) =>
            input.setInputFiles({
                name: "report.json",
                mimeType: "application/json",
                buffer: Buffer.from(text),
            });
        const requests: string[] = [];
        page.on("request", (r) => requests.push(r.url()));
        const data = process.env.DELIVERY_FILE
            ? JSON.parse(readFileSync(process.env.DELIVERY_FILE, "utf8"))
            : sample;
        const first = data.items[0];
        if (process.env.DELIVERY_FILE)
            await input.setInputFiles(process.env.DELIVERY_FILE);
        else await upload(JSON.stringify(data));
        const sections = page.locator(".rvDelivery");
        await expect(sections).toHaveCount(data.items.length);
        await expect(sections.first()).toContainText(first.task);
        await expect(sections.first().locator("code")).toHaveText([
            first.sha,
            first.current.head,
        ]);
        await expect(sections.first().locator("td")).toHaveCount(6);
        await expect(sections.first().locator("h2 a")).toHaveAttribute(
            "href",
            "https://github.com/weiyuzzz/multi-agent-development-kit/pull/" +
                first.pr,
        );
        await expect(page.locator(".rvMeta")).toContainText("本地文件");
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBeLessThanOrEqual(width);
        await upload("{");
        await expect(page.getByRole("alert")).toContainText("仍显示");
        await expect(sections.first()).toContainText(first.task);
        await upload(
            JSON.stringify({
                ...sample,
                items: [
                    {
                        ...item,
                        status: "未核",
                        reason: "head_drift",
                        current: { ...item.current, head: "b".repeat(40) },
                    },
                ],
            }),
        );
        await expect(sections.first()).toContainText("不一致");
        await expect(page.locator("body")).not.toContainText("可合并");
        await input.setInputFiles("samples/review/example.json");
        await expect(sections).toHaveCount(0);
        await expect(page.locator("article h2").first()).toContainText(
            "PR #123",
        );
        expect(requests).toEqual([]);
    });
}

test("配对服务不能注入交付报告", async ({ page }) => {
    const { createServer } = await import("vite");
    const server = await createServer({
        server: { host: "127.0.0.1", port: 0, hmr: false },
        logLevel: "error",
    });
    try {
        await server.listen();
        const origin = server.resolvedUrls!.local[0];
        await page.goto(origin);
        await page.getByRole("button", { name: "待审 PR" }).click();
        await page
            .locator("input[type=file]")
            .setInputFiles("samples/review/example.json");
        await page.route("**/pair/*", (r) =>
            r.fulfill({ json: { handle: "x".repeat(43), code: "00123456" } }),
        );
        await page.route("**/v1/projects/madk/reviews", (r) =>
            r.fulfill({
                json: sample,
                headers: {
                    "X-MADK-Review-Status": "fresh",
                    "X-MADK-Review-Max-Age": "300",
                },
            }),
        );
        await page.getByRole("button", { name: "申请待审配对" }).click();
        await page.getByRole("button", { name: "刷新待审报告" }).click();
        await expect(page.getByRole("alert")).toContainText("仍显示");
        await expect(page.locator(".rvDelivery")).toHaveCount(0);
        await expect(page.locator(".rvSource")).toContainText("本地文件");
    } finally {
        await server.close();
    }
});
