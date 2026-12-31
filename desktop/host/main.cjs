const {
    app,
    BrowserWindow,
    Menu,
    Tray,
    dialog,
    ipcMain,
    nativeImage,
    safeStorage,
    nativeTheme,
    screen,
    session,
    utilityProcess,
} = require('electron')
const { join, isAbsolute } = require('node:path')
const { pathToFileURL } = require('node:url')
const { release, homedir } = require('node:os')
const { lstat, writeFile, readFile } = require('node:fs/promises')
const { diagnostics } = require('./monitor.cjs')
const { legacySummary, legacyView } = require('./legacy.cjs')
let book, legacy, glance
const { createPanel } = require('./panel.cjs')
const { fitWorkbench } = require('./work-area.cjs')
const { createHub, endpoint } = require('./hub.cjs')
const { reviewer, launchOptions } = require('./transfer.cjs')
const transferConfig = launchOptions(process.env)
const transfer = reviewer(transferConfig, async (view) => {
    const owner = window
    const answer = await dialog.showMessageBox(owner, {
        type: 'question',
        title: 'Leader · 核对交接',
        message: view.status === 'repair' ? '修复同一次发布？' : '发布这次交接？',
        detail: [view.project, view.issue + ' → ' + view.worker, view.assignment_id, view.checkpoint,
            '仅发布派单记录。不会释放执行权或启动 Worker。'].join('\n'),
        buttons: ['取消', '确认发布'],
        defaultId: 0,
        cancelId: 0,
    })
    return answer.response === 1 && owner === window && !quitting && !!transferIssue()
})
function transferIssue() {
    if (!transferConfig || transferConfig.invalid) return
    const current = glance?.state(false, snapshot.focus)
    if (!current || current.display.privacy) return
    const task = current.task
    if (task && task.project + '#' + task.number !== transferConfig.issue) return
    return transferConfig.issue
}
const hubOrigin = process.env.MADK_DESKTOP_HUB_ORIGIN
const hubSecret = process.env.MADK_DESKTOP_HUB_BEARER
delete process.env.MADK_DESKTOP_HUB_BEARER
delete process.env.MADK_DESKTOP_HUB_ORIGIN
let hub,
    hubState = { status: 'disabled' }

const entry = join(__dirname, '..', 'dist', 'index.html')
const url = pathToFileURL(entry).href
const defaultHome = process.env.CODEX_HOME || join(homedir(), '.codex')
let window,
    tray,
    service,
    generation = 0,
    quitting = false,
    busy = false
let snapshot = { status: 'idle' },
    glass = false
function canUseGlass() {
    return (
        process.platform === 'win32' &&
        Number(release().split('.')[2]) >= 22621 &&
        !nativeTheme.prefersReducedTransparency &&
        !nativeTheme.shouldUseHighContrastColors &&
        !nativeTheme.inForcedColorsMode &&
        !process.env.SESSIONNAME?.startsWith('RDP-')
    )
}
function state() {
    legacy = legacyView(legacy)
    const { refreshAt, ...view } = snapshot
    const refreshInMs = Math.max(0, (refreshAt || 0) - performance.now())
    return {
        ...view,
        refreshInMs,
        transferIssue: transferIssue(),
        legacy,
        hub: hubState,
        glass,
        canUseGlass: canUseGlass(),
        ...glance?.state(false, snapshot.focus),
    }
}
function publish(newSnapshot) {
    snapshot = newSnapshot
    if (quitting) return
    if (!transferIssue()) transfer.clear()
    glance?.render(book?.rows() || [])
    if (window && !window.isDestroyed()) window.webContents.send('snapshot', state())
}
function updateMaterial(enabled) {
    glass = enabled && canUseGlass()
    if (window && !window.isDestroyed()) {
        try {
            window.setBackgroundMaterial(glass ? 'mica' : 'none')
        } catch {
            glass = false
        }
        window.setBackgroundColor(glass ? '#00000000' : '#0b111b')
    }
    publish(snapshot)
}
function open() {
    if (!window || window.isDestroyed()) {
        window = new BrowserWindow({
            icon: join(__dirname, '..', 'dist', 'madk.ico'),
            width: 1180,
            height: 760,
            show: false,
            backgroundColor: '#0b111b',
            autoHideMenuBar: Boolean(tray),
            webPreferences: {
                preload: join(__dirname, 'preload.cjs'),
                sandbox: true,
                contextIsolation: true,
                nodeIntegration: false,
                webviewTag: false,
                devTools: !app.isPackaged,
            },
        })
        if (process.platform !== 'darwin') {
            if (tray) window.removeMenu()
            else window.setMenuBarVisibility(true)
        }
        window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
        window.webContents.on('will-navigate', (e) => e.preventDefault())
        window.webContents.on('did-start-navigation', transfer.clear)
        window.on('closed', () => {
            transfer.clear()
            window = undefined
            if (!tray && !quitting && process.platform !== 'darwin') app.quit()
        })
        const owner = window
        let displayId
        function fit() {
            if (owner.isDestroyed()) return
            displayId = screen.getDisplayMatching(owner.getBounds()).id
            fitWorkbench(owner, screen)
        }
        owner.on('moved', () => {
            if (screen.getDisplayMatching(owner.getBounds()).id !== displayId) fit()
        })
        owner.on('restore', fit)
        owner.on('unmaximize', fit)
        window.once('ready-to-show', () => {
            fit()
            updateMaterial(glass)
            window?.show()
            setImmediate(() => {
                if (quitting || !window || window.isDestroyed()) return
                try {
                    glance.prepare()
                } catch {
                    // Optional warm-up must not bring down the workbench. Retry on demand.
                }
            })
        })
        window.loadFile(entry)
        return
    }
    if (window.isMinimized()) window.restore()
    fitWorkbench(window, screen)
    window.show()
    window.focus()
}
function stop() {
    generation++
    const previous = book
    book = undefined
    legacy = undefined
    if (previous) {
        try {
            for (const item of previous.view().instances) previous.remove(item.id)
        } catch {
            /* An archive failure must never prevent shutdown. */
        }
    }
    if (service) {
        const old = service
        service = undefined
        old.postMessage({ action: 'stop' })
        const timer = setTimeout(() => old.kill(), 1500)
        timer.unref()
        old.once('exit', () => clearTimeout(timer))
    }
    publish({ status: 'idle' })
}
async function start(home, canceled) {
    if (!service) {
        // Load archive validators only on first use, before starting the observer.
        const { archive, createBook } = require('./book.cjs')
        const local = archive(
            join(app.getPath('userData'), 'observations.v2.bin'),
            safeStorage,
            join(app.getPath('userData'), 'observations.v1.bin'),
        )
        if (prepareProfile) {
            const result = await prepareProfile(safeStorage, local.reopened, canceled)
            if (canceled()) return 'cancel'
            if (result === 'restart') return 'profileRestart'
            if (result !== 'ready') return 'cancel'
        }
        book = createBook(local)
        const processEnv = {}
        for (const k of [
            'USERPROFILE',
            'HOME',
            'APPDATA',
            'LOCALAPPDATA',
            'SYSTEMROOT',
            'TEMP',
            'TMP',
            'PATH',
            'PROGRAMFILES',
            'COMSPEC',
            'PATHEXT',
        ]) {
            if (process.env[k]) processEnv[k] = process.env[k]
        }
        const child = utilityProcess.fork(join(__dirname, 'service.cjs'), [], {
            env: processEnv,
            serviceName: 'MADK Observer',
            stdio: 'ignore',
        })
        service = child
        child.on('message', ({ generation: id, ...result }) => {
            if (child !== service) return
            try {
                book.observe(id, result)
                publish(book.view())
            } catch {
                stop()
                publish({ status: 'storage' })
            }
        })
        child.once('exit', () => {
            if (child !== service) return
            service = undefined
            stop()
            publish({ status: 'disconnected' })
        })
    }
    const selection = book.add(home.toLowerCase())
    if (selection.retired) service.postMessage({ action: 'remove', id: selection.retired })
    generation++
    publish(book.view())
    if (!selection.exists)
        service.postMessage({
            action: 'select',
            selection: {
                home,
                generation: selection.id,
                key: book.key,
                adaptive: process.env.MADK_DESKTOP_ADAPTIVE === '1',
            },
        })
}
async function choose() {
    const revision = generation
    const canceled = () => quitting || revision !== generation
    const result = await dialog.showOpenDialog(window, {
        title: '选择已获准的 Codex 实例目录（CODEX_HOME）',
        defaultPath: defaultHome,
        properties: ['openDirectory', 'dontAddToRecent'],
        buttonLabel: '允许读取工作区与额度',
    })
    if (result.canceled || canceled()) return 'cancel'
    const [home] = result.filePaths
    if (
        !isAbsolute(home) ||
        home.startsWith('\\\\') ||
        !(await lstat(home)).isDirectory() ||
        !(await lstat(join(home, 'config.toml'))).isFile()
    ) {
        return 'invalid'
    }
    if (canceled()) return 'cancel'
    try {
        return (await start(home, canceled)) ?? 'selected'
    } catch {
        stop()
        return 'storage'
    }
}
async function diagnose() {
    const result = await dialog.showSaveDialog(window, {
        title: '保存脱敏诊断（不含身份、路径、额度值）',
        defaultPath: 'madk-diagnostics.json',
        filters: [{ name: 'JSON', extensions: ['json'] }],
    })
    if (result.canceled || !result.filePath) return 'cancel'
    const data = diagnostics(snapshot, app.getVersion(), process.platform, screen.getAllDisplays())
    await writeFile(result.filePath, JSON.stringify(data, null, 2) + '\n', {
        flag: 'wx',
        mode: 0o600,
    })
    return 'saved'
}
async function readLegacy() {
    const result = await dialog.showOpenDialog(window, {
        title: '只读旧版单百分比摘要',
        properties: ['openFile', 'dontAddToRecent'],
        filters: [{ name: 'JSON', extensions: ['json'] }],
    })
    if (result.canceled) return 'cancel'
    // A failed replacement must not leave a different file's value on screen.
    legacy = undefined
    publish(snapshot)
    const path = result.filePaths[0]
    const stat = await lstat(path)
    if (!stat.isFile() || stat.size > 65536) return 'badLegacy'
    const entry = legacySummary(JSON.parse(await readFile(path, 'utf8')))
    if (!entry) return 'badLegacy'
    legacy = entry
    publish(snapshot)
}
async function handle(event, action, input) {
    const fromPanel = glance?.isPanel(event.sender)
    if (
        (!fromPanel && (!window || event.sender !== window.webContents)) ||
        event.senderFrame !== event.sender.mainFrame ||
        event.senderFrame.url !== url
    ) {
        throw Error('Untrusted view')
    }
    if (action === 'status') return fromPanel ? glance.state(true) : state()
    if (action === 'display') return busy ? 'busy' : glance.toggle(input, fromPanel)
    if (fromPanel) throw Error('Unsupported panel request')
    if (action === 'transfer') {
        if (input?.action === 'clear') return transfer.clear()
        if (!transferIssue() || quitting || busy) return { status: 'unavailable' }
        return transfer.request(input?.action, input?.ticket)
    }
    if (action === 'quit') return app.quit()
    if (busy) return 'busy'
    busy = true
    try {
        switch (action) {
            case 'hub':
                if (input === 'disconnect') {
                    hub?.stop()
                    return
                }
                if (input !== 'connect' || !hubOrigin) return 'noHub'
                try {
                    endpoint(hubOrigin)
                } catch {
                    return 'noHub'
                }
                if (!hub)
                    hub = createHub({
                        origin: hubOrigin,
                        secret: hubSecret,
                        send: (next) => {
                            hubState = next
                            publish(snapshot)
                        },
                    })
                void hub.start()
                return
            case 'task':
            case 'visit':
                return await glance.task(action, input, snapshot.focus)
            case 'refresh':
                service?.postMessage({ action: 'refresh', id: snapshot.focus })
                return
            case 'unlink':
                if (!book || snapshot.instances.length === 1) return stop()
                service.postMessage({ action: 'remove', id: snapshot.focus })
                book.remove(snapshot.focus)
                return publish(book.view())
            case 'bind':
                if (!book?.bind(input.id, input.pool, input.at)) return 'stale'
                return publish(book.view())
            case 'note':
                if (!book?.note(input.id, input.note)) return 'stale'
                return publish(book.view())
            case 'focus':
                if (!book?.focus(input)) return 'stale'
                return publish(book.view())
            case 'legacy':
                return await readLegacy()
            case 'choose':
                return await choose()
            case 'diagnose':
                return await diagnose()
            case 'glass':
                return updateMaterial(!glass)
            default:
                throw Error('Unsupported request')
        }
    } catch {
        if (action === 'legacy') return 'badLegacy'
        if (['unlink', 'note', 'bind'].includes(action)) {
            stop()
            return 'storage'
        }
        return action === 'choose' ? 'invalid' : 'failed'
    } finally {
        busy = false
    }
}
function icon() {
    const pixels = require('./icon.cjs')(32)
    return nativeImage.createFromBitmap(pixels, { width: 32, height: 32 })
}
async function restoreObservations() {
    const answer = await dialog.showMessageBox({
        type: 'question',
        message: '恢复上一版加密观测记录？',
        detail: '请先断开全部实例，并单独保留原文件。只在当前文件不存在时恢复，不会更改 Worker 或远端任务。',
        buttons: ['取消', '恢复本地副本'],
        defaultId: 0,
        cancelId: 0,
    })
    if (answer.response !== 1) return
    try {
        if (service || busy || quitting) throw Error('In use')
        const file = join(app.getPath('userData'), 'observations.v2.bin')
        require('./recovery.cjs').recover(file, safeStorage)
    } catch {
        dialog.showErrorBox('未恢复', '请检查实例已断开、原文件已另存、备份可读且磁盘空间充足。')
        return
    }
    await dialog.showMessageBox({ message: '已恢复本地副本。请重新选择并核对实例。' })
}
let prepareProfile
if (!app.requestSingleInstanceLock()) app.quit()
else {
    if (process.platform === 'win32')
        prepareProfile = require('./profile.cjs').profileGuard(app.getPath('userData'))
    app.on('second-instance', () => {
        if (app.isReady() && !quitting) open()
    })
    app.on('window-all-closed', () => {})
    app.on('before-quit', () => {
        quitting = true
        transfer.clear()
        hub?.stop()
        stop()
    })
    app.whenReady().then(() => {
        session.defaultSession.setPermissionRequestHandler((_contents, _perm, callback) =>
            callback(false),
        )
        session.defaultSession.setPermissionCheckHandler(() => false)
        ipcMain.handle('monitor', handle)
        nativeTheme.on('updated', () => updateMaterial(glass))
        try {
            if (process.env.MADK_DESKTOP_NO_TRAY !== '1') tray = new Tray(icon())
        } catch {
            tray = undefined
        }
        glance = createPanel({
            file: entry,
            tray,
            main: () => window,
            open,
            focus: (id) => book?.focus(id),
            publish: () => publish(book?.view() || snapshot),
        })
        glance.start()
        tray?.setToolTip('MADK · 本机工作台')
        const commands = [
                { label: '打开工作台', click: open },
                { label: '额度小窗', click: () => glance.show('mini') },
                { label: '右侧贴边', click: () => glance.show('right') },
                { label: '隐藏浮窗', click: () => glance.show('hidden') },
                { label: '切换勿扰', click: () => glance.toggle({ name: 'quiet' }, false) },
                { label: '断开全部实例', click: stop },
                { label: '恢复上一版观测记录…', click: restoreObservations },
                { type: 'separator' },
                { label: '退出监控', click: () => app.quit() },
        ]
        if (tray) {
            tray.setContextMenu(Menu.buildFromTemplate(commands))
            tray.on('click', open)
        } else {
            Menu.setApplicationMenu(
                Menu.buildFromTemplate([{ label: 'MADK', submenu: commands }]),
            )
        }
        app.on('activate', open)
        open()
    })
}
