import { expect, test } from "@playwright/test";

test("独立入口不会发起本机配对，登录只跳转到身份服务", async ({ page }) => {
    const calls: string[] = [];
    page.on("request", (r) => {
        if (r.url().includes("/v1/")) calls.push(r.url());
    });
    await page.route("**/auth/session", (r) =>
        r.fulfill({ status: 401, json: { authenticated: false } }),
    );
    await page.route("**/auth/login", (r) =>
        r.fulfill({ json: { location: "https://identity.invalid/authorize" } }),
    );
    await page.route("https://identity.invalid/authorize", (r) =>
        r.fulfill({ body: "isolated provider" }),
    );
    await page.goto("/login/");
    await page.getByRole("button", { name: "使用组织账号登录" }).click();
    await expect(page).toHaveURL("https://identity.invalid/authorize");
    expect(calls).toEqual([]);
});

test("移动端个人状态，退出需服务端确认", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 760 });
    let active = true;
    let first = true;
    await page.route("**/auth/session", (r) =>
        r.fulfill(
            active
                ? {
                      json: {
                          authenticated: true,
                          name: "测试成员",
                          csrf: "fixture",
                          expiresIn: 60,
                      },
                  }
                : { status: 401, json: { authenticated: false } },
        ),
    );
    await page.route("**/auth/logout", (r) => {
        expect(r.request().headers()["x-madk-csrf"]).toBe("fixture");
        if (first) {
            first = false;
            return r.fulfill({ status: 503 });
        }
        active = false;
        return r.fulfill({ json: { authenticated: false } });
    });
    await page.goto("/login/");
    await expect(page.getByText("测试成员")).toBeVisible();
    expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(360);
    const logout = page.getByRole("button", { name: "退出 MADK" });
    await logout.click();
    await expect(page.getByRole("alert")).toContainText("退出未确认");
    await logout.click();
    await expect(
        page.getByRole("button", { name: "使用组织账号登录" }),
    ).toBeVisible();
    await expect(page.getByText("测试成员")).toHaveCount(0);
});

test("登录失败和限速提示", async ({ page }) => {
    await page.route("**/auth/session", (r) => r.fulfill({ status: 401 }));
    await page.route("**/auth/login", (r) => r.fulfill({ status: 429 }));
    await page.goto("/login/?failed=1");
    await expect(page.getByRole("alert")).toContainText("登录未完成");
    await page.getByRole("button", { name: "使用组织账号登录" }).click();
    await expect(page.getByRole("alert")).toContainText("请求过多");
});

test("生产登录包在严格内容安全策略下可用", async ({ page }) => {
    const { existsSync } = await import("node:fs");
    const base = "https://login.invalid";
    const dir = "dist/login";
    test.skip(!existsSync(dir + "/index.html"), "请先运行 npm run build");
    await page.route(base + "/**", async (route) => {
        const path = new URL(route.request().url()).pathname;
        if (path === "/login") {
            return route.fulfill({
                path: dir + "/index.html",
                headers: {
                    "Content-Security-Policy":
                        "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
                },
            });
        }
        if (/^\/assets\/[\w.-]+$/.test(path))
            return route.fulfill({ path: dir + path });
        if (path === "/auth/session") return route.fulfill({ status: 401 });
        return route.abort();
    });
    await page.goto(base + "/login");
    await expect(
        page.getByRole("button", { name: "使用组织账号登录" }),
    ).toBeEnabled();
    await expect
        .poll(() =>
            page
                .locator("img")
                .evaluate((el: HTMLImageElement) => el.naturalWidth),
        )
        .toBeGreaterThan(0);
});
