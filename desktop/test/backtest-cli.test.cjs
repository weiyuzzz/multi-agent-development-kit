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
