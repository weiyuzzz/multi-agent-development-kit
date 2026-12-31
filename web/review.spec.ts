import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
const sample = JSON.parse(readFileSync("samples/review/example.json", "utf8"));
const row = sample.items[0];
async function enter(page: Page, width = 1440) {
    await page.setViewportSize({ width, height: width < 680 ? 844 : 900 });
    await page.goto("/");
    if (width < 1081)
        await page.getByRole("button", { name: "切换菜单" }).click();
    await page.getByRole("button", { name: "待审 PR" }).press("Enter");
    await expect(page.getByText("导入报告", { exact: true })).toBeFocused();
}
async function load(page: Page, data: unknown) {
    const chooser = page.waitForEvent("filechooser");
    await page.locator(".rvTitle button").click();
    await (
        await chooser
    ).setFiles({
        name: "report.json",
        mimeType: "application/json",
        buffer: Buffer.from(JSON.stringify(data)),
    });
    await expect(page.locator(".rvTitle button")).toBeEnabled();
}
for (const width of [1440, 390, 320]) {
    test("待审清单 " + width, async ({ page }) => {
        await enter(page, width);
        const requests: string[] = [];
        page.on("request", (r) => requests.push(r.method()));
        await load(page, sample);
        await expect(page.locator(".rvMeta")).toContainText("历史报告");
        await expect(page.locator("article")).toContainText("草稿");
        await expect(page.locator("article a")).toHaveAttribute(
            "href",
            "https://github.com/weiyuzzz/multi-agent-development-kit/pull/123",
        );
        await expect(page.locator("article td")).toHaveText([
            "通过",
            "通过",
            "失败",
            "等待",
            "缺失",
            "未知",
        ]);
        await expect(page.locator("code")).toHaveText(row.head);
        expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBe(width);
        if (process.env.REVIEW_CAPTURE)
            await page.screenshot({
                path: "../docs/review-view/" + width + ".png",
                fullPage: true,
            });
        await load(page, {
            ...sample,
            items: [{ ...row, target: "other", green: true, draft: null }],
        });
        await expect(page.locator("article")).toContainText("目标非 main");
        await expect(page.locator("article")).not.toContainText("可合并");
        await load(page, {
            ...sample,
            items: [],
            error: "stale_or_missing_cache",
            observed_at: null,
            source: "cache",
        });
        await expect(page.locator(".rvMeta")).toContainText("总数未知");
        expect(requests).toEqual([]);
        await page.getByText("返回工作台").click();
        await expect(page.locator(".rv")).toHaveCount(0);
    });
}
test("无效输入保留报告", async ({ page }) => {
    await enter(page);
    const good = {
        ...sample,
        observed_at: new Date().toISOString(),
        items: [
            {
                ...row,
                green: true,
                reasons: [],
                draft: false,
                ci: Object.fromEntries(
                    Object.keys(row.ci).map((k) => [k, "success"]),
                ),
            },
        ],
    };
    for (const patch of [
        { repository: "wrong" },
        { items: [row, row] },
        { observed_at: null },
        { observed_at: "2099-01-01T00:00:00Z" },
        { items: [{ ...row, ci: {} }] },
        { items: [{ ...row, pr: Number.MAX_SAFE_INTEGER + 1 }] },
        { schema_version: "2" },
    ]) {
        await load(page, good);
        await expect(page.getByRole("alert")).toHaveCount(0);
        await load(page, { ...sample, ...patch });
        await expect(page.getByRole("alert")).toContainText("仍显示");
        await expect(page.locator("article")).toContainText("仍需审核");
    }
});
for (const file of [process.env.REVIEW_OPEN, process.env.REVIEW_HISTORY]) {
    if (file)
        test(
            "基线实测 " + (file === process.env.REVIEW_OPEN ? "开放" : "历史"),
            async ({ page }) => {
                await enter(page);
                const data = JSON.parse(readFileSync(file, "utf8"));
                await load(page, data);
                await expect(page.locator(".rvMeta")).toContainText(
                    data.repository,
                );
                await expect(page.locator("article")).toHaveCount(
                    data.items.length,
                );
                await expect(page.locator("code")).toHaveText(
                    data.items.map((i: any) => i.head),
                );
                await expect(page.locator("article td")).toHaveCount(
                    data.items.flatMap((item: { ci: object }) =>
                        Object.keys(item.ci),
                    ).length,
                );
                if (data.items.some((i: any) => i.reasons.includes("closed")))
                    await expect(page.locator(".rv")).toContainText(
                        "已关闭的历史记录",
                    );
            },
        );
}

for (const width of [1440, 320]) {
    test(
        "按本次范围展示检查，缺少计划内任务时拒绝导入 " + width,
        async ({ page }) => {
            await enter(page, width);
            const ci = {
                scope: "success",
                browser: "success",
                "required (web)": "success",
            };
            const good = {
                ...sample,
                observed_at: new Date().toISOString(),
                items: [{ ...row, ci, draft: false, green: true, reasons: [] }],
            };
            await load(page, good);
            await expect(
                page.getByRole("columnheader", { name: "本轮检查" }),
            ).toBeVisible();
            await expect(
                page.getByRole("rowheader", { name: "browser" }),
            ).toBeVisible();
            await expect(page.locator("article td")).toHaveText([
                "通过",
                "通过",
                "通过",
            ]);
            expect(
                await page.evaluate(() => document.documentElement.scrollWidth),
            ).toBe(width);
            const partial = { scope: "success", "required (web)": "success" };
            await load(page, {
                ...good,
                items: [{ ...good.items[0], ci: partial }],
            });
            await expect(page.getByRole("alert")).toBeVisible();
            await expect(
                page.getByRole("rowheader", { name: "browser" }),
            ).toBeVisible();
        },
    );
}

test("日常桌面报告保留 Ubuntu 和桌面检查，不能替代旧矩阵", async ({ page }) => {
    await enter(page);
    const ci = {
        scope: "success",
        "test (ubuntu-latest, 3.12)": "success",
        desktop: "success",
        "required (dev-desktop)": "success",
    };
    const good = {
        ...sample,
        observed_at: new Date().toISOString(),
        items: [{ ...row, ci, draft: false, green: true, reasons: [] }],
    };
    await load(page, good);
    await expect(page.locator("article td")).toHaveCount(4);
    const { "required (dev-desktop)": status, ...jobs } = ci;
    const old = { ...jobs, "required (desktop)": status };
    await load(page, {
        ...good,
        items: [{ ...good.items[0], ci: old }],
    });
    await expect(page.getByRole("alert")).toBeVisible();
});

test("Intel 和旧版 ARM 记录按各自的运行器校验", async ({ page }) => {
    await enter(page);
    const intel = "test (macos-26-intel, 3.12)";
    const arm = "test (macos-latest, 3.12)";
    function report(runner: string, scope: string) {
        const ci = {
            scope: "success",
            "test (ubuntu-latest, 3.12)": "success",
            "test (windows-latest, 3.12)": "success",
            [runner]: "success",
            ["required (" + scope + ")"]: "success",
        };
        return {
            ...sample,
            observed_at: new Date().toISOString(),
            items: [{ ...row, ci, draft: false, green: true, reasons: [] }],
        };
    }
    await load(page, report(arm, "platform"));
    await expect(page.getByRole("rowheader", { name: arm })).toBeVisible();
    await load(page, report(intel, "platform-intel"));
    await expect(page.getByRole("rowheader", { name: intel })).toBeVisible();
    await load(page, report(arm, "platform-intel"));
    await expect(page.getByRole("alert")).toBeVisible();
    await expect(page.getByRole("rowheader", { name: intel })).toBeVisible();
});
