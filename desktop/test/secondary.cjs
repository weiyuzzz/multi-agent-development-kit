// Test-only entry. Install before the app creates any windows, including the floating panel.
const { app, screen } = require('electron')
const { appendFileSync } = require('node:fs')
const { join } = require('node:path')
const { inside, place } = require('./secondary-layout.cjs')

app.on('browser-window-created', (_, win) => {
    const primary = screen.getPrimaryDisplay().id
    const target = screen.getAllDisplays().find(display => display.id !== primary)
    if (!target) {
        console.error('A secondary display is required for --secondary')
        app.exit(2)
        return
    }
    let placing = false
    function check() {
        if (placing || win.isDestroyed()) return
        const area = screen.getAllDisplays().find(d => d.id === target.id && d.id !==
            screen.getPrimaryDisplay().id)?.workArea
        if (!area) {
            app.exit(2)
            return
        }
        // Crossing between DPI scales can resize the native frame a second time.
        placing = true
        for (let i = 0; i < 2 && !inside(win.getBounds(), area); i++)
            win.setBounds(place(win.getBounds(), area))
        placing = false
        if (win.isVisible()) {
            const ok = inside(win.getBounds(), area)
            appendFileSync(join(app.getPath('userData'), 'display-check.txt'), ok ? 'ok\n' : 'outside\n')
            if (!ok) app.exit(2)
        }
    }
    check()
    win.once('ready-to-show', check)
    win.on('show', check)
    win.on('moved', check)
    win.on('resize', check)
})

if (process.argv.includes('--offline-transfer')) require('./transfer-window.cjs')
else require('../host/main.cjs')
