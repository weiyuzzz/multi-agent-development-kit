const { test } = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { createPanel } = require('../host/panel.cjs')

function setup() {
    const sent = []
    let opens = 0
    let rows = []
    const powerMonitor = new EventEmitter()
    class Notification extends EventEmitter {
        static isSupported() {
            return true
        }
        show() {
            sent.push(this)
        }
        close() {
            this.closed = true
        }
    }
    const panel = createPanel({
        main: () => null,
        open: () => opens++,
        publish: () => panel.render(rows),
        electron: { Notification, powerMonitor, screen: new EventEmitter() },
    })
    panel.start()
    const toggle = (name) => panel.toggle({ name }, false)
    toggle('quiet')
    return {
        sent,
        toggle,
        opens: () => opens,
        lock: () => powerMonitor.emit('lock-screen'),
        unlock: () => powerMonitor.emit('unlock-screen'),
        update(remaining) {
            const now = Date.now()
            const reading = {
                minutes: 300, remaining, observedAt: now, receivedAt: now,
                freshUntil: now + 240000, state: 'current', reset: 4102444800,
            }
            rows = remaining == null ? [] : [
                { focus: 1, pool: 1, history: [], status: 'ready', quota: [reading] },
            ]
            panel.render(rows)
        },
    }
}

test('disconnect revokes the last reminder, then a new connection can alert again', () => {
    const { update, sent, opens } = setup()
    update(5)
    update(5)
    assert.equal(sent.length, 1)
    update(null)
    assert.equal(sent[0].closed, true)
    update(5)
    assert.equal(sent.length, 2)
    sent[0].emit('click')
    assert.equal(opens(), 0)
    sent[1].emit('click')
    assert.equal(opens(), 1)
})

for (const mode of ['quiet', 'privacy', 'lock']) {
    test(`${mode} invalidates clicks before close, without replay on return`, () => {
        const { update, sent, opens, toggle, lock, unlock } = setup()
        update(15)
        sent[0].close = () => sent[0].emit('click')
        if (mode === 'lock') lock()
        else toggle(mode)
        update(5)
        if (mode === 'lock') unlock()
        else toggle(mode)
        sent[0].emit('click')
        assert.equal(opens(), 0)
        assert.equal(sent.length, 1)
        update(0)
        assert.equal(sent.length, 2)
    })
}

test('a replaced reminder cannot open the workbench even if the OS refuses to close it', () => {
    const { update, sent, opens } = setup()
    update(15)
    sent[0].close = () => { throw Error('unavailable') }
    update(5)
    assert.equal(sent.length, 2)
    sent[0].emit('click')
    assert.equal(opens(), 0)
    sent[1].emit('click')
    assert.equal(opens(), 1)
    sent[1].close = sent[0].close
    update(null)
    sent[1].emit('click')
    assert.equal(opens(), 1)
})
