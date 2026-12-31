const { test } = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { createPanel } = require('../host/panel.cjs')

function setup(t, platform = 'win32') {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    const powerMonitor = new EventEmitter()
    let win
    class BrowserWindow extends EventEmitter {
        constructor() {
            super()
            win = this
        }
        webContents = Object.assign(new EventEmitter(), {
            setWindowOpenHandler() {},
            executeJavaScript: async () => { this.reads++; return this.hidden },
        })
        reads = 0
        shows = 0
        hides = 0
        hidden = true
        isFocused() { return this.focused }
        isVisible() { return this.visible }
        isMinimized() { return this.minimized }
        isDestroyed() { return this.closed }
        showInactive() { this.visible = true; this.shows++ }
        hide() { this.visible = false; this.hides++; this.emit('hide') }
        setAlwaysOnTop() {}
        setBounds(rect) { this.bounds = rect }
        getBounds() { return this.bounds }
        async loadFile() {}
    }
    const screen = Object.assign(new EventEmitter(), {
        getDisplayMatching: () => ({ workArea: { x: 0, y: 0, width: 1200, height: 900 } }),
    })
    const panel = createPanel({
        file: 'local', main: () => null, publish() {}, platform,
        electron: { BrowserWindow, powerMonitor, screen },
    })
    panel.start()
    panel.prepare()
    win.emit('ready-to-show')
    assert.equal(win.shows, 0)
    panel.show('mini')
    async function tick() {
        t.mock.timers.tick(1000)
        await Promise.resolve()
    }
    return { panel, win, powerMonitor, tick }
}

test('a persistently hidden Windows document gets one inactive re-show, without a loop', async (t) => {
    const { win, tick } = setup(t)
    await tick()
    assert.equal(win.shows, 1)
    await tick()
    await tick()
    await tick()
    assert.deepEqual([win.shows, win.hides, win.reads], [2, 1, 2])
})

test('a transient mismatch clears without hiding the window', async (t) => {
    const { win, tick } = setup(t)
    await tick()
    win.hidden = false
    await tick()
    assert.deepEqual([win.shows, win.hides, win.reads], [1, 0, 2])
})

for (const action of ['hide', 'lock', 'close', 'focus', 'minimize', 'switch', 'unpin']) {
    test('a late visibility result cannot undo ' + action, async (t) => {
        const { win, panel, powerMonitor, tick } = setup(t)
        await tick()
        let reply
        win.webContents.executeJavaScript = () => new Promise(resolve => { reply = resolve })
        await tick()
        assert.equal(typeof reply, 'function')
        if (action === 'hide') panel.show('hidden')
        if (action === 'lock') powerMonitor.emit('lock-screen')
        if (action === 'close') { win.closed = true; win.emit('closed') }
        if (action === 'focus') win.focused = true
        if (action === 'minimize') win.minimized = true
        if (action === 'switch') panel.show('right')
        if (action === 'unpin') panel.toggle({ name: 'top' }, false)
        const before = [win.shows, win.hides]
        reply(true)
        await Promise.resolve()
        assert.deepEqual([win.shows, win.hides], before)
    })
}

test('non-Windows occlusion is left alone', async (t) => {
    const { win, tick } = setup(t, 'darwin')
    await tick()
    assert.equal(win.reads, 0)
})

test('an already visible document needs just one read', async (t) => {
    const { win, tick } = setup(t)
    win.hidden = false
    await tick()
    await tick()
    assert.deepEqual([win.shows, win.hides, win.reads], [1, 0, 1])
})

test('a failed visibility probe is not evidence of a hidden page', async (t) => {
    const { win, tick } = setup(t)
    win.webContents.executeJavaScript = async () => { throw Error('renderer gone') }
    await tick()
    await tick()
    assert.deepEqual([win.shows, win.hides], [1, 0])
})

test('a lock cancels the old check even if the same panel is unlocked before it returns', async (t) => {
    const { win, powerMonitor, tick } = setup(t)
    await tick()
    let reply
    win.webContents.executeJavaScript = () => new Promise(resolve => { reply = resolve })
    await tick()
    powerMonitor.emit('lock-screen')
    assert.equal(win.visible, false)
    powerMonitor.emit('unlock-screen')
    assert.equal(win.visible, true)
    reply(true)
    await Promise.resolve()
    assert.deepEqual([win.shows, win.hides], [2, 1])
})
