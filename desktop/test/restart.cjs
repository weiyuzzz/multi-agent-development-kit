// Windows only. Launch the real collector with no installed CLI in its private profile.
const assert = require('node:assert/strict')
const { mkdir, mkdtemp, readFile, writeFile } = require('node:fs/promises')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { setTimeout: sleep } = require('node:timers/promises')
const { _electron } = require('@playwright/test')

// Exercise the real archive after the first selection, without querying an account.
async function verifyFirstSave(client, profile, interrupt) {
    await client.evaluate(({ app, safeStorage }, { profile, entry, interrupt }) => {
        if (app.getPath('userData') !== profile) throw Error('Wrong test instance')
        const load = process.getBuiltinModule('node:module').createRequire(entry)
        const file = load('node:path').join(profile, 'observations.v2.bin')
        if (load('node:fs').existsSync(file) === interrupt) throw Error('Unexpected archive state')
        const store = load('../host/book.cjs').archive(file, safeStorage)
        if (interrupt) {
            store.value.pools.push({ id: 1, proof: 'c'.repeat(64), note: '', history: [] })
            store.save(store.value)
            // The Windows launcher can be a shell. Interrupt only the test app itself.
            setTimeout(() => process.kill(process.pid, 'SIGKILL'), 50)
        } else if (store.value.pools.length !== 1 || store.value.pools[0].proof !== 'c'.repeat(64)) {
            throw Error('Missing original pool')
        }
    }, { profile, entry: __filename, interrupt })
}

async function waitForExit(pid, name, timeout) {
    assert.ok(Number.isSafeInteger(pid) && pid > 0)
    const deadline = performance.now() + timeout
    do {
        try {
            process.kill(pid, 0) // Existence probe only.
        } catch (error) {
            if (error.code === 'ESRCH') return
            throw error
        }
        await sleep(50)
    } while (performance.now() < deadline)
    throw Error(name + ' still running after ' + timeout + ' ms')
}

// A renderer clock correction must neither enable refresh nor restart its countdown.
async function checkRefresh(page) {
    const remaining = () => page.evaluate(async () => (await window.madk.status()).refreshInMs)
    const button = page.getByRole('button', { name: /^刷新/ })
    const initial = await remaining()
    assert.ok(initial > 0 && initial <= 60000)
    await page.evaluate(() => {
        const wall = Date.now
        Date.now = () => wall() + 3600000
    })
    const label = await button.innerText()
    await page.waitForFunction((old) =>
        Array.from(document.querySelectorAll('button')).some(
            (b) => b.innerText.startsWith('刷新') && b.innerText !== old,
        ), label)
    assert.ok(await button.isDisabled())
    await page.reload()
    await page.getByText(/未找到 Codex 桌面端附带的命令行工具/).waitFor()
    assert.ok(await button.isDisabled())
    assert.ok((await remaining()) < initial)
}

module.exports = async function verifyRestarts(launchArgs, checkDisplay) {
    assert.equal(process.platform, 'win32')
    await exerciseProfile(launchArgs, checkDisplay, false)
    await exerciseProfile(launchArgs, checkDisplay, true)
}

async function exerciseProfile(launchArgs, checkDisplay, placeholder) {
    const root = await mkdtemp(join(tmpdir(), 'madk-restart-'))
    const profile = join(root, 'profile')
    const home = join(root, 'instance')
    await mkdir(profile)
    // An existing but uninitialized file used to bypass the first-save guard.
    if (placeholder) await writeFile(join(profile, 'Local State'), ' '.repeat(1024) + '{}', { flag: 'wx' })
    await mkdir(home)
    await writeFile(join(home, 'config.toml'), '', { flag: 'wx' })
    const env = {
        SYSTEMROOT: process.env.SYSTEMROOT, HOME: root, USERPROFILE: root, APPDATA: root,
        LOCALAPPDATA: root, PATH: root, TEMP: root, TMP: root, CODEX_HOME: home,
        MADK_DESKTOP_NO_TRAY: '1',
    }
    let displayChecks = 0
    const modes = placeholder ? ['interrupt', 'close'] : ['interrupt', 'close', 'quit']
    for (const mode of modes) {
        const marker = join(root, mode + '.txt')
        const client = await _electron.launch({
            executablePath: require('electron'), args: launchArgs(profile), env, timeout: 45000,
        })
        const launcher = client.process()
        try {
            const page = await client.firstWindow()
            page.setDefaultTimeout(25000)
            const collectors = () => client.evaluate(({ app }) =>
                app.getAppMetrics().filter(m => m.name === 'MADK Observer').map(m => m.pid))
            await page.getByText('连接本机 Codex').waitFor()
            assert.deepEqual(await collectors(), [])
            assert.equal(await page.evaluate(async () => (await window.madk.status()).status), 'idle')
            const mainPid = await client.evaluate(({ app, dialog }, { root, profile, home, marker }) => {
                if (process.env.LOCALAPPDATA !== root || app.getPath('userData') !== profile)
                    throw Error('Expected isolated Windows profile')
                dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [home] })
                app.once('quit', (_, code) => {
                    const data = JSON.stringify({ time: Date.now(), code })
                    process.getBuiltinModule('fs').writeFileSync(marker, data, { flag: 'wx' })
                })
                return process.pid
            }, { root, profile, home, marker })
            if (mode === 'close') {
                // Check before reconnecting: a missing file must not pass as a new empty book.
                await verifyFirstSave(client, profile, false)
                console.log('Encrypted first save reopened after interruption', { placeholder })
            }
            await page.getByText('选择实例目录', { exact: true }).click()
            await page.getByText(/未找到 Codex 桌面端附带的命令行工具/).waitFor()
            if (mode === 'close' && !placeholder) await checkRefresh(page)
            const pids = await collectors()
            assert.equal(pids.length, 1)
            assert.notEqual(pids[0], mainPid)
            if (mode === 'quit') await page.getByText('监控设置').click()
            const start = Date.now()
            let launcherMs
            launcher.once('exit', () => { launcherMs = Date.now() - start })
            if (mode === 'interrupt') {
                await verifyFirstSave(client, profile, true)
            } else if (mode === 'close') {
                await client.evaluate(({ BrowserWindow }) => {
                    const main = BrowserWindow.getAllWindows().find(win => win.isVisible())
                    if (!main) throw Error('Missing main window')
                    setImmediate(() => main.close())
                })
            } else {
                await page.getByRole('button', { name: '退出监控' })
                    .evaluate(button => { setTimeout(() => button.click(), 0) })
            }
            await waitForExit(mainPid, 'Desktop', 15000)
            const elapsed = Date.now() - start
            await waitForExit(pids[0], 'MADK Observer', 5000)
            if (mode === 'interrupt') {
                await assert.rejects(readFile(marker), { code: 'ENOENT' })
            } else {
                const { time, code } = JSON.parse(await readFile(marker, 'utf8'))
                assert.equal(code, 0)
                const quit = time - start
                assert.ok(quit >= 0 && quit <= elapsed)
                console.log('MADK quit event:', mode, quit, 'ms')
            }
            console.log('MADK process exit:', mode, elapsed, 'ms, observer stopped')
            if (launcherMs === undefined) await waitForExit(launcher.pid, 'Launcher', 15000)
            console.log('Launcher exit (ms):', launcherMs ?? Date.now() - start)
            displayChecks = await checkDisplay(profile, displayChecks)
        } finally {
            if (launcher.exitCode === null && launcher.signalCode === null) await client.close()
        }
    }
}
