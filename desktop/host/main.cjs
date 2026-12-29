const {
    app,
    BrowserWindow,
    Menu,
    Tray,
    dialog,
    ipcMain,
    nativeImage,
    nativeTheme,
    screen,
    session,
    utilityProcess,
} = require('electron')
const { join, isAbsolute } = require('node:path')
const { pathToFileURL } = require('node:url')
const { release, homedir } = require('node:os')
const { lstat, writeFile } = require('node:fs/promises')
const { diagnostics } = require('./monitor.cjs')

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
    return { ...snapshot, glass, canUseGlass: canUseGlass() }
}
function publish(newSnapshot) {
    snapshot = newSnapshot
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
            minWidth: 640,
            minHeight: 560,
            show: false,
            backgroundColor: '#0b111b',
            autoHideMenuBar: true,
            webPreferences: {
                preload: join(__dirname, 'preload.cjs'),
                sandbox: true,
                contextIsolation: true,
                nodeIntegration: false,
                webviewTag: false,
                devTools: !app.isPackaged,
            },
        })
        window.removeMenu()
        window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
        window.webContents.on('will-navigate', (e) => e.preventDefault())
        window.on('closed', () => {
            window = undefined
        })
        window.once('ready-to-show', () => {
            updateMaterial(glass)
            window?.show()
        })
        window.loadFile(entry)
        return
    }
    if (window.isMinimized()) window.restore()
    window.show()
    window.focus()
}
function stop() {
    generation++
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
function start(home) {
    if (!service) {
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
        child.on('message', ({ generation: revision, ...result }) => {
            if (child === service && revision === generation) publish(result)
        })
        child.once('exit', () => {
            if (child !== service) return
            service = undefined
            publish({ status: 'disconnected' })
        })
    }
    publish({ status: 'loading' })
    service.postMessage({ action: 'select', selection: { home, generation: ++generation } })
}
async function choose() {
    const revision = generation
    const result = await dialog.showOpenDialog(window, {
        title: '选择已获准的 Codex 实例目录（CODEX_HOME）',
        defaultPath: defaultHome,
        properties: ['openDirectory', 'dontAddToRecent'],
        buttonLabel: '允许读取工作区与额度',
    })
    if (result.canceled || quitting || revision !== generation) return 'cancel'
    const [home] = result.filePaths
    if (
        !isAbsolute(home) ||
        home.startsWith('\\\\') ||
        !(await lstat(home)).isDirectory() ||
        !(await lstat(join(home, 'config.toml'))).isFile()
    ) {
        return 'invalid'
    }
    if (quitting || revision !== generation) return 'cancel'
    start(home)
    return 'selected'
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
async function handle(event, action) {
    if (
        !window ||
        event.sender !== window.webContents ||
        event.senderFrame !== window.webContents.mainFrame ||
        event.senderFrame.url !== url
    ) {
        throw Error('Untrusted view')
    }
    if (action === 'status') return state()
    if (action === 'quit') return app.quit()
    if (busy) return 'busy'
    busy = true
    try {
        switch (action) {
            case 'refresh':
                service?.postMessage({ action: 'refresh' })
                return
            case 'unlink':
                return stop()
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
        return action === 'choose' ? 'invalid' : 'failed'
    } finally {
        busy = false
    }
}
function icon() {
    const pixels = require('./icon.cjs')(32)
    return nativeImage.createFromBitmap(pixels, { width: 32, height: 32 })
}
if (!app.requestSingleInstanceLock()) app.quit()
else {
    app.on('second-instance', () => {
        if (app.isReady()) open()
    })
    app.on('window-all-closed', () => {})
    app.on('before-quit', () => {
        quitting = true
        stop()
    })
    app.whenReady().then(() => {
        session.defaultSession.setPermissionRequestHandler((_contents, _perm, callback) =>
            callback(false),
        )
        session.defaultSession.setPermissionCheckHandler(() => false)
        ipcMain.handle('monitor', handle)
        nativeTheme.on('updated', () => updateMaterial(glass))
        tray = new Tray(icon())
        tray.setToolTip('MADK · 本机工作台')
        tray.setContextMenu(
            Menu.buildFromTemplate([
                { label: '打开工作台', click: open },
                { label: '断开实例', click: stop },
                { type: 'separator' },
                { label: '退出监控', click: () => app.quit() },
            ]),
        )
        tray.on('click', open)
        app.on('activate', open)
        open()
    })
}
