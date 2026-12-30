import { test, expect } from "@playwright/test";

test("Leader 按账号核对隔离租约，过期零值及撤权", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 760 });
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "甲",
                csrf: "fixture",
                expiresIn: 600,
            },
        }),
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({ json: { role: "leader", usageEnabled: true } }),
    );
    let denied = false;
    await page.route("**/api/usage", (r) =>
        denied
            ? r.fulfill({ status: 403 })
            : r.fulfill({
                  json: {
                      mode: "isolated",
                      generated_at: "2026-02-01T10:00:00Z",
                      projects: [
                          {
                              project: "alpha",
                              time: null,
                              status: "offline",
                              freshness: "missing",
                              accounts: [
                                  {
                                      id: "shared",
                                      leases: [
                                          {
                                              lease_id: "lease-one",
                                              agent_id: "one",
                                          },
                                      ],
                                      quotas: [
                                          {
                                              source: "manual",
                                              confidence: "reported",
                                              value: 0,
                                              unit: "percent",
                                              state: "known",
                                              freshness: "stale",
                                          },
                                      ],
                                  },
                                  { id: "other", leases: [], quotas: [] },
                              ],
                          },
                      ],
                  },
              }),
    );
    await page.goto("/login/");
    await page.getByRole("combobox").selectOption("shared");
    await expect(page.locator(".usage-row")).toHaveCount(1);
    await expect(page.locator(".usage-row")).toContainText("0 %");
    await expect(page.locator(".usage-row")).toContainText("已过期");
    await expect(page.getByText(/lease-one/)).toBeVisible();
    await expect(page.getByRole("button", { name: "登记账号" })).toHaveCount(0);
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
    denied = true;
    await page.getByText("刷新记录").click();
    await expect(page.getByRole("alert")).toBeVisible();
    await expect(page.getByText(/lease-one/)).toHaveCount(0);
});

test("本机额度为零、未接入设备与心跳中断", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 760 });
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "甲",
                csrf: "fixture",
                expiresIn: 600,
            },
        }),
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({
            json: {
                role: "admin",
                usageEnabled: true,
                workspaceEnabled: true,
                accountAdmin: true,
                projects: [],
            },
        }),
    );

    let lost = false;
    await page.route("**/api/usage", (r) =>
        r.fulfill({
            json: {
                mode: "isolated",
                generated_at: new Date(1234567890000).toISOString(),
                projects: [],
                devices: {
                    heartbeat: 1234567890,
                    status: lost ? "lost" : "online",
                    execution: lost ? "unknown" : "active",
                    checked: lost ? null : 1234567890,
                    windows: lost
                        ? {}
                        : { "300": { remaining: 0, reset: 1888888888 } },
                    unconnected: ["cloud-01"],
                    remote: [
                        {
                            device: "pc-02",
                            status: "online",
                            execution: "completed",
                            checked: 1234567890,
                            heartbeat: 1234567890,
                            windows: {},
                            identity: "a".repeat(24),
                            account: "plus-2",
                            otherAccounts: ["plus-1"],
                        },
                    ],
                },
            },
        }),
    );
    await page.goto("/login/");
    await page.getByRole("button", { name: "占用与额度" }).click();
    const view = page.locator(".local-device");
    await expect(view).toContainText("任务进行中");
    await expect(view).toContainText("0%");
    await expect(view).toContainText("cloud-01");
    await expect(view).toContainText("pc-02");
    await expect(view).toContainText("账号 plus-2");
    await expect(view).toContainText("当前登录与 plus-1 不同");
    lost = true;
    await page.getByText("刷新记录").click();
    await expect(view).toContainText("心跳中断");
    await expect(view).not.toContainText("0%");
});

test("同一页按服务时间更新同步和项目额度，保留租约及历史零值", async ({
    page,
}) => {
    await page.setViewportSize({ width: 360, height: 780 });
    await page.clock.install({ time: new Date("2030-06-01T00:00:00Z") });
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "甲",
                csrf: "fixture",
                expiresIn: 600,
            },
        }),
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({ json: { role: "leader", usageEnabled: true } }),
    );
    let reads = 0;
    await page.route("**/api/usage", (r) => {
        reads++;
        return r.fulfill({
            json: {
                mode: "isolated",
                generated_at: "2026-02-01T10:00:00Z",
                projects: [
                    {
                        project: "alpha",
                        time: "2026-02-01T09:45:05Z",
                        status: "current",
                        freshness: "fresh",
                        accounts: [
                            {
                                id: "shared",
                                leases: [{ lease_id: "held", agent_id: "one" }],
                                quotas: [
                                    {
                                        source: "meter",
                                        confidence: "measured",
                                        value: 0,
                                        unit: "percent",
                                        state: "known",
                                        freshness: "fresh",
                                        observed_at: "2026-02-01T09:45:04Z",
                                        reset_at: "2026-02-01T10:00:02Z",
                                    },
                                    {
                                        source: "manual",
                                        confidence: "reported",
                                        value: 80,
                                        unit: "tokens",
                                        state: "known",
                                        freshness: "fresh",
                                        observed_at: "2026-02-01T09:45:04Z",
                                    },
                                    {
                                        state: "conflict",
                                        freshness: "fresh",
                                        value: null,
                                        unit: "credits",
                                        observed_at: "2026-02-01T09:45:04Z",
                                    },
                                ],
                            },
                        ],
                    },
                ],
            },
        });
    });
    await page.goto("/login/");
    const panel = page.locator(".usage article");
    const zero = panel
        .locator(".usage-row b")
        .filter({ hasText: "0 %" })
        .locator("..");
    const tokens = panel
        .locator(".usage-row b")
        .filter({ hasText: "80 tokens" })
        .locator("..");
    await expect(zero).toContainText("近期");
    await page.clock.fastForward(3000);
    await expect(zero).toContainText("已过期");
    await expect(zero).toContainText("重置");
    await expect(zero).toContainText("历史");
    await expect(tokens).toContainText("近期");
    await page.clock.fastForward(3000);
    await expect(tokens).toContainText("已过期");
    await expect(panel).toContainText("已同步 · 已过期");
    await expect(panel).toContainText("观测冲突");
    await expect(panel).toContainText("租约 held");
    expect(reads).toBe(1);
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
});

test("设备单窗、读数和心跳分别到期，等待刷新期间不能续期", async ({ page }) => {
    await page.clock.install({ time: new Date("2024-01-01T00:00:00Z") });
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "甲",
                csrf: "fixture",
                expiresIn: 600,
            },
        }),
    );
    await page.route("**/api/access", (r) =>
        r.fulfill({
            json: {
                role: "admin",
                usageEnabled: true,
                workspaceEnabled: true,
                accountAdmin: true,
                projects: [],
            },
        }),
    );
    const now = 1800000000;
    let reads = 0;
    let resume!: () => void;
    const held = new Promise<void>((resolve) => {
        resume = resolve;
    });
    await page.route("**/api/usage", async (r) => {
        if (++reads > 1) await held;
        return r.fulfill({
            json: {
                mode: "isolated",
                generated_at: new Date(now * 1000).toISOString(),
                projects: [],
                devices: {
                    status: "online",
                    execution: "active",
                    heartbeat: now - 52,
                    checked: now - 235,
                    windows: {
                        "300": { remaining: 25, reset: now + 2 },
                        "10080": { remaining: 65, reset: now + 86400 },
                    },
                    remote: [
                        {
                            device: reads === 1 ? "pc-02" : "pc-03",
                            status: "online",
                            execution: "completed",
                            heartbeat: now,
                            checked: now,
                            windows: {
                                "10080": { remaining: 92, reset: now + 86400 },
                            },
                        },
                    ],
                },
            },
        });
    });
    await page.goto("/login/");
    await page.getByRole("button", { name: "占用与额度" }).click();
    const local = page.locator(".device-row").first();
    await expect(local).toContainText("25%");
    await page.clock.fastForward(3000);
    await expect(local).not.toContainText("25%");
    await expect(local).toContainText("65%");
    await page.getByText("刷新记录").click();
    await expect.poll(() => reads).toBe(2);
    await page.clock.fastForward(3000);
    await expect(local).not.toContainText("65%");
    await expect(local).toContainText("任务进行中");
    await page.clock.fastForward(3000);
    await expect(local).toContainText("心跳中断");
    await expect(local).not.toContainText("任务进行中");
    await expect(page.locator(".device-row").last()).toContainText("92%");
    resume();
    await expect(page.locator(".device-row").last()).toContainText("pc-03");
    await expect(local).toContainText("心跳中断", { timeout: 1000 });
    await expect(local).not.toContainText("25%");
});
