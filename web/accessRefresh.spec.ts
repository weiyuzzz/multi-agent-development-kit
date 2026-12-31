import { expect, test, type Page, type Route } from "@playwright/test";

const member = {
    role: "worker",
    projects: [{ id: "alpha", name: "示例小组", memberCount: 3 }],
    workspaceEnabled: true,
};
const login = "使用组织账号登录";

async function start(page: Page, access: (route: Route) => Promise<void>) {
    await page.clock.install();
    await page.route("**/auth/session", (r) =>
        r.fulfill({
            json: {
                authenticated: true,
                name: "本机成员",
                csrf: "original",
                expiresIn: 600,
            },
        }),
    );
    await page.route("**/api/access", access);
    await page.goto("/login/");
    await expect(page.getByRole("navigation")).toBeVisible();
}

async function hidden(page: Page, value: boolean) {
    await page.evaluate((v) => {
        Object.defineProperty(document, "hidden", {
            configurable: true,
            value: v,
        });
        document.dispatchEvent(new Event("visibilitychange"));
    }, value);
}

test("可见时五秒复查原会话，换登录时清空且不退出新会话", async ({ page }) => {
    const calls: string[] = [];
    page.on("request", (r) => {
        if (r.method() === "POST") calls.push("write");
    });
    await start(page, async (r) => {
        calls.push(r.request().headers()["x-madk-csrf"] ?? "none");
        if (calls.length === 1) await r.fulfill({ json: member });
        else await r.fulfill({ status: 401 });
    });
    await page.clock.fastForward(5100);
    await expect(page.getByRole("button", { name: login })).toBeVisible();
    await expect(page.getByText("示例小组")).toHaveCount(0);
    await page.clock.fastForward(15000);
    expect(calls).toEqual(["original", "original"]);
});

test("隐藏时停查，切回先遮住项目再核对，迟到结果不恢复旧项目", async ({
    page,
}) => {
    let count = 0;
    let stale!: Route, fresh!: Route;
    await start(page, async (r) => {
        count++;
        if (count === 1) await r.fulfill({ json: member });
        else if (count === 2) stale = r;
        else fresh = r;
    });
    await page.clock.fastForward(5100);
    await expect.poll(() => count).toBe(2);
    await hidden(page, true);
    await expect(page.getByText("示例小组")).toBeHidden();
    await page.clock.fastForward(65000);
    expect(count).toBe(2);
    await hidden(page, false);
    await expect.poll(() => count).toBe(3);
    await expect(page.getByRole("navigation")).toBeHidden();
    await fresh.fulfill({ json: { ...member, projects: [] } });
    await expect(page.getByText("暂无可见项目。")).toBeVisible();
    await stale.fulfill({ json: member });
    await expect(page.getByText("示例小组")).toHaveCount(0);
    expect(count).toBe(3);
});

test("复查没有响应时清空，下一次可恢复，不叠加复查", async ({ page }) => {
    let count = 0;
    await start(page, async (r) => {
        count++;
        if (count !== 2) await r.fulfill({ json: member });
    });
    await page.clock.fastForward(5100);
    await expect.poll(() => count).toBe(2);
    await page.clock.fastForward(5100);
    await expect(page.getByRole("navigation")).toHaveCount(0);
    await expect(page.getByText("示例小组")).toHaveCount(0);
    expect(count).toBe(2);
    await page.clock.fastForward(5100);
    await expect(page.getByText("示例小组")).toBeVisible();
    expect(count).toBe(3);
});

test("管理员切回时保留同一授权的确认框，失权后清除且没有写入", async ({
    page,
}) => {
    let count = 0,
        writes = 0;
    let resume!: Route;
    const admin = { role: "admin", accountAdmin: true, projects: [] };
    await page.route("**/api/accounts", (r) =>
        r.fulfill({ json: { accounts: [], audit: [], version: 0 } }),
    );
    await page.route("**/api/access-log", (r) => {
        if (r.request().method() === "POST") writes++;
        return r.fulfill({
            json: {
                records: [],
                targets: [{ actor: "reader", revoked: false }],
            },
        });
    });
    await start(page, async (r) => {
        count++;
        if (count === 1) await r.fulfill({ json: admin });
        else if (count === 2) resume = r;
        else await r.fulfill({ status: 403 });
    });
    const button = (name: string) =>
        page.getByRole("button", { name, exact: true });
    await button("访问审计").click();
    await button("撤销访问").click();
    await expect(button("确认变更")).toBeVisible();
    await hidden(page, true);
    await hidden(page, false);
    await expect.poll(() => count).toBe(2);
    await expect(button("确认变更")).toBeHidden();
    await resume.fulfill({ json: admin });
    await expect(button("确认变更")).toBeVisible();
    await page.clock.fastForward(5100);
    await expect(button(login)).toBeVisible();
    await expect(page.getByText("reader")).toHaveCount(0);
    expect(writes).toBe(0);
});

test("项目编辑原生对话框在复查期间隐藏，同范围恢复草稿", async ({ page }) => {
    const admin = { role: "admin", accountAdmin: true, projects: [] };
    const catalog = {
        mode: "isolated",
        version: 1,
        accounts: [],
        audit: [],
        projects: [
            {
                id: "one",
                name: "项目甲",
                members: {},
                leader: null,
                repos: ["team/web"],
            },
        ],
    };
    let pending!: Route;
    let count = 0;
    let writes = 0;
    for (const path of ["accounts", "registry"]) {
        await page.route("**/api/" + path, (r) => {
            if (r.request().method() === "POST") writes++;
            return r.fulfill({ json: catalog });
        });
    }
    await start(page, async (r) => {
        if (++count === 1) await r.fulfill({ json: admin });
        else pending = r;
    });
    await page.getByRole("button", { name: "项目", exact: true }).click();
    await page.getByText("修改配置").click();
    const input = page.getByLabel("项目名称");
    await input.fill("未保存");
    await hidden(page, true);
    await hidden(page, false);
    await expect.poll(() => count).toBe(2);
    await expect(page.locator("dialog[open]")).toBeHidden();
    await pending.fulfill({ json: admin });
    await expect(input).toBeVisible();
    await expect(input).toHaveValue("未保存");
    await page.getByRole("button", { name: "核对配置" }).click();
    await expect(page.getByRole("button", { name: "确认保存" })).toBeVisible();
    await page.clock.fastForward(5100);
    await expect.poll(() => count).toBe(3);
    await pending.fulfill({ status: 403 });
    await expect(page.locator("dialog")).toHaveCount(0);
    expect(writes).toBe(0);
});
