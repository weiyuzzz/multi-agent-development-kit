import { expect, test, type Page } from "@playwright/test";

async function setup(page: Page, admin = true) {
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "测试用户",
                expiresIn: 600,
                csrf: "fixture",
            },
        }),
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({
            json: { role: admin ? "admin" : "leader", accountAdmin: admin },
        }),
    );
}
const account = {
    account_id: "demo",
    platform: "test",
    username: "测试账号",
    platform_account_id: "example",
    status: "active",
};
const base = { mode: "isolated", version: 1, accounts: [account], audit: [] };

test("Leader 没有全局管理入口", async ({ page }) => {
    await setup(page, false);
    const requests: string[] = [];
    page.on("request", (r) => {
        if (r.url().endsWith("/api/accounts")) requests.push(r.url());
    });
    const grant = page.waitForResponse("**/api/access");
    await page.goto("/login/");
    await grant;
    await expect(page.getByText("测试用户")).toBeVisible();
    await expect(page.getByRole("button", { name: "登记账号" })).toHaveCount(0);
    expect(requests).toEqual([]);
});

test("登记前二次确认，提交后核对版本和审计", async ({ page }) => {
    await setup(page);
    let writes = 0;
    let reads = 0;
    await page.route("**/api/accounts", (r) => {
        const req = r.request();
        if (req.method() === "POST") {
            writes++;
            expect(req.headers()["x-madk-csrf"]).toBe("fixture");
            expect(req.postDataJSON()).toEqual({
                action: "register",
                version: 0,
                platform: "test",
                account_id: "demo",
                username: "测试账号",
                platform_account_id: "example",
            });
            return r.fulfill({ json: { version: 1, event: "event1" } });
        }
        reads++;
        return r.fulfill({
            json: writes
                ? {
                      ...base,
                      audit: [
                          {
                              id: "event1",
                              account_id: "demo",
                              actor: "owner",
                              action: "register",
                              version: 1,
                              time: "2026-01-01T00:00:00Z",
                          },
                      ],
                  }
                : { ...base, version: 0, accounts: [] },
        });
    });
    await page.goto("/login/");
    await page.getByRole("button", { name: "登记账号" }).click();
    for (const [key, value] of Object.entries(account))
        if (key !== "status")
            await page.locator('[name="' + key + '"]').fill(value);
    await page.getByRole("button", { name: "核对信息" }).click();
    await expect(page.getByRole("dialog")).toContainText("测试账号");
    expect(writes).toBe(0);
    await page.getByRole("button", { name: "确认登记" }).click();
    await expect(page.getByRole("status")).toContainText("已核实登记记录");
    expect([writes, reads]).toEqual([1, 2]);
    await page.locator("summary").click();
    await expect(page.getByText(/事件 ID/)).toContainText("event1");
});

test("窄屏版本冲突只回读不重试，撤权后清除数据", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 760 });
    await setup(page);
    let writes = 0;
    let revoked = false;
    await page.route("**/api/accounts", (r) => {
        if (revoked) return r.fulfill({ status: 403 });
        if (r.request().method() === "POST") {
            writes++;
            return r.fulfill({ status: 409, json: { error: "conflict" } });
        }
        return r.fulfill({
            json: writes
                ? {
                      ...base,
                      version: 2,
                      accounts: [{ ...account, status: "suspending" }],
                  }
                : base,
        });
    });
    await page.goto("/login/");
    await page.getByRole("button", { name: "暂停", exact: true }).click();
    await expect(page.getByRole("dialog")).toContainText("保留执行中的租约");
    await page.getByRole("button", { name: "确认暂停" }).click();
    await expect(page.getByRole("status")).toContainText("冲突");
    await expect(page.getByText("暂停中", { exact: true })).toBeVisible();
    expect(writes).toBe(1);
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
    revoked = true;
    await page.getByRole("button", { name: "刷新" }).click();
    await expect(page.getByText("测试账号")).toHaveCount(0);
});

test("已授权会话撤销后自动收起账号和身份", async ({ page }) => {
    await page.clock.install();
    await setup(page);
    await page.route("**/api/accounts", (r) => r.fulfill({ json: base }));
    await page.goto("/login/");
    await expect(page.getByText("测试账号")).toBeVisible();
    await page.route("**/api/access", (r) => r.fulfill({ status: 403 }));
    await page.clock.fastForward(31000);
    await expect(page.getByText(/授权已变化/)).toBeVisible();
    await expect(page.getByText("测试账号")).toHaveCount(0);
    await expect(page.getByText("测试用户")).toHaveCount(0);
});

test("设备绑定需要核对，回读版本、角色和手工额度", async ({ page }) => {
    await setup(page);
    await page.setViewportSize({ width: 320, height: 800 });
    let writes = 0;
    await page.route("**/api/accounts", (r) =>
        r.fulfill({
            json: {
                ...base,
                pool: {
                    version: writes,
                    profiles: {
                        demo: {
                            binding: writes
                                ? { location: "local", device: "pc-1" }
                                : undefined,
                            roles: [
                                {
                                    project: "alpha",
                                    agent: "qa",
                                    role: "Leader",
                                },
                            ],
                            quota: {
                                five_hour: 0,
                                weekly: null,
                                time: "2026-01-01T00:00:00Z",
                                freshness: "stale",
                            },
                        },
                    },
                    audit: writes
                        ? [
                              {
                                  id: "receipt",
                                  action: "bind",
                                  version: 1,
                                  actor: "owner",
                                  account_id: "demo",
                                  time: "2026-01-01T00:00:00Z",
                                  location: "local",
                                  device: "pc-1",
                              },
                          ]
                        : [],
                },
            },
        }),
    );
    await page.route("**/api/accounts/pool", (r) => {
        expect(r.request().postDataJSON()).toEqual({
            version: 0,
            accounts_version: 1,
            action: "bind",
            account_id: "demo",
            device: "pc-1",
            location: "local",
        });
        writes++;
        return r.fulfill({ json: { version: 1, event: "receipt" } });
    });
    await page.goto("/login/");
    const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
    await expect(page.locator(".ac-row")).toContainText(
        "5 小时 0% · 每周 未知",
    );
    await expect(page.locator(".ac-row")).toContainText("已过期");
    await expect(page.locator(".ac-row")).toContainText("alpha · Leader");
    await button("设备与额度").click();
    await page.locator("select[name=location]").selectOption("local");
    await page.locator("[name=device]").fill("pc-1");
    await button("绑定设备").click();
    expect(writes).toBe(0);
    await button("确认绑定设备").click();
    await expect(page.getByRole("status")).toContainText("已核实绑定设备");
    await button("本地 1").click();
    await expect(page.locator(".ac-row")).toContainText("本地 · pc-1");
    expect(writes).toBe(1);
});

test("窄屏取消后键盘焦点回到登记入口或对应账号的设备按钮", async ({ page }) => {
    await setup(page);
    await page.setViewportSize({ width: 320, height: 800 });
    let writes = 0;
    await page.route("**/api/usage", (route) => route.fulfill({ json: {} }));
    let finishLoading!: () => void;
    const loading = new Promise<void>((resolve) => {
        finishLoading = resolve;
    });
    await page.route("**/api/accounts", async (route) => {
        await loading;
        if (route.request().method() !== "GET") writes++;
        return route.fulfill({
            json: {
                ...base,
                accounts: [account, { ...account, account_id: "second" }],
                pool: { version: 0, profiles: {}, audit: [] },
            },
        });
    });
    await page.goto("/login/");
    const dialog = page.getByRole("dialog");
    const register = page.getByRole("button", { name: "登记账号" });
    const device = page.getByRole("button", { name: "设备与额度" }).nth(1);
    await expect(register).toBeDisabled();
    finishLoading();
    for (const trigger of [register, device]) {
        await expect(trigger).toBeEnabled();
        for (const exit of trigger === register
            ? ["Escape", "关闭", "取消"]
            : ["Escape", "取消"]) {
            await trigger.press("Enter");
            await expect(dialog).toBeVisible();
            if (exit === "Escape") await page.keyboard.press("Escape");
            else
                await dialog
                    .getByRole("button", { name: exit, exact: true })
                    .last()
                    .press("Enter");
            await expect(dialog).toHaveCount(0);
            await expect(trigger).toBeFocused();
        }
    }
    expect(writes).toBe(0);
});
