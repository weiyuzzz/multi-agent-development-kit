import { test, expect } from "@playwright/test";
for (const width of [1440, 820, 390])
    test("导航和布局 " + width, async ({ page: p }) => {
        await p.setViewportSize({ width, height: width === 1440 ? 960 : 844 });
        await p.goto("/?demo=1");
        await expect(p.locator("h1")).toHaveText("运行总览", {
            timeout: 10000,
        });
        const click = (name: string) =>
            p.getByRole("button", { name, exact: true }).click();
        if (width === 820) await click("切换主题");
        if (process.env.CAPTURE)
            await p.screenshot({
                path: "screenshots/" + width + ".png",
                fullPage: true,
            });
        async function menu() {
            if (width < 1081) await click("切换菜单");
        }
        await menu();
        await p.getByRole("button", { name: "项目管理" }).press("Enter");
        await p.getByText("查看项目任务").first().click();
        await p.getByText("重构订单结算流程").click();
        await click("会话详情");
        await expect(p.locator("dialog")).toContainText("最后心跳");
        await p.keyboard.press("Escape");
        await p.getByLabel("状态", { exact: true }).selectOption("已断开");
        await expect(p.getByText("暂无符合条件的数据")).toBeVisible();
        await p.getByLabel("项目范围").selectOption("-1");
        for (let i = 0; i < 11; i++) {
            await menu();
            await p.locator("aside button").nth(i).click();
            expect(
                await p.evaluate(() => document.documentElement.scrollWidth),
            ).toBeLessThanOrEqual(width);
        }
    });
test("暂停回执、交接与审批", async ({ page: p }) => {
    await p.goto("/?demo=1");
    const click = (name: string) =>
        p.getByRole("button", { name, exact: true }).click();
    async function edit(name: string) {
        await click(name);
        await click("确认操作");
    }
    await p.locator(".row strong").first().click();
    await edit("暂停");
    await p
        .getByText(/暂停请求中/)
        .first()
        .click();
    await edit("模拟停止回执");
    await p
        .getByText(/已暂停/)
        .first()
        .click();
    await p.getByLabel("新执行者").selectOption("8");
    await edit("更换执行者");
    await expect(p.locator(".row").nth(1)).toContainText("Iris");
    await p.locator(".request").first().click();
    await edit("批准");
    await expect(p.locator("aside b").first()).toHaveText("3");
});
test("项目暂停不会释放异常会话的租约", async ({ page: p }) => {
    await p.goto("/?demo=1");
    await p.getByLabel("项目范围").selectOption("2");
    await p.getByRole("button", { name: "暂停项目" }).click();
    await p.getByText("确认操作").click();
    await p.locator(".agent").filter({ hasText: "Sage" }).click();
    const d = p.locator("dialog");
    await expect(d).toContainText("暂停请求中");
    await expect(d).toContainText("执行租约仍持有");
    await expect(
        d.getByRole("button", { name: "模拟停止回执" }),
    ).toBeDisabled();
    await expect(d.getByText("终止", { exact: true })).toBeDisabled();
});
test("直达指令只发送一次，同步单独重试", async ({ page: p }) => {
    await p.goto("/?demo=1");
    await p.locator(".row strong").first().click();
    const d = p.locator("dialog");
    const click = (name: string) =>
        d.getByRole("button", { name, exact: true }).click();
    await d.getByLabel("追加指令").fill("先检查订单测试");
    await click("追加指令");
    await click("确认操作");
    const receipt = d.locator(".receipt");
    await expect(receipt).toContainText("已确认");
    await expect(receipt).toContainText("同步失败");
    await click("仅重试同步");
    await click("确认操作");
    await expect(receipt).toHaveCount(1);
    await expect(receipt).toContainText("248-1");
    await expect(receipt).toContainText("已同步");
    await expect(receipt).toContainText("已确认");
    await expect(d.getByText(/追加指令 · 直达/)).toHaveCount(1);
    await expect(receipt.getByRole("button")).toHaveCount(0);
    await d.getByLabel("指令通道").selectOption("Leader 转达");
    await d.getByLabel("追加指令").fill("增加仓库权限");
    await click("追加指令");
    await click("确认操作");
    await expect(receipt.first()).toContainText("未执行");
    await expect(receipt.first()).toContainText("待确认");
    await expect(receipt.first()).toContainText("已同步");
});
for (const width of [1440, 390])
    test("活动图及详情返回 " + width, async ({ page: p }) => {
        await p.setViewportSize({ width, height: 740 });
        await p.goto("/?demo=1");
        await p.getByRole("button", { name: "15 分钟" }).click();
        await expect(p.locator(".plot span")).toHaveCount(15);
        await p.getByRole("slider").press("ArrowLeft");
        await expect(p.getByRole("slider")).toHaveValue("58");
        await p.locator(".summary button").last().click();
        const worker = p.locator("button.worker").filter({ hasText: "Vega" });
        await worker.scrollIntoViewIfNeeded();
        const position = await p.evaluate(() => scrollY);
        await worker.getByText("详情").click();
        await expect(p.locator("dialog")).toContainText("git diff");
        await expect(p.locator("dialog")).toContainText("src/index.ts");
        await p.getByRole("button", { name: "关闭", exact: true }).click();
        await expect(p.getByLabel("状态", { exact: true })).toHaveValue("异常");
        await expect(p.locator("button.worker")).toHaveCount(3);
        expect(await p.evaluate(() => scrollY)).toEqual(position);
    });
