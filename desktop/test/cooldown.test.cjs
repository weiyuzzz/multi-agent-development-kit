const { test } = require('node:test')
const assert = require('node:assert/strict')
const { createMonitor } = require('../host/monitor.cjs')
const { createBook, empty } = require('../host/book.cjs')

const minute = 60000
const start = 1800000000000
function setup(t, wait) {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    const clock = { wall: start, elapsed: 0 }
    const reads = []
    const events = []
    const monitor = createMonitor(
        (event) => events.push(event),
        async (home) => {
            reads.push(home)
            return wait ? { status: 'unavailable', retryAfterMs: wait } : { status: 'unknown' }
        },
        () => clock.wall,
        () => clock.elapsed,
    )
    t.after(monitor.clear)
    return { monitor, clock, reads, events }
}

test('clock advance cannot shorten provider cooldown or ordinary manual spacing', async (t) => {
    const { monitor, clock, reads, events } = setup(t, 10 * minute)
    await monitor.select({ generation: 1 })
    clock.wall += 60 * minute
    clock.elapsed = 10 * minute - 1
    await Promise.all([monitor.poll(), monitor.poll()])
    assert.equal(reads.length, 1)
    assert.equal(events.at(-1).refreshInMs, 10 * minute)
    clock.elapsed++
    await Promise.all([monitor.poll(), monitor.poll()])
    assert.equal(reads.length, 2)
})

test('rollback cannot block a due automatic read or allow a second manual read', async (t) => {
    const { monitor, clock, reads } = setup(t)
    await monitor.select({ generation: 1 })
    clock.wall -= 60 * minute
    clock.elapsed = 3 * minute
    t.mock.timers.tick(3 * minute)
    await monitor.poll()
    assert.equal(reads.length, 2)
    clock.wall += 120 * minute
    clock.elapsed += minute - 1
    await monitor.poll()
    assert.equal(reads.length, 2)
    clock.elapsed++
    await monitor.poll()
    assert.equal(reads.length, 3)
})

test('split long waits recheck elapsed time and cancel old instance timers', async (t) => {
    const limit = 2147483647
    const { monitor, clock, reads } = setup(t, limit + minute)
    await monitor.select({ generation: 1, home: 'first' })
    clock.wall += limit * 2
    clock.elapsed = limit
    t.mock.timers.tick(limit)
    assert.deepEqual(reads, ['first'])
    clock.elapsed += minute - 1
    t.mock.timers.tick(minute)
    assert.equal(reads.length, 1)
    clock.elapsed++
    t.mock.timers.tick(1)
    assert.equal(reads.length, 2)
    await monitor.select({ generation: 2, home: 'second' })
    monitor.clear()
    clock.elapsed += limit * 2
    t.mock.timers.tick(limit * 2)
    assert.deepEqual(reads, ['first', 'first', 'second'])
})

test('manual cooldown starts at request, provider cooldown starts at reply', async () => {
    let elapsed = 0
    const events = []
    const monitor = createMonitor(
        (event) => events.push(event),
        async (home) => {
            elapsed += 15000
            return { status: 'unavailable', retryAfterMs: home === 'busy' ? 90000 : undefined }
        },
        () => start,
        () => elapsed,
    )
    try {
        await monitor.select({ generation: 1, home: 'ordinary' })
        assert.equal(events.at(-1).refreshInMs, 45000)
        await monitor.select({ generation: 2, home: 'busy' })
        assert.equal(events.at(-1).refreshInMs, 90000)
    } finally {
        monitor.clear()
    }
})

test('switching views preserves the local deadline without moving the observation', () => {
    let elapsed = 5000
    const book = createBook({ value: empty() }, () => start, () => elapsed)
    const first = book.add('one').id
    book.observe(first, { status: 'ready', observedAt: start, refreshInMs: minute })
    const second = book.add('two').id
    elapsed += 10000
    book.observe(second, { status: 'unknown', refreshInMs: minute })
    assert.equal(book.view().refreshAt, 75000)
    book.focus(first)
    assert.equal(book.view().refreshAt, 65000)
    assert.equal(book.view().observedAt, start)
})
