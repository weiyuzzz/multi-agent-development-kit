const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { join } = require('node:path')
const { tmpdir } = require('node:os')
const { summarize, evaluate, cadence } = require('../host/risk.cjs')
const { createMonitor } = require('../host/monitor.cjs')
const { project, record } = require('../host/windows.cjs')
const { archive, empty } = require('../host/book.cjs')
const min = 60000,
    t = 1800000000000
function event(index, remaining, extra = {}) {
    const observedAt = t + index * 3 * min
    return {
        minutes: 10080,
        pool: 1,
        observedAt,
        receivedAt: observedAt,
        remaining,
        reset: t / 1000 + 50000,
        ...extra,
    }
}
const score = (rows) => summarize(rows, { ...rows.at(-1), state: 'current' })
test('low idle pool, rapid burn, refill, rolling restoration, blackout and reset', () => {
    const series = [100, 95, 90, 85].map((n, i) => event(i, n))
    assert.deepEqual(score(series).range, [51, 51])
    assert.equal(score(series.slice(0, 3)).range, null)
    assert.equal(score(series.map((s) => ({ ...s, remaining: 8 }))).range, null)
    assert.equal(score([...series, event(4, 99)]).observed.count, 1)
    assert.equal(score([...series, event(4, 86)]).range, null)
    const interrupted = score([...series, event(16, 30)])
    assert.equal(interrupted.observed.gap, 39 * min)
    assert.equal(interrupted.range, null)
    assert.equal(score([...series, event(4, 10, { reset: t / 1000 + 90000 })]).observed.count, 1)
    assert.equal(score(series.map((s) => ({ ...s, reset: (t + 3 * min * 4) / 1000 }))).range, null)
    assert.equal(score([...series, event(4, 20, { minutes: 300 })]).observed.count, 1)
})
test('deduplicate concurrent reports, do not count interventions or training periods', () => {
    const used = Array.from({ length: 21 }, (_, i) => event(i, 100 - i * 5))
    const idle = Array.from({ length: 41 }, (_, i) => event(i, 8, { pool: 2 }))
    const intervention = used.map((s) => ({ ...s, pool: 3, intervention: true }))
    const training = used.map((s) => ({
        ...s,
        pool: 4,
        observedAt: s.observedAt - 1,
        receivedAt: s.receivedAt - 1,
    }))
    const report = evaluate([...used, ...used, ...idle, ...intervention, ...training], t)
    assert.equal(report.events, 1)
    assert.equal(report.interventions, 1)
    assert.equal(report.controls, 1)
    assert.equal(report.adaptive.early, 1)
    assert.equal(report.fixed.early, 0)
    assert.equal(report.fixed.falseAlarms, 1)
    assert.deepEqual(report.adaptive.leadMinutes, [51])
    assert.equal(report.thresholdMet, false)
    assert.equal(report.enabled, false)
    assert.equal(evaluate([event(0, 5), event(0, 4)], t).excluded, 1)
    assert.equal(evaluate([], t).fixed.falseRate, null)
    const examples = Array.from({ length: 30 }, (_, i) =>
        used.map((s) => ({ ...s, pool: i + 10 })),
    ).flat()
    const replay = evaluate([...examples, ...idle], t)
    assert.equal(replay.thresholdMet, true)
    assert.equal(replay.enabled, false)
})
test('adaptive polling changes expiry with cadence and never extends a reset', () => {
    for (const [remaining, interval] of [
        [80, 5],
        [20, 3],
        [8, 2],
    ]) {
        const quota = [event(0, remaining)]
        const policy = cadence({ quota }, true)
        assert.equal(policy.interval, min * interval)
        assert.equal(policy.validFor, (interval + 1) * min)
        const pool = { history: [] }
        record(pool, { observedAt: t, quota, intervalMs: policy.interval }, t)
        assert.equal(project(pool.history, t + min * interval)[0].remaining, remaining)
        assert.equal(project(pool.history, t + policy.validFor)[0].state, 'stale')
    }
    assert.equal(cadence({ quota: [event(0, 80)] }).interval, 3 * min)
})
test('provider wait outranks manual request and adaptive clock', async () => {
    let now = t,
        reads = 0
    const emitted = []
    const monitor = createMonitor(
        (s) => emitted.push(s),
        async () => {
            reads++
            return { status: 'unavailable', retryAfterMs: 10 * min }
        },
        () => now,
    )
    await monitor.select({ generation: 1, adaptive: true })
    assert.equal(emitted.at(-1).scheduled, t + 10 * min)
    now += 9 * min
    await monitor.poll()
    assert.equal(reads, 1)
    now += min
    await monitor.poll()
    assert.equal(reads, 2)
    monitor.clear()
})
test('v1 is read into a separate v2 store and retained for rollback', () => {
    const dir = fs.mkdtempSync(join(tmpdir(), 'madk-schedule-'))
    const file = join(dir, 'v2'),
        prior = join(dir, 'v1')
    const storage = {
        isEncryptionAvailable: () => true,
        encryptString: (s) => Buffer.from(s),
        decryptString: (v) => v.toString(),
    }
    const raw = JSON.stringify({ ...empty(), version: 1 })
    fs.writeFileSync(prior, raw)
    const db = archive(file, storage, prior)
    assert.equal(db.value.version, 2)
    db.save(db.value)
    assert.equal(fs.readFileSync(prior, 'utf8'), raw)
    assert.equal(archive(file, storage, prior).value.version, 2)
})
