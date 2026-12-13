import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { createServer, type ViteDevServer } from "vite";

const sample = JSON.parse(readFileSync("samples/progress/stale.json", "utf8"));
const endpoint = "/v1/projects/madk/progress";
let server: ViteDevServer;
let origin: string;
test.beforeAll(async () => {
    server = await createServer({
        server: { host: "127.0.0.1", port: 5189, hmr: false },
        logLevel: "error",
    });
    await server.listen();
    origin = server.resolvedUrls!.local[0].replace(/\/$/, "");
});
test.afterAll(async () => {
    await server?.close();
});
async function enter(page: Page, width = 1440) {
    await page.setViewportSize({ width, height: width === 1440 ? 900 : 844 });
    await page.goto(origin);
    await openView(page, width);
}
async function openView(page: Page, width: number) {
    if (width < 1081)
        await page.getByRole("button", { name: "切换菜单" }).click();
    await page.getByRole("button", { name: "GitHub 进度" }).click();
}
async function submit(page: Page) {
    await page.getByText("从本机刷新", { exact: true }).click();
    const input = page.getByLabel("临时演示授权");
    await expect(input).toHaveValue("");
    await input.fill("x".repeat(43));
    await page.getByText("确认刷新").click();
    await expect(input).toHaveCount(0);
}
const repo = "https://github.com/weiyuzzz/multi-agent-development-kit/";
async function upload(page: Page, data: unknown) {
    await page.locator("input[type=file]").setInputFiles({
        name: "public.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(data)),
    });
    await expect(page.locator(".gpSource")).toContainText("本地文件");
}
for (const width of [1440, 390, 320]) {
    test("键盘搜索与排序 " + width, async ({ page }) => {
        await enter(page, width);
        const requests: string[] = [];
        page.on("request", (r) => requests.push(r.url()));
        const row = sample.issues[0];
        await upload(page, {
            ...sample,
            issue_count: 2,
            issues: [
                row,
                {
                    ...row,
                    number: 9,
                    title: "中文 https://invalid.example/" + "长".repeat(300),
                    updated_at: "2025-12-31T21:00:00Z",
                },
            ],
        });
        const links = page.locator(".gp li a");
        await expect(links.first()).toHaveAttribute("href", repo + "pull/102");
        await expect(links.nth(1)).toHaveAttribute("href", repo + "issues/9");
        await expect(links.nth(1)).toHaveAttribute(
            "rel",
            "noopener noreferrer",
        );
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        const search = page.getByRole("searchbox");
        await search.fill("中文");
        await expect(page.locator(".gpCount")).toContainText(
            "匹配 1 条，共 3 条",
        );
        await search.press("Tab");
        await page.keyboard.press("End");
        await expect(page.locator(".gpCount")).toContainText("没有匹配结果");
        await page.getByText("清空筛选").press("Enter");
        await expect(search).toBeFocused();
        await page
            .getByRole("combobox", { name: "类型" })
            .selectOption("Issue");
        const sort = page.getByLabel("组内排序");
        for (const [option, first] of [
            ["desc", 101],
            ["recent", 9],
            ["old", 101],
            ["asc", 9],
        ] as const) {
            await sort.selectOption(option);
            await expect(page.locator(".gpNumber").first()).toHaveText(
                "#" + first,
            );
        }
        await search.fill("#101");
        await expect(links).toHaveCount(1);
        await expect(links).toHaveAttribute("target", "_blank");
        expect(requests).toEqual([]);
    });
    const file = process.env.NAV_SNAPSHOT;
    if (file)
        test("公开文件复核 " + width, async ({ page }) => {
            await enter(page, width);
            const data = JSON.parse(readFileSync(file, "utf8"));
            await upload(page, data);
            const items = [...data.pull_requests, ...data.issues];
            await expect(page.locator(".gp li a")).toHaveCount(items.length);
            expect(
                await page
                    .locator(".gp li a")
                    .evaluateAll((nodes) =>
                        nodes.map((a) => a.getAttribute("href")),
                    ),
            ).toEqual(
                items.map(
                    (i) => repo + (i.head_sha ? "pull/" : "issues/") + i.number,
                ),
            );
            await page.getByLabel("组内排序").selectOption("recent");
            expect(
                await page.evaluate(() => document.documentElement.scrollWidth),
            ).toBe(width);
            await page.screenshot({
                path: "../docs/progress-view/navigation-" + width + ".png",
            });
            await page.getByRole("searchbox").fill("#" + items[0].number);
            await expect(page.locator(".gpNumber").first()).toHaveText(
                "#" + items[0].number,
            );
        });
}
test("刷新与失败保留查询，未知和空分开", async ({ page }) => {
    await enter(page);
    await upload(page, sample);
    const search = page.getByRole("searchbox");
    await search.fill("新任务");
    let data: any = {
        ...sample,
        issues: [{ ...sample.issues[0], title: "新任务" }],
    };
    await page.route(origin + endpoint, (route) =>
        route.fulfill({ json: data }),
    );
    await submit(page);
    await expect(page.locator(".gpSource")).toContainText("本机缓存");
    await expect(page.locator(".gpOld")).toBeVisible();
    await expect(page.locator(".gpNumber")).toHaveText("#101");
    data = { ...sample, issues: [{ ...sample.issues[0], number: -1 }] };
    await submit(page);
    await expect(page.getByRole("alert")).toContainText("刷新失败");
    await expect(search).toHaveValue("新任务");
    await expect(page.locator(".gpNumber")).toHaveText("#101");
    data = {
        ...sample,
        issues: [],
        issue_count: 0,
        pull_requests: [],
        pr_count: 0,
    };
    await submit(page);
    await expect(page.locator(".gpCount")).toContainText("快照为空");
    data = {
        ...sample,
        status: "unknown",
        observed_at: null,
        issues: null,
        issue_count: null,
        pull_requests: null,
        pr_count: null,
    };
    await submit(page);
    await expect(page.locator(".gpCount")).toHaveText("匹配数和总数未知");
});
