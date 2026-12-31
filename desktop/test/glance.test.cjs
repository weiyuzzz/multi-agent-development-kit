const { test } = require('node:test')
const assert = require('node:assert/strict')
const { issue, panels, alertQueue, layout, clamp, tooltip, trayUpdater } = require('../host/glance.cjs')
const t = 1_800_000_000_000
const r = {
    minutes: 10080,
    observedAt: t,
    receivedAt: t + 1,
    freshUntil: t + 240000,
    remaining: 10,
    state: 'current',
    reset: t / 1000 + 500,
}
const base = {
    focus: 1,
    status: 'ready',
    history: [r],
    quota: [r],
    pool: 10,
    note: 'secret',
    workspace: 'task-title',
}
test('cards show shared readings once, prefer the linked instance, reveal no task names or login metadata', () => {
    const rows = [
        base,
        { ...base, focus: 2 },
        { ...base, focus: 3, status: 'loading' },
        { ...base, pool: null },
    ]
    const snapshot = panels(rows, new Map([[2, { url: 'sensitive' }]]))
    assert.equal(snapshot.length, 1)
    assert.equal(snapshot[0].id, 2)
    assert.equal(snapshot[0].linked, true)
    assert.deepEqual(snapshot[0].windows, [r])
    assert.doesNotMatch(JSON.stringify(snapshot), /sensitive|secret|task-title/)
    assert.match(tooltip(snapshot, t + 5, false), /周 10%/)
    assert.doesNotMatch(tooltip(snapshot, t + 5, true), /池|10%/)
    assert.doesNotMatch(tooltip(snapshot, r.freshUntil, false), /10%/)
    assert.deepEqual(panels([{ ...base, status: 'unknown' }], new Map())[0].windows, [])
})
test('notify once per pool and reset, only for fresh data or escalation, never replay muted alerts', () => {
    const notify = alertQueue()
    const check = (remaining, fields = {}, muted = false) =>
        notify([{ pool: 2, windows: [{ ...r, remaining, ...fields }] }], t + 10, muted).length
    assert.equal(check(20), 0)
    assert.equal(check(15), 1)
    assert.equal(check(12), 0)
    assert.equal(check(5), 1)
    assert.equal(check(8), 0)
    assert.equal(check(0, {}, true), 0)
    assert.equal(check(0), 0)
    assert.equal(check(0, { minutes: 300, state: 'conflict' }), 0)
    assert.equal(check(0, { minutes: 300, freshUntil: t + 10 }), 0)
    assert.equal(check(0, { minutes: 0 }), 0)
    assert.equal(check(0, { minutes: 300 }), 1)
    assert.equal(check(9, { reset: r.reset + 1000 }), 1)
})
test('issue links require a complete canonical GitHub issue path', () => {
    const link = 'https://github.com/weiyuzzz/multi-agent-development-kit/issues/286'
    assert.equal(issue(link).number, '286')
    for (const value of [
        null,
        link + '?extra',
        link + '#path',
        link.replace('github.com', 'github.com.invalid'),
        link.replace('weiyuzzz', '..'),
        link.replace('issues', 'pull'),
        link.replace('https', 'http'),
    ])
        assert.equal(issue(value), null)
})
test('reclaim windows from removed display and clamp small work areas in device independent pixels', () => {
    const primary = { x: 0, y: 25, width: 1600, height: 875 }
    const left = { x: -1536, y: -88, width: 1536, height: 910 }
    const mini = layout(left, 'mini', false, 3)
    assert.equal(clamp(mini, primary).x, 0)
    assert.equal(layout(left, 'right', false, 1).x, -62)
    assert.equal(layout(left, 'left', true, 4).x, -1536)
    for (const area of [primary, left, { x: 4, y: -50, width: 250, height: 170 }])
        for (const mode of ['mini', 'left', 'right']) {
            const rect = layout(area, mode, true, 15, mini)
            assert.ok(
                rect.x >= area.x &&
                    rect.y >= area.y &&
                    rect.x + rect.width <= area.x + area.width &&
                    rect.y + rect.height <= area.y + area.height,
            )
        }
})

const clock = (time) => new Date(time).toTimeString().slice(0, 8)
const dual = (pool) => ({
    pool,
    windows: [
        { ...r, minutes: 300, remaining: 80 },
        { ...r, remaining: 8 },
        { ...r, minutes: 0, remaining: 1234.56, reset: null },
    ],
})

test('tray keeps whole readings and shares a timestamp only for simultaneous observations', () => {
    const cards = [dual(1), dual(2)]
    const line = '5h 80% / 周 8% / 点 1234.56 @' + clock(t)
    assert.equal(tooltip(cards, t + 5, false), 'MADK\n池 1 · ' + line + '\n池 2 · ' + line)
    cards[0].windows[1].observedAt -= 60000
    const text = tooltip(cards, t + 5, false)
    assert.ok(text.includes('周 8% @' + clock(t - 60000)))
    assert.ok(text.includes('点 1234.56 @' + clock(t)))
    assert.ok(text.length <= 124)
    assert.equal(tooltip(cards, t + 5, true), 'MADK · 本机工作台')
})

test('tray overflow ranks individual risks without truncating a value or suggesting a 5h window', () => {
    const cards = Array.from({ length: 25 }, (_, i) => ({
        pool: i + 1,
        windows: [{ ...r, remaining: 90 }],
    }))
    cards[0].windows[0] = { ...r, remaining: 0, state: 'conflict' }
    cards[1].windows[0] = { ...r, remaining: 0, freshUntil: t + 5 }
    cards[2].windows[0] = { ...r, minutes: 0, remaining: 0, reset: null }
    cards[23].windows[0].remaining = 4
    cards[24].windows[0].remaining = 0
    const text = tooltip(cards, t + 5, false)
    assert.ok(text.length <= 124)
    const rows = text.split('\n')
    assert.equal(rows[1], '池 25 · 周 0% @' + clock(t))
    assert.equal(rows[2], '池 24 · 周 4% @' + clock(t))
    assert.equal(rows.at(-1), '… 另有 ' + (cards.length - rows.length + 2) + ' 项')
    for (const row of rows.slice(1, -1)) assert.match(row, /^池 \d+ · 周 \d+% @\d\d:\d\d:\d\d$/)
})

test('tray rechecks independent cutoffs and cancels superseded and private refreshes', (ctx) => {
    ctx.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: t + 1 })
    const written = []
    const update = trayUpdater((text) => written.push(text))
    const cards = [dual(1)]
    cards[0].windows[0].freshUntil = t + 201
    cards[0].windows[1].freshUntil = t + 501
    update([dual(2)], false)
    update(cards, false)
    ctx.mock.timers.tick(199)
    assert.equal(written.length, 2)
    ctx.mock.timers.tick(1)
    assert.match(written.at(-1), /5h — \/ 周 8%/)
    ctx.mock.timers.tick(300)
    assert.match(written.at(-1), /5h — \/ 周 — \/ 点 1234.56/)
    ctx.mock.timers.tick(15000)
    assert.equal(written.length, 5)
    update(cards, true)
    ctx.mock.timers.tick(30000)
    assert.equal(written.at(-1), 'MADK · 本机工作台')
    assert.equal(written.length, 6)
    update(cards, false)
    update([], false)
    ctx.mock.timers.tick(30000)
    assert.equal(written.length, 8)
    assert.equal(written.at(-1), 'MADK · 本机工作台')
})
