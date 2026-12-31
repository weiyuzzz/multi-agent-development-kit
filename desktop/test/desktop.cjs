const { collectorPids } = require('./collector-pids.cjs')
// Default test never selects an account. The opt-in live path uses the caller's CODEX_HOME only.
const assert = require('node:assert/strict')
const { mkdtemp, readFile, writeFile } = require('node:fs/promises')
const { join, resolve } = require('node:path')
const { tmpdir } = require('node:os')
const { spawn } = require('node:child_process')
const { _electron } = require('@playwright/test')
const Ajv = require('ajv/dist/2020')
const validate = new Ajv().compile(require('../../schemas/desktop-diagnostics.schema.json'))
const live = process.argv.includes('--live')

const secondary = process.argv.includes('--secondary')
function launchArgs(work, transfer = false) {
    const entry = transfer ? join(__dirname, 'transfer-window.cjs') : resolve(__dirname, '..')
    return [
        secondary ? join(__dirname, 'secondary.cjs') : entry,
        '--user-data-dir=' + work,
        ...(secondary && transfer ? ['--offline-transfer'] : []),
    ]
}
async function checkDisplay(work, previous = 0) {
    if (!secondary) return
    const log = await readFile(join(work, 'display-check.txt'), 'utf8')
    const observations = log.trim().split('\n')
    assert.ok(observations.every(row => row === 'ok'), 'Window outside secondary work area')
    assert.ok(observations.length > previous, 'Missing new secondary display check')
    console.log('Secondary display bounds checked:', observations.length)
    return observations.length
}

async function archiveValidatorLoaded(client) {
    return client.evaluate(() => {
        const load = process.getBuiltinModule('module').createRequire(process.execPath)
        return Object.keys(load.cache).some(file => file.endsWith('/host/validation.cjs') ||
            file.endsWith('\\host\\validation.cjs'))
    })
}

async function checkLegacy(client, page, work) {
    const file = join(work, 'legacy.json')
    await client.evaluate(({ dialog }, file) => {
        dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [file] })
    }, file)
    const button = page.getByText('读取旧摘要', { exact: true })
    await page.getByText('监控设置').click()
    const stamp = new Date().toISOString()
    const raw = JSON.stringify({
        schema_version: '1.0', account_id: 'offline-alias', confidence: 'high',
        observed_at: stamp, generated_at: stamp, state: 'known', hint: 'pause',
        observation_count: 1, remaining_percent: 0, reset_at: new Date(Date.now() + 5000).toISOString(),
    })
    await writeFile(file, raw, { flag: 'wx' })
    for (let attempt = 0; attempt < 2; attempt++) {
        await button.click()
        await page.getByText(/未分窗 · 历史摘要 0%/).waitFor()
        assert.equal(await readFile(file, 'utf8'), raw)
    }
    const snapshot = () => page.evaluate(async () => (await window.madk.status()).legacy)
    assert.equal(JSON.stringify(await snapshot()).includes('offline-alias'), false)
    await page.getByText(/未分窗 · 历史摘要 无可用读数（已过期）/).waitFor()
    assert.equal((await snapshot()).remaining, null)
    const valid = JSON.stringify({
        ...JSON.parse(raw),
        reset_at: new Date(Date.now() + 60_000).toISOString(),
    })
    const duplicate = valid.slice(0, -1) + ',"remaining_\\u0070ercent":96}'
    for (const invalid of [duplicate, '{']) {
        await writeFile(file, valid)
        await button.click()
        await page.getByText(/未分窗 · 历史摘要 0%/).waitFor()
        await writeFile(file, invalid)
        await button.click()
        await page.getByText(/无法识别这份文件/).waitFor()
        assert.equal(await snapshot(), undefined)
        assert.equal(await page.getByText(/未分窗 · 历史摘要/).count(), 0)
        assert.equal(await readFile(file, 'utf8'), invalid)
    }
    await page.getByText('收起', { exact: true }).click()
    console.log('Legacy summary: read twice, expired and cleared on invalid replacement')
}

// Exercise first use via the real IPC handler, with no usable account in the selected directory.
async function checkFirstConnection(client, page, work) {
    const home = await mkdtemp(join(work, 'empty-'))
    const file = join(work, 'observations.v2.bin')
    await writeFile(join(home, 'config.toml'), '', { flag: 'wx' })
    await writeFile(file, 'damaged', { flag: 'wx' })
    await client.evaluate(({ dialog }, home) => {
        dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [home] })
    }, home)
    assert.equal(await page.evaluate(() => window.madk.choose()), 'storage')
    assert.equal(await archiveValidatorLoaded(client), true)
    assert.equal(await readFile(file, 'utf8'), 'damaged')
    assert.equal(await page.evaluate(async () => (await window.madk.status()).status), 'idle')
}

// Renderer-only expiry signals on an idle instance. No account or binding is created.
async function checkBindingExpiry(client, page) {
    const idle = await page.evaluate(() => window.madk.status())
    const native = await client.browserWindow(page)
    const show = (data) => native.evaluate((win, value) => win.webContents.send('snapshot', value), data)
    const pending = {
        ...idle, status: 'ready', focus: 1, observedAt: Date.now(),
        options: [{ id: 1, note: '' }], bindUntil: Date.now() + 60000,
    }
    try {
        const existing = page.getByRole('button', { name: /确认共用池 1/ })
        const create = page.getByRole('button', { name: '新建独立额度池' })
        await show(pending)
        await existing.waitFor()
        assert.ok(await existing.isEnabled() && await create.isEnabled())
        await show({ ...pending, bindUntil: Date.now() - 1 })
        await page.getByText(/读数已失效/).waitFor()
        assert.ok(await existing.isDisabled() && await create.isDisabled())
        assert.equal(await page.locator('.reading').count(), 0)
        assert.equal(await page.evaluate(async () => (await window.madk.status()).status), 'idle')
        console.log('Offline binding expiry controls passed')
    } finally {
        await show(idle)
        await page.getByText('连接本机 Codex').waitFor()
        await native.dispose()
    }
}

async function run() {
    if (live) assert.ok(process.env.CODEX_HOME, 'Set CODEX_HOME to an authorized instance')
    const work = await mkdtemp(join(tmpdir(), 'madk-ui-'))
    const executablePath = require('electron')
    const args = launchArgs(work)
    const env = { ...process.env }
    delete env.MADK_DESKTOP_HUB_ORIGIN
    delete env.MADK_DESKTOP_HUB_BEARER
    // Isolate this test from any operator settings. The executable intentionally does not exist.
    env.MADK_DESKTOP_LEADER_CLI = join(work, 'madk.exe')
    env.MADK_DESKTOP_TRANSFER_ISSUE = 'one/business#12'
    env.MADK_DESKTOP_TRANSFER_ARGS = JSON.stringify([
        '--project-repository', 'one/control', '--device', 'leader-a', '--baseline', 'b1',
        '--state-dir', work, '--planning', work, '--heartbeat-dir', work, '--quota-snapshot', work,
        '--handoff-id', 'handoff-id', '--to-worker', 'worker-b',
    ])
    if (!live && env.MADK_DESKTOP_NO_TRAY !== '1') {
        const sandbox = await mkdtemp(join(tmpdir(), 'madk-review-'))
        const offline = await _electron.launch({
            executablePath,
            args: launchArgs(sandbox, true),
            env,
            timeout: 45000,
        })
        try {
            const view = await offline.firstWindow()
            view.setDefaultTimeout(10000)
            await view.getByRole('button', { name: '交接核对' }).click()
            await view.getByRole('button', { name: '只读预演' }).click()
            await view.getByText('等待人工确认').waitFor()
            await view.getByText('python -m pytest · passed').waitFor()
            assert.ok(!(await view.locator('body').innerText()).includes('a'.repeat(64)))
            await view.setViewportSize({ width: 680, height: 635 })
            assert.ok(await view.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
            await view.setViewportSize({ width: 1180, height: 760 })
            await view.screenshot({ path: 'test-results/transfer.png', fullPage: true, scale: 'css' })
            await offline.evaluate(({ dialog }) => {
                let count = 0
                dialog.showMessageBox = async (_, options) => {
                    if (options.defaultId !== 0 || options.cancelId !== 0 ||
                        !options.detail.includes('asg_second')) throw Error('Unexpected confirmation')
                    return { response: count++ }
                }
            })
            const submit = view.getByRole('button', { name: '核对并发布交接' })
            await submit.click()
            await view.getByText(/已取消本次确认/).waitFor()
            await view.getByRole('button', { name: '重新预演与回读' }).click()
            await submit.click()
            await view.getByText('已发布并回读').waitFor()
            assert.equal(await submit.count(), 0)
        } finally {
            await offline.close()
            await checkDisplay(sandbox)
        }
    }
    const start = Date.now()
    const client = await _electron.launch({ executablePath, args, env, timeout: 45000 })
    const metrics = () =>
        client.evaluate(({ app }) =>
            app.getAppMetrics().map(({ name, type, pid, memory }) => ({
                name,
                type,
                pid,
                kib: memory.workingSetSize,
            })),
        )
    const collectors = () => collectorPids(client)
    try {
        let page = await client.firstWindow()
        if (env.MADK_DESKTOP_NO_TRAY === '1') {
            assert.equal(await client.evaluate(({ Menu }) =>
                Menu.getApplicationMenu()?.items[0].label), 'MADK')
            if (process.platform !== 'darwin') {
                assert.equal(await client.evaluate(({ BrowserWindow }) =>
                    BrowserWindow.getAllWindows().some((w) => w.isMenuBarVisible())), true)
            }
        }
        page.setDefaultTimeout(25000)
        await page.getByText('连接本机 Codex').waitFor()
        const coldStart = Date.now() - start
        const idle = await metrics()
        assert.equal((await collectors()).length, 0)
        assert.equal(await page.evaluate(() => typeof window.require), 'undefined')
        const report = join(work, 'report.json')
        // Keep real Electron, IPC, files and RPC. Only automate the native picker responses.
        await client.evaluate(({ dialog }, report) => {
            dialog.showSaveDialog = async () => ({ canceled: false, filePath: report })
            dialog.showOpenDialog = async () => ({ canceled: true, filePaths: [] })
        }, report)
        await page.getByText('选择实例目录', { exact: true }).click()
        assert.equal((await collectors()).length, 0)
        await page.setViewportSize({ width: 680, height: 635 })
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        await page.screenshot({ path: 'test-results/narrow.png', fullPage: true, scale: 'css' })
        await page.setViewportSize({ width: 1180, height: 760 })
        await page.screenshot({ path: 'test-results/first-run.png', scale: 'css' })
        await page.getByText('私有 Hub', { exact: true }).click()
        await page.getByText('连接 Hub', { exact: true }).click()
        await page.getByText(/未配置受支持的私有 Hub/).waitFor()
        await page.getByText('本机 Codex', { exact: true }).click()
        assert.equal((await collectors()).length, 0)
        const review = page.getByRole('button', { name: '交接核对', exact: true })
        await review.click()
        await page.getByText('one/business#12', { exact: true }).waitFor()
        await page.getByRole('button', { name: '只读预演' }).click()
        await page.getByText(/未取得有效预演/).waitFor()
        assert.equal(await page.getByText('核对并发布交接').count(), 0)
        assert.equal((await page.locator('body').innerText()).includes(work), false)
        await page.getByText('本机 Codex', { exact: true }).click()
        if (!live) await checkBindingExpiry(client, page)
        let previous
        if (live) {
            await client.evaluate(({ dialog }) => {
                dialog.showOpenDialog = async () => ({
                    canceled: false,
                    filePaths: [process.env.CODEX_HOME],
                })
            })
            await page.getByText('选择实例目录', { exact: true }).click()
            await page
                .locator('article em')
                .filter({ hasText: /已读取|待核对/ })
                .waitFor({ timeout: 35000 })
            await page.getByText('新建独立额度池').waitFor()
            assert.equal(
                await page.evaluate(async () => (await window.madk.status()).quota.length),
                0,
            )
            await page.getByText('新建独立额度池').click()
            await page.locator('.history').waitFor()
            const state = await page.evaluate(async () => {
                const { status, quota, plan, workspace, observedAt, balance } =
                    await window.madk.status()
                return {
                    status,
                    hasBalance: !!balance,
                    periods: quota?.map((q) => q.minutes),
                    hasWorkspace: !!workspace,
                    hasPlan: !!plan,
                    observed: !!observedAt,
                }
            })
            console.log('Native sample (redacted)', state)
            assert.equal(state.status, 'ready')
            assert.equal(
                await page.locator('.reading').count(),
                state.periods.length + Number(state.hasBalance),
            )
            assert.equal(
                await page.getByText('5 小时额度').count(),
                Number(state.periods.includes(300)),
            )
            assert.equal(
                await page.getByText('每周额度').count(),
                Number(state.periods.includes(10080)),
            )
            await page.getByText('添加实例').click()
            assert.equal(await page.locator('.instances button').count(), 1)
            await page.reload()
            await page.getByText('已读取').waitFor()
            const active = await collectors()
            assert.equal(active.length, 1)
            previous = active[0]
        }
        const before = await page.evaluate(async () => {
            const s = await window.madk.status()
            return [s.observedAt, s.scheduled, s.history?.length]
        })
        if (live) {
            await page
                .getByLabel('GitHub Issue 地址')
                .fill('https://github.com/weiyuzzz/multi-agent-development-kit/issues/286')
            await page.getByText('确认关联').click()
            await page.getByText('解除关联').waitFor()
        }
        const panel = client.windows().find(view => view !== page) ||
            await client.waitForEvent('window', { timeout: 10000 })
        await panel.waitForFunction(() => !!window.madk)
        const prepared = await panel.evaluate(() => window.madk.status())
        assert.equal(prepared.display.mode, 'hidden')
        assert.deepEqual(prepared.cards, [])
        assert.equal(await client.evaluate(({ BrowserWindow }) =>
            BrowserWindow.getAllWindows().filter(win => win.isVisible()).length), 1)
        await page.keyboard.press('Control+m')
        await panel.waitForFunction(async () => (await window.madk.status()).display.mode === 'mini')
        panel.setDefaultTimeout(10000)
        await panel.getByText('MADK · 本机').waitFor()
        assert.equal(
            await panel.evaluate(async () => {
                try {
                    await window.madk.refresh()
                    return false
                } catch {
                    return true
                }
            }),
            true,
        )
        assert.equal(
            await panel.evaluate(async () => {
                const s = await window.madk.status()
                try {
                    await window.madk.transfer('preview')
                    return false
                } catch {
                    return !('workspace' in s) && !('task' in s) && !('transferIssue' in s) && s.display.panel
                }
            }),
            true,
        )
        if (live) {
            const pool = panel.getByLabel('查看池 1 的任务')
            const history = panel.getByText('最近观测')
            await pool.focus()
            await history.waitFor()
            await pool.dispatchEvent('mouseover', { bubbles: true })
            await pool.dispatchEvent('mouseout', { bubbles: true })
            await history.waitFor()
            await pool.dispatchEvent('mouseover', { bubbles: true })
            await pool.evaluate((button) => button.blur())
            await history.waitFor()
            await pool.dispatchEvent('mouseout', { bubbles: true })
            await history.waitFor({ state: 'hidden' })
            await pool.focus()
            await history.waitFor()
            const observation = await panel.evaluate(
                async () => (await window.madk.status()).cards[0].windows[0].observedAt,
            )
            assert.equal(observation, before[0])
            await pool.click()
            await page.getByText('解除关联').waitFor()
        } else await panel.screenshot({ path: 'test-results/mini-idle.png', scale: 'css' })
        await page.getByText('监控设置').click()
        await page.getByText('浮窗隐私').click()
        await panel.getByText('已隐藏额度信息').waitFor()
        await review.waitFor({ state: 'hidden' })
        assert.equal(await panel.evaluate(async () => (await window.madk.status()).cards.length), 0)
        await page.getByText('浮窗隐私').click()
        await page.getByText('左侧贴边').click()
        await panel.waitForFunction(
            async () => (await window.madk.status()).display.mode === 'left',
        )
        // Enter the collapsed rail through keyboard focus, not the display IPC.
        const rail = panel.getByLabel('展开额度栏')
        const pin = panel.getByLabel('固定展开')
        const focused = () => panel.evaluate(() => document.activeElement.getAttribute('aria-label'))
        await rail.focus()
        await pin.waitFor()
        assert.equal(await focused(), '打开工作台')
        await panel.keyboard.press('Tab')
        assert.equal(await focused(), '固定展开')
        const leave = () => panel.locator('.glance').dispatchEvent('mouseout', { bubbles: true })
        await leave()
        // Wait beyond the host's 350 ms collapse delay. Focus alone keeps the rail open.
        await panel.waitForTimeout(500)
        assert.equal(await focused(), '固定展开')
        await panel.keyboard.press('Enter')
        await panel.waitForFunction(async () => (await window.madk.status()).display.pinned)
        await panel.keyboard.press('Enter')
        await rail.waitFor()
        // A pointer-only expansion must not focus any control. A keyboard re-entry
        // during the pending collapse should cancel it.
        await rail.dispatchEvent('mouseover', { bubbles: true })
        await pin.waitFor()
        assert.equal(await focused(), null)
        await leave()
        await pin.focus()
        await panel.waitForTimeout(500)
        assert.equal(await focused(), '固定展开')
        await pin.evaluate((button) => button.blur())
        await leave()
        await rail.waitFor()
        if (live) {
            await panel.locator('.dock [data-pool="1"]').focus()
            await panel.getByText('最近观测').waitFor()
            assert.equal(await focused(), '查看池 1 的任务')
        }
        console.log('Keyboard and pointer rail transitions passed')
        await panel.keyboard.press('Escape')
        await panel.waitForFunction(async () => (await window.madk.status()).display.mode === 'hidden')
        assert.deepEqual(await panel.evaluate(async () => (await window.madk.status()).cards), [])
        await page.keyboard.press('Control+m')
        await panel.waitForFunction(async () => (await window.madk.status()).display.mode === 'mini')
        assert.equal(client.windows().length, 2)
        await panel.keyboard.press('Escape')
        await page.waitForFunction(
            async () => (await window.madk.status()).display.mode === 'hidden',
        )
        await page.getByText('收起', { exact: true }).click()
        const after = await page.evaluate(async () => {
            const s = await window.madk.status()
            return [s.observedAt, s.scheduled, s.history?.length]
        })
        assert.deepEqual(after, before)
        if (!live) {
            assert.equal(await archiveValidatorLoaded(client), false)
            await checkFirstConnection(client, page, work)
            await checkLegacy(client, page, work)
            assert.equal((await collectors()).length, 0)
        }
        if (live) await page.getByText('解除关联').click()
        await page.getByText('脱敏诊断', { exact: true }).click()
        await page.getByText('诊断已保存。').waitFor()
        const data = JSON.parse(await readFile(report, 'utf8'))
        assert.ok(validate(data))
        await page.getByText('脱敏诊断', { exact: true }).click()
        await page.getByText('保存失败。', { exact: false }).waitFor()
        assert.deepEqual(JSON.parse(await readFile(report, 'utf8')), data)
        if (env.MADK_DESKTOP_NO_TRAY === '1') {
            assert.equal((await collectors()).length, 0)
            if (process.platform !== 'darwin') {
                const exit = client.waitForEvent('close', { timeout: 15000 })
                // Exercise the native title-bar path. Closing a DevTools target alone
                // does not reliably close the owner's BrowserWindow on Windows.
                await client.evaluate(({ BrowserWindow }) => {
                    const main = BrowserWindow.getAllWindows().find(win => win.isVisible())
                    if (!main) throw Error('Missing visible workbench')
                    setImmediate(() => main.close())
                })
                await exit
            }
            console.log({ tray: false, fallbackMenu: true, diagnostics: data.status })
            return
        }
        const closed = page.waitForEvent('close')
        await client.evaluate(({ BrowserWindow }) =>
            BrowserWindow.getAllWindows()
                .find((win) => win.isVisible())
                .close(),
        )
        await closed
        const reopened = client.waitForEvent('window', { timeout: 30000 })
        const second = spawn(executablePath, args, { windowsHide: true, stdio: 'ignore' })
        const secondExit = new Promise((resolve) => second.once('exit', resolve))
        page = await reopened
        await page.getByText(live ? '已读取' : '连接本机 Codex').waitFor()
        assert.equal(await secondExit, 0)
        assert.equal(
            await client.evaluate(
                ({ BrowserWindow }) =>
                    BrowserWindow.getAllWindows().filter((win) => win.isVisible()).length,
            ),
            1,
        )
        if (live) {
            const active = await collectors()
            assert.equal(active.length, 1)
            assert.equal(active[0], previous)
            await page.getByText('断开', { exact: true }).click()
            await page.getByText('连接本机 Codex').waitFor()
            for (let i = 0; i < 50 && (await collectors()).length; i++)
                await new Promise((r) => setTimeout(r, 100))
        }
        assert.equal((await collectors()).length, 0)
        console.log({
            coldStartMs: coldStart,
            idleKiB: idle.reduce((total, m) => total + m.kib, 0),
            scales: data.displayScales,
            stableCollector: live,
            diagnostics: data.status,
        })
    } finally {
        await client.close()
        await checkDisplay(work)
    }
}
async function main() {
    await run()
    if (!live && process.platform === 'win32' && process.env.MADK_DESKTOP_NO_TRAY !== '1')
        await require('./restart.cjs')(launchArgs, checkDisplay)
}
main().catch((e) => {
    console.error(e.message.slice(0, 450))
    process.exitCode = 1
})
