const assert = require('node:assert/strict')
const { test } = require('node:test')
const { fitWorkbench, positionPanel } = require('../host/work-area.cjs')
const { inside } = require('./secondary-layout.cjs')

function nativeWindow(bounds) {
    let minimum = [640, 560]
    const changes = []
    return {
        isDestroyed: () => false,
        isMinimized: () => false,
        isMaximized: () => false,
        isFullScreen: () => false,
        getBounds: () => bounds,
        getMinimumSize: () => minimum,
        setMinimumSize(...size) {
            changes.push('minimum')
            minimum = size
        },
        setBounds(rect) {
            changes.push('bounds')
            // Simulate native frame rounding on a fractional scale.
            bounds = {
                ...rect,
                width: Math.max(minimum[0], rect.width) + 1,
                height: Math.max(minimum[1], rect.height) + 1,
            }
        },
        changes,
    }
}

const small = { x: -960, y: -10, width: 960, height: 515 }
const large = { x: 0, y: 40, width: 1920, height: 1040 }
const original = { x: 88, y: 64, width: 1180, height: 760 }
const screen = workArea => ({ getDisplayMatching: () => ({ workArea }) })

test('reduce native constraints before fitting, restore them on return to a larger display', () => {
    for (const area of [small, { ...small, width: 580, height: 420 }]) {
        const win = nativeWindow(original)
        fitWorkbench(win, screen(area))
        assert.deepEqual(win.changes, ['minimum', 'bounds'])
        assert.ok(inside(win.getBounds(), area))
        fitWorkbench(win, screen(area))
        assert.equal(win.changes.length, 2)
        fitWorkbench(win, screen(large))
        assert.deepEqual(win.getMinimumSize(), [640, 560])
        assert.ok(inside(win.getBounds(), large))
        assert.ok(win.getBounds().height >= 560 && win.getBounds().width >= 640)
    }
})

test('opening or recovering an already visible workbench leaves its position intact', () => {
    const win = nativeWindow(original)
    fitWorkbench(win, screen(large))
    assert.deepEqual(win.changes, [])
    assert.deepEqual(win.getBounds(), original)
})

test('do not change native window state during display changes', () => {
    const unavailable = nativeWindow(original)
    fitWorkbench(unavailable, screen({ ...large, width: 0 }))
    assert.deepEqual(unavailable.changes, [])
    for (const state of ['isDestroyed', 'isMinimized', 'isMaximized', 'isFullScreen']) {
        const win = nativeWindow(original)
        win[state] = () => true
        fitWorkbench(win, screen(small))
        assert.deepEqual(win.changes, [])
    }
})

test('a fractional scale can round a 62 DIP rail to 63 without crossing the right edge', () => {
    const area = { x: -1098, y: 0, width: 1098, height: 589 }
    const rail = { x: -62, y: 216, width: 62, height: 158 }
    const panel = nativeWindow(rail)
    panel.setMinimumSize(0, 0)
    positionPanel(panel, rail, area)
    assert.ok(inside(panel.getBounds(), area))
    assert.equal(panel.getBounds().width, 63)
    assert.equal(panel.changes.length, 3)
    const left = { ...rail, x: area.x }
    positionPanel(panel, left, area)
    assert.equal(panel.getBounds().x, area.x)
    assert.equal(panel.changes.length, 4)
})
