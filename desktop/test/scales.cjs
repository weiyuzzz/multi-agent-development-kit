// Opt-in Windows test. Position hidden windows once, then let the app handle every resize.
const assert = require('node:assert/strict')
const { mkdtemp, readFile } = require('node:fs/promises')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const { inside } = require('./secondary-layout.cjs')

if (process.versions.electron) {
    const { app, screen } = require('electron')
    app.on('browser-window-created', (_, win) => {
        const target = screen.getAllDisplays().find(d => d.id !== screen.getPrimaryDisplay().id)
        if (!target) return app.exit(2)
        const area = target.workArea
        const rect = win.getBounds()
        // Keep the initial native height, even when too tall for the work area.
        win.setBounds({
            x: area.x + 12,
            y: area.y + 10,
            width: Math.min(area.width - 24, rect.width),
            height: rect.height,
        })
        win.on('show', () => {
            if (!inside(win.getBounds(), area)) {
                require('node:fs').writeFileSync(
                    join(tmpdir(), 'outside.json'),
                    JSON.stringify({ area, bounds: win.getBounds() }),
                )
                app.exit(2)
            }
        })
    })
    require('../host/main.cjs')
} else {
    run().catch(error => {
        console.error(error)
        process.exitCode = 1
    })
}

async function run() {
    assert.equal(process.platform, 'win32')
    for (const scale of [2, 1.75, 1.5, 1.25, 1]) {
        for (const noTray of [false, true]) await check(scale, noTray)
    }
}

async function check(scale, noTray) {
    const { _electron } = require('@playwright/test')
    const root = await mkdtemp(join(tmpdir(), 'madk-scale-'))
    const client = await _electron.launch({
        executablePath: require('electron'),
        args: ['--force-device-scale-factor=' + scale, __filename, '--user-data-dir=' + root],
        env: {
            SYSTEMROOT: process.env.SYSTEMROOT, HOME: root, USERPROFILE: root, APPDATA: root,
            LOCALAPPDATA: root, PATH: root, TEMP: root, TMP: root, CODEX_HOME: root,
            MADK_DESKTOP_NO_TRAY: noTray ? '1' : '0',
        },
    })
    try {
        const page = await client.firstWindow()
        page.setDefaultTimeout(8000)
        await page.getByText('连接本机 Codex').waitFor()
        const inspect = async (mode, count) => {
            const read = () => client.evaluate(({ app, screen, BrowserWindow }) => {
                const side = screen.getAllDisplays().find(d => d.id !== screen.getPrimaryDisplay().id)
                const windows = BrowserWindow.getAllWindows().filter(win => win.isVisible())
                return {
                    area: side.workArea, scale: side.scaleFactor,
                    bounds: windows.map(win => win.getBounds()),
                    collecting: app.getAppMetrics().some(m => m.name === 'MADK Observer'),
                }
            })
            let result = await read()
            for (let i = 0; i < 100 && result.bounds.length !== count; i++) {
                await page.waitForTimeout(50)
                result = await read()
            }
            assert.equal(result.scale, scale)
            assert.equal(result.collecting, false)
            assert.equal(result.bounds.length, count)
            for (const rect of result.bounds)
                assert.ok(inside(rect, result.area), JSON.stringify({ mode, result }))
            return result
        }
        const initial = await inspect('main', 1)
        assert.equal(await page.evaluate(() => devicePixelRatio), scale)
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        // Exercise the real recovery listener with a hidden, partly off-screen workbench.
        const recovered = await client.evaluate(({ BrowserWindow, screen }, area) => {
            const win = BrowserWindow.getAllWindows().find(w => w.isVisible())
            win.hide()
            const rect = win.getBounds()
            win.setBounds({ ...rect, y: area.y + area.height - Math.floor(rect.height * 0.75) })
            const before = win.getBounds()
            screen.emit('display-metrics-changed')
            const after = win.getBounds()
            return { before, after }
        }, initial.area)
        assert.ok(!inside(recovered.before, initial.area))
        assert.ok(inside(recovered.after, initial.area))
        await (await client.browserWindow(page)).evaluate(win => win.showInactive())
        const panel = client.windows().find(w => w !== page) ||
            await client.waitForEvent('window', { timeout: 10000 })
        panel.setDefaultTimeout(8000)
        await panel.waitForFunction(() => !!window.madk)
        await panel.emulateMedia({ reducedMotion: 'reduce' })
        await page.keyboard.press('Control+m')
        await panel.getByText('MADK · 本机').waitFor()
        await inspect('mini', 2)
        await page.getByText('监控设置').click()
        for (const name of ['左侧贴边', '右侧贴边']) {
            await page.getByText(name).click()
            const rail = panel.getByLabel('展开额度栏')
            await rail.waitFor()
            const { area, bounds } = await inspect(name, 2)
            const dock = bounds.find(rect => rect.width < 100)
            assert.ok(dock)
            const gap = name === '左侧贴边'
                ? dock.x - area.x
                : area.x + area.width - dock.x - dock.width
            assert.ok(gap <= 2)
            await rail.focus()
            await panel.getByLabel('固定展开').waitFor()
            await inspect(name + '展开', 2)
            assert.equal(
                await panel.evaluate(() => document.activeElement.getAttribute('aria-label')),
                '打开工作台',
            )
            assert.equal(await panel.evaluate(() => document.getAnimations().length), 0)
            await panel.keyboard.press('Escape')
            await page.waitForFunction(async () => (await window.madk.status()).display.mode === 'hidden')
        }
        await inspect('hidden', 1)
        console.log(JSON.stringify({ scale, noTray, area: initial.area, main: initial.bounds[0] }))
    } catch (error) {
        const bounds = await readFile(join(root, 'outside.json'), 'utf8').catch(() => '')
        console.error({ scale, noTray, bounds })
        throw error
    } finally {
        await client.close()
    }
}
