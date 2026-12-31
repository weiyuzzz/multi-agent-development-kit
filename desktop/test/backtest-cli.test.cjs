const test = require('node:test')
const assert = require('node:assert/strict')
const { spawnSync } = require('node:child_process')
const fs = require('node:fs')
const { tmpdir } = require('node:os')
const { join } = require('node:path')

const cli = join(__dirname, '../host/backtest.cjs')
const cutoff = '2028-02-29T00:00:00Z'
const start = Date.parse(cutoff)
function reading(pool, observedAt, remaining) {
    return {
        pool,
        minutes: 300,
        observedAt,
        receivedAt: observedAt,
        remaining,
        reset: start / 1000 + 18000,
    }
}

function fixture(t) {
    const dir = fs.mkdtempSync(join(tmpdir(), 'madk-backtest-'))
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
    const file = join(dir, 'private-history.json')
    function run(text, at) {
        fs.writeFileSync(file, text)
        const p = spawnSync(process.execPath, [cli, file, at], { encoding: 'utf8' })
        assert.ifError(p.error)
        assert.equal(p.signal, null)
        return p
    }
    return {
        reject(text, at = cutoff) {
            const p = run(text, at)
            assert.equal(p.status, 1)
            assert.equal(p.stdout, '')
            assert.match(p.stderr, /^Expected an authorized numeric Codex history and a UTC cutoff\s*$/)
        },
        score(text, at = cutoff) {
            const p = run(text, at)
            assert.equal(p.status, 0, p.stderr)
            assert.equal(p.stderr, '')
            const result = JSON.parse(p.stdout)
            assert.equal(result.enabled, false)
            return result
        },
    }
}

test('ambiguous intervention or reading invalidates the whole file before scoring', t => {
    const { reject } = fixture(t)
    const prefix = JSON.stringify([reading(1, start, 0), reading(2, start, 0)]).slice(0, -2)
    for (const fields of [
        '"intervention":true,"intervention":false',
        '"intervention":false,"intervention":true',
        '"intervent\\u0069on":false,"intervention":false',
        '"rema\\u0069ning":10',
        '"intervention":null',
        '"intervalMs":null',
    ]) reject(prefix + ',' + fields + '}]')
})

test('a sub-millisecond cutoff excludes the entire earlier period and keeps the next tick', t => {
    const { score } = fixture(t)
    const text = JSON.stringify([
        reading(1, start, 10),
        reading(1, start + 60000, 0),
        reading(2, start + 1, 0),
    ])
    const exact = score(text)
    assert.equal(exact.events, 2)
    assert.equal(exact.cutoff, start)
    assert.deepEqual(score(text, '2028-02-29T08:00:00.000000+08:00'), exact)
    const after = score(text, '2028-02-29T00:00:00.000001Z')
    assert.equal(after.cutoff, start + 1)
    assert.equal(after.events, 1)
    assert.deepEqual(score(text, '2028-02-29T00:00:00.001Z'), after)
    assert.deepEqual(score(text, '2028-02-28T23:59:59.999999Z'), exact)
})

test('a validation boundary needs an actual date, time and explicit zone', t => {
    const { reject } = fixture(t)
    for (const at of [
        '2027-02-29T00:00:00Z',
        '2028-02-30T00:00:00Z',
        '2028-04-31T00:00:00+08:00',
        '2028-02-29T24:00:00Z',
        '2028-02-29T00:00:00',
        '2028-02-29Z',
    ]) reject('[]', at)
})

test('valid independent histories preserve intervention, fixed alarms and event counts', t => {
    const { score } = fixture(t)
    const rows = [
        reading(1, start, 10),
        reading(1, start + 60000, 0),
        { ...reading(2, start, 0), intervention: true },
    ]
    const result = score(JSON.stringify(rows))
    assert.equal(result.events, 1)
    assert.equal(result.interventions, 1)
    assert.equal(result.fixed.hits, 1)
    assert.deepEqual(result.fixed.leadMinutes, [1])
    assert.deepEqual(score('\uFEFF' + JSON.stringify(rows.reverse())), result)
})

test('a reset that returns after a different period cannot bridge the gap', t => {
    const { score } = fixture(t)
    const cycle = (pool, minutes = 300) =>
        Array.from({ length: 21 }, (_, i) => ({
            ...reading(pool, start + i * 120000, 100 - i * 5),
            minutes,
        }))
    const used = Array.from({ length: 30 }, (_, p) => cycle(p + 1)).flat()
    const changes = Array.from({ length: 30 }, (_, p) => ({
        ...reading(p + 1, start + 300000, 90),
        reset: start / 1000 + 18060,
        // Even a late change is part of the observation timeline.
        receivedAt: start + 360001,
    }))
    const idle = Array.from({ length: 61 }, (_, i) => reading(31, start + i * 120000, 80))
    const baseline = score(JSON.stringify([...used, ...idle]))
    assert.equal(baseline.thresholdMet, true)
    const input = [...used, ...changes, ...idle]
    const report = score(JSON.stringify(input))
    assert.deepEqual(score(JSON.stringify(input.reverse())), report)
    assert.equal(report.events, 0)
    assert.equal(report.controls, 1)
    assert.equal(report.excluded, 60)
    assert.equal(report.thresholdMet, false)
    const separate = score(JSON.stringify([...input, ...cycle(1, 10080), ...cycle(32)]))
    assert.equal(separate.events, 2)
    assert.equal(separate.excluded, 60)
    assert.equal(separate.adaptive.early, 2)
})

test('consecutive resets stay independent despite interleaved receipts and repeats', t => {
    const { score } = fixture(t)
    const before = reading(1, start, 10)
    const late = reading(1, start + 60000, 0)
    late.receivedAt = start + 150000
    const next = { ...reading(1, start + 120000, 10), reset: before.reset + 18000 }
    const end = { ...reading(1, start + 240000, 0), reset: next.reset }
    const input = [next, before, late, end, late, next]
    const result = score(JSON.stringify(input))
    assert.equal(result.events, 2)
    assert.equal(result.excluded, 0)
    assert.deepEqual(result.fixed.leadMinutes, [1, 2])
    assert.deepEqual(score(JSON.stringify(input.reverse())), result)
})

test('a late first zero ends scoring before any refill or subsequent zero', t => {
    const { score } = fixture(t)
    const rows = Array.from({ length: 21 }, (_, i) => reading(1, start + i * 120000, 100 - i * 5))
    rows[5].remaining = 0
    rows[5].receivedAt = rows[6].receivedAt + 500
    const result = score(JSON.stringify(rows))
    assert.deepEqual(score(JSON.stringify([...rows].reverse())), result)
    assert.equal(result.events, 1)
    assert.deepEqual(result.adaptive.leadMinutes, [4])
    assert.equal(result.adaptive.early, 0)
    assert.equal(result.fixed.hits, 0)
    assert.equal(result.fixed.censored, 1)
    // A stale first zero cannot be rescued by a later, fresh one.
    rows[5].receivedAt = rows[5].observedAt + 240000
    assert.equal(score(JSON.stringify(rows)).excluded, 1)
})

test('a recovered pool with a delayed zero cannot count as a control or warn retroactively', t => {
    const { score } = fixture(t)
    const rows = Array.from({ length: 61 }, (_, i) => reading(1, start + i * 120000, 80))
    rows[2].remaining = 0
    rows[2].receivedAt = rows[3].receivedAt + 1
    rows[3].remaining = 10
    const report = score(JSON.stringify(rows))
    assert.equal(report.controls, 0)
    assert.equal(report.events, 1)
    assert.equal(report.adaptive.alerts, 0)
    assert.equal(report.fixed.falseAlarms, 0)
    assert.equal(report.fixed.censored, 1)
})
