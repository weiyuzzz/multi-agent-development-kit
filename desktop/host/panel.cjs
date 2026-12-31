const { join } = require('node:path')
const { issue, panels, alertQueue, layout, tooltip } = require('./glance.cjs')
const { fitWorkbench, positionPanel } = require('./work-area.cjs')

function createPanel({ file, tray, main, open, focus, publish, electron = require('electron') }) {
    const { BrowserWindow, screen, powerMonitor, Notification, shell } = electron
    let panel,
        ready = false,
        mode = 'hidden',
        expanded = false,
        pinned = false,
        onTop = true,
        privacy = false,
        quiet = true,
        locked = false
    let cards = [],
        rows = [],
        timer,
        previous,
        toast
    const links = new Map()
    let notify = alertQueue()
    const protectedView = () => privacy || locked
    const isPanel = (sender) => !!panel && !panel.isDestroyed() && sender === panel.webContents
    function state(inPanel, id) {
        const display = {
            mode,
            expanded,
            pinned,
            onTop,
            privacy: protectedView(),
            quiet,
            panel: inPanel,
        }
        const cardsView = protectedView() || (inPanel && mode === 'hidden') ? [] : cards
        if (inPanel) return { status: 'panel', display, cards: cardsView }
        return { display, cards: cardsView, task: protectedView() ? null : links.get(id) }
    }
    function position() {
        if (!panel || panel.isDestroyed() || mode === 'hidden') return
        const area = screen.getDisplayMatching(panel.getBounds()).workArea
        positionPanel(panel, layout(area, mode, expanded, cards.length, previous), area)
    }
    function recover() {
        fitWorkbench(main(), screen)
        position()
        publish()
    }
    // Prepare one hidden renderer without opening a collector or revealing any cards.
    function prepare() {
        if (panel || locked) return
        panel = new BrowserWindow({
            show: false,
            width: 380,
            height: 340,
            frame: false,
            resizable: false,
            autoHideMenuBar: true,
            backgroundColor: '#0b111b',
            skipTaskbar: true,
            fullscreenable: false,
            title: 'MADK',
            webPreferences: {
                preload: join(__dirname, 'preload.cjs'),
                contextIsolation: true,
                nodeIntegration: false,
                sandbox: true,
                devTools: false,
            },
        })
        panel.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
        panel.webContents.on('will-navigate', (e) => e.preventDefault())
        panel.on('closed', () => {
            ready = false
            panel = undefined
            mode = 'hidden'
            publish()
        })
        panel.on('moved', () => {
            if (mode === 'mini' && panel) previous = panel.getBounds()
        })
        panel.once('ready-to-show', () => {
            ready = true
            if (!locked && mode !== 'hidden') {
                panel?.showInactive()
                publish()
            }
        })
        const created = panel
        created.loadFile(file).catch(() => {
            if (panel === created && !created.isDestroyed()) created.destroy()
        })
    }
    function show(next) {
        clearTimeout(timer)
        if (mode === 'mini' && panel) previous = panel.getBounds()
        mode = next
        expanded = pinned = false
        if (mode === 'hidden' || locked) {
            panel?.hide()
            publish()
            return
        }
        try {
            prepare()
        } catch {
            mode = 'hidden'
            publish()
            return 'failed'
        }
        panel.setAlwaysOnTop(onTop)
        position()
        if (ready) panel.showInactive()
        publish()
    }
    function toggle(input, fromPanel) {
        if (locked) return 'stale'
        const { name, value } = input
        if (name === 'mode' && ['mini', 'left', 'right', 'hidden'].includes(value))
            return show(value)
        if (name === 'main') {
            if (value != null && !cards.some((c) => c.id === value)) return 'stale'
            if (value != null && !focus(value)) return 'stale'
            open()
            publish()
            return
        }
        if (name === 'top') {
            onTop = !onTop
            panel?.setAlwaysOnTop(onTop)
        } else if (name === 'pin' && fromPanel) {
            clearTimeout(timer)
            pinned = !pinned
            expanded = pinned
            position()
        } else if (name === 'expand' && fromPanel && mode !== 'mini') {
            clearTimeout(timer)
            if (!value && !pinned) {
                timer = setTimeout(() => {
                    if (!pinned) {
                        expanded = false
                        position()
                        publish()
                    }
                }, 350)
                return
            }
            if (expanded) return
            expanded = true
            position()
        } else if (name === 'quiet' && !fromPanel) quiet = !quiet
        else if (name === 'privacy' && !fromPanel) privacy = !privacy
        else return 'stale'
        publish()
    }
    function task(action, input, id) {
        if (
            protectedView() ||
            !id ||
            input.id !== id ||
            !rows.some((r) => r.focus === id && r.pool && r.status === 'ready')
        )
            return 'stale'
        const value = issue(input.url)
        if (action === 'visit') {
            if (!value || links.get(id)?.url !== value.url) return 'stale'
            return shell.openExternal(value.url).then(
                () => undefined,
                () => 'failed',
            )
        }
        if (input.url === '') links.delete(id)
        else if (value) links.set(id, value)
        else return 'badIssue'
        publish()
    }
    function refreshTip() {
        tray?.setToolTip(tooltip(cards, Date.now(), protectedView()))
    }
    function render(nextRows) {
        rows = nextRows
        for (const id of links.keys())
            if (!rows.some((r) => r.focus === id && r.pool)) links.delete(id)
        const oldSize = cards.length
        cards = panels(rows, links)
        if (!rows.length) notify = alertQueue()
        if (oldSize !== cards.length) position()
        refreshTip()
        if (panel && !panel.isDestroyed() && ready)
            panel.webContents.send('snapshot', state(true))
        const muted = quiet || protectedView()
        if (muted || !rows.length) dismiss()
        const raised = notify(cards, Date.now(), muted)
        if (!raised.length) return
        dismiss()
        try {
            if (!Notification.isSupported()) return
            // No task/instance names or account information in OS notification history.
            const current = new Notification({
                title: 'MADK · 额度提醒',
                body: '有额度窗口需要核对，请查看本机工作台。',
                silent: true,
            })
            toast = current
            current.on('click', () => {
                if (toast === current && !quiet && !protectedView()) open()
            })
            current.show()
        } catch {
            dismiss()
            // Inline alerts remain available in the workbench.
        }
    }
    function dismiss() {
        if (!toast) return
        // Invalidate even synchronous clicks from close() and delayed OS callbacks.
        const previous = toast
        toast = undefined
        try {
            previous.close()
        } catch {
            // A platform failure must not prevent disconnect or further alerts.
        }
    }
    function lock() {
        locked = true
        panel?.hide()
        publish()
    }
    function unlock() {
        locked = false
        recover()
        if (panel && ready && mode !== 'hidden') {
            panel.showInactive()
            publish()
        }
    }
    function start() {
        for (const event of ['display-added', 'display-removed', 'display-metrics-changed'])
            screen.on(event, recover)
        powerMonitor.on('lock-screen', lock)
        powerMonitor.on('unlock-screen', unlock)
        powerMonitor.on('resume', recover)
        setInterval(refreshTip, 15000).unref()
    }
    return { state, isPanel, task, toggle, show, prepare, start, render }
}
module.exports = { createPanel }
