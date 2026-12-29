const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createBook, empty } = require('../host/book.cjs')
const { record, project } = require('../host/windows.cjs')
const { alertQueue, panels } = require('../host/glance.cjs')
const { summarize } = require('../host/risk.cjs')

const minute = 60000
const t = 1800000000000
const week = { minutes: 10080, remaining: 12, reset: t / 1000 + 3600 }
const short = { minutes: 300, remaining: 70, reset: t / 1000 + 600 }
const sample = (intervalMs, quota = [week]) => ({
    status: 'ready',
    fingerprint: 'a'.repeat(64),
    workspace: 'one',
    observedAt: t,
    intervalMs,
    quota,
})
const store = () => ({
    value: empty(),
    save(data) { this.value = data },
})

test('binding uses the actual observation lifetime, including the exact cutoff', () => {
    for (const [interval, reading, until] of [
        [2 * minute, week, 3],
        [undefined, week, 4],
        [5 * minute, short, 6],
    ]) {
        for (const delta of [-1, 0]) {
            let now = t
            const db = store()
            const book = createBook(db, () => now)
            const id = book.add('a').id
            book.observe(id, sample(interval, [reading]))
            const expiry = t + until * minute
            assert.equal(book.view().bindUntil, expiry)
            assert.deepEqual(book.view().quota, [])
            now = expiry + delta
            assert.equal(book.bind(id, 0, t), delta < 0)
            assert.equal(db.value.pools.length, Number(delta < 0))
            if (delta < 0) assert.equal(book.view().quota[0].freshUntil, expiry)
        }
    }
})
test('a reset cannot confirm a stale sample or invalidate another window or credits', () => {
    const reset = { ...week, reset: t / 1000 + 3 }
    for (const extra of [{}, { quota: [reset, short] }, { credits: 0 }]) {
        let now = t
        const book = createBook(store(), () => now)
        const id = book.add('a').id
        book.observe(id, { ...sample(2 * minute, [reset]), ...extra })
        now += 3000
        const usable = extra.credits === 0 || !!extra.quota
        assert.equal(book.bind(id, 0, t), usable)
        if (usable) {
            assert.equal(book.view().quota.at(-1).state, 'reset')
            assert.equal(book.view().balance?.remaining ?? book.view().quota[0].remaining,
                extra.credits ?? short.remaining)
        }
    }
})
test('simultaneous instances share the shorter expiry even after restart', () => {
    for (const order of [[3, 2], [2, 3]]) {
        let now = t
        const db = store()
        const book = createBook(db, () => now)
        for (const n of order) {
            const id = book.add(String(n)).id
            book.observe(id, sample(n * minute))
            assert.ok(book.bind(id, db.value.pools.length, t))
        }
        now += 3 * minute
        assert.equal(book.view().history.length, 1)
        assert.equal(book.view().quota[0].state, 'stale')
        assert.deepEqual(alertQueue()(panels(book.rows(), new Map()), now, false), [])
        const restored = createBook(db, () => now)
        const id = restored.add('again').id
        restored.observe(id, { ...sample(3 * minute, [short]), observedAt: now })
        assert.ok(restored.bind(id, 1, now))
        assert.deepEqual(restored.view().quota.map(q => q.state), ['current', 'stale'])
    }
})
test('delayed binding preserves the earliest receipt, without extending it on replay', () => {
    const pool = { history: [] }
    record(pool, sample(3 * minute), t + 30)
    record(pool, sample(2 * minute), t + 5)
    record(pool, sample(5 * minute), t + 50)
    assert.equal(pool.history.length, 1)
    assert.equal(pool.history[0].receivedAt, t + 5)
    assert.equal(project(pool.history, t + 3 * minute)[0].state, 'stale')
})
test('no member of a contradictory timestamp seeds the next coverage segment', () => {
    for (const reset of [week.reset, week.reset + 1]) {
        const rows = [week, { ...week, remaining: 11, reset }, { ...week, remaining: 13 }]
        for (const order of [rows, [...rows].reverse()]) {
            const pool = { history: [] }
            for (const q of order) record(pool, sample(2 * minute, [q]), t)
            assert.equal(pool.history.length, 3)
            const conflict = project(pool.history, t)[0]
            assert.equal(conflict.state, 'conflict')
            assert.equal(summarize(pool.history, conflict).observed.count, 0)
            for (let i = 1; i <= 2; i++) {
                const now = t + 2 * i * minute
                record(pool, { ...sample(2 * minute, [{ ...week, remaining: 11-i }]),
                    observedAt: now }, now)
                const view = project(pool.history, now)[0]
                const { observed, range } = summarize(pool.history, view)
                assert.equal(observed.count, i)
                assert.equal(observed.net, i - 1)
                assert.equal(observed.reason, 'conflict')
                assert.equal(range, null)
            }
        }
    }
})
