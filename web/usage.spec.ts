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
                projects: [],
                devices: {
                    heartbeat: 1234567890,
                    status: lost ? "lost" : "online",
                    execution: lost ? "unknown" : "active",
                    checked: null,
                    windows: lost
                        ? {}
                        : { "300": { remaining: 0, reset: 1888888888 } },
                    unconnected: ["cloud-01"],
                    remote: [
                        {
                            device: "pc-02",
                            status: "online",
                            execution: "completed",
                            checked: null,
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
