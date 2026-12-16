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
