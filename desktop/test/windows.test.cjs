const { test } = require('node:test')
const assert = require('node:assert/strict')
const { mkdtempSync, readFileSync, writeFileSync } = require('node:fs')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { balance, record, project, lifetime } = require('../host/windows.cjs')
const { legacySummary, legacyView, parseLegacySummary } = require('../host/legacy.cjs')
const { empty, archive, createBook } = require('../host/book.cjs')
const { check } = require('../host/validation.cjs')
const { account } = require('../host/observer.cjs')

const t = 1800000000000
const week = { minutes: 10080, remaining: 8, reset: t / 1000 + 360000 }
const short = { minutes: 300, remaining: 80, reset: t / 1000 + 1000 }
function sample(observedAt = t, quota = [week], fingerprint = 'a'.repeat(64)) {
    return { observedAt, quota, status: 'ready', fingerprint, workspace: 'Studio' }
}
function memory() {
    return {
        value: empty(),
        save(next) {
            check(next)
            this.value = next
        },
    }
}

test('simultaneous or staggered observations and replays cannot mask a low weekly window', () => {
    for (const delta of [0, 60000]) {
        const pool = { history: [] }
        record(pool, sample(t + delta, [short]), t + delta)
        record(pool, sample(), t + delta + 5)
        record(pool, sample(), t + delta + 9)
        record(pool, sample(t - 1000, [{ ...week, remaining: 93 }]), t + delta + 10)
        const readings = project(pool.history, t + delta + 20)
        assert.deepEqual(
            readings.map((s) => [s.minutes, s.remaining]),
            [
                [300, 80],
                [10080, 8],
            ],
        )
        assert.equal(readings[1].receivedAt, t + delta + 5)
        assert.equal(pool.history.length, 3)
        assert.equal(project(pool.history, t + lifetime)[1].state, 'stale')
        assert.equal(project(pool.history, t + lifetime)[0].state, delta ? 'current' : 'stale')
    }
})
test('zero, missing values, balance, current period reset, conflicts and future clocks', () => {
    const pool = { history: [] }
    assert.deepEqual(project(pool.history, t), [])
    const credits = balance({ rateLimits: { credits: { hasCredits: true, balance: '0.50' } } })
    assert.equal(credits, 0.5)
    for (const balanceValue of ['-1', ' ', true, 'NaN', '1e6'])
        assert.equal(
            balance({ rateLimits: { credits: { hasCredits: true, balance: balanceValue } } }),
            null,
        )
    assert.equal(
        balance({ rateLimits: { credits: { hasCredits: true, balance: '1', unlimited: true } } }),
        null,
    )
    record(
        pool,
        { ...sample(t, [{ ...short, remaining: 0, reset: t / 1000 + 10 }, week]), credits },
        t,
    )
    assert.deepEqual(
        project(pool.history, t).map((s) => [s.unit, s.remaining]),
        [
            ['credits', 0.5],
            ['percent', 0],
            ['percent', 8],
        ],
    )
    record(pool, sample(t, [{ ...week, remaining: 9 }]), t)
    assert.deepEqual(
        project(pool.history, t + 10000).map((s) => s.state),
        ['current', 'reset', 'conflict'],
    )
    assert.equal(project(pool.history, t)[2].remaining, null)
    record(pool, sample(t + 500), t)
    assert.equal(project(pool.history, t + 1000)[2].state, 'future')
    assert.throws(() => record(pool, sample(t, [{ ...week, remaining: null }]), t))
})
test('three instances require manual confirmation and share just one history per verified pool', () => {
    const storage = memory()
    let now = t + 20
    const book = createBook(storage, () => now)
    const a = book.add('first').id
    book.observe(a, sample())
    assert.equal(book.bind(a, 0, t + 1), false)
    assert.equal(book.bind(a, 0, t), true)
    assert.equal(book.note(a, 'Internal'), true)
    assert.equal(book.note(a, '\u202ehidden'), false)
    assert.equal(book.add('first').exists, true)
    const b = book.add('second').id
    book.observe(b, sample())
    assert.deepEqual(book.view().options, [{ id: 1, note: 'Internal' }])
    assert.deepEqual(book.view().quota, [])
    assert.equal(book.bind(b, 1, t), true)
    assert.equal(book.view().history.length, 1)
    assert.equal(book.view().history[0].receivedAt, t + 20)
    const c = book.add('third').id
    book.observe(c, sample(t, [short], 'b'.repeat(64)))
    assert.equal(book.bind(c, 1, t), false)
    assert.equal(book.bind(c, 0, t), true)
    assert.deepEqual(
        book.view().instances.map((s) => s.pool),
        [1, 1, 2],
    )
    assert.equal(storage.value.pools.length, 2)
    book.observe(c, sample(t, [week], 'a'.repeat(64)))
    assert.equal(book.view().status, 'changed')
    assert.equal(book.view().pool, null)
    assert.equal(book.add('third').retired, c)
    book.observe(c, sample())
    assert.equal(book.view().status, 'loading')
    book.focus(a)
    now += lifetime
    book.observe(b, { status: 'unknown' })
    assert.equal(book.view().quota[0].state, 'stale')
    assert.equal(book.view().quota[0].observedAt, t)
    book.observe(a, { status: 'login' })
    assert.equal(book.view().pool, null)
    book.remove(b)
    assert.ok(storage.value.bindings.every((b) => b.until))
    assert.doesNotMatch(JSON.stringify(storage.value), /first|second|third|Studio/)
    assert.doesNotMatch(JSON.stringify(book.view()), /proof|fingerprint|salt/)
})
test('same email, different workspace or user ID and missing workspace cannot reuse a pool', () => {
    const b = createBook(memory(), () => t)
    function select(home, workspaceName, userId) {
        const id = b.add(home).id
        b.observe(id, {
            ...sample(),
            ...account(
                {
                    userId,
                    account: {
                        email: 'demo@example.invalid',
                        type: 'chatgpt',
                        workspaceName,
                        planType: 'business',
                    },
                },
                b.key,
            ),
        })
        return id
    }
    assert.ok(b.bind(select('a', 'One', '1'), 0, t))
    for (const id of [
        () => select('b', 'Two', '1'),
        () => select('c', 'One', '2'),
        () => select('d', null, '1'),
    ]) {
        assert.equal(b.bind(id(), 1, t), false)
        assert.deepEqual(b.view().options, [])
    }
    assert.equal(b.bind(select('e', null, '1'), 0, t), true)
    assert.equal(b.bind(select('f', null, '1'), 2, t), false)
})
test('future and expired manual approvals fail closed and a failed save leaves the old snapshot', () => {
    let now = t
    const db = memory()
    const book = createBook(db, () => now)
    const id = book.add('a').id
    book.observe(id, sample(t + 1))
    assert.equal(book.bind(id, 0, t + 1), false)
    book.observe(id, sample())
    now += lifetime
    assert.equal(book.bind(id, 0, t), false)
    book.observe(id, sample(now))
    db.save = () => {
        throw Error('unavailable')
    }
    assert.throws(() => book.bind(id, 0, now))
    assert.equal(book.view().pool, null)
    assert.equal(db.value.pools.length, 0)
})
test('restart requires explicit rebinding, encrypted storage failures do not overwrite data', () => {
    const file = join(mkdtempSync(join(tmpdir(), 'madk-archive-')), 'test.bin')
    // Only the file format boundary is stubbed. Electron live tests exercise Windows safeStorage.
    const storage = {
        isEncryptionAvailable: () => true,
        encryptString: (s) => Buffer.from(s),
        decryptString: (v) => v.toString(),
    }
    const book = createBook(archive(file, storage), () => t)
    const id = book.add('a').id
    book.observe(id, sample())
    book.bind(id, 0, t)
    const recovered = createBook(archive(file, storage), () => t + 100)
    const newId = recovered.add('a').id
    recovered.observe(newId, sample())
    assert.equal(recovered.view().pool, null)
    assert.ok(recovered.bind(newId, 1, t))
    assert.equal(recovered.view().history.length, 1)
    const restored = archive(file, storage).value
    assert.equal(restored.bindings[0].until, t + 100)
    assert.equal(restored.bindings[1].until, null)
    assert.throws(() => archive(file, { isEncryptionAvailable: () => false }))
    restored.pools[0].history[0].remaining = 101
    const invalid = JSON.stringify(restored)
    writeFileSync(file, invalid)
    assert.throws(() => archive(file, storage))
    assert.equal(readFileSync(file, 'utf8'), invalid)
})
function summary(changes = {}) {
    const date = new Date(t).toISOString()
    return {
        schema_version: '1.0',
        account_id: 'alias',
        observed_at: date,
        reset_at: new Date(t + 60_000).toISOString(),
        generated_at: date,
        confidence: 'measured',
        state: 'known',
        observation_count: 1,
        remaining_percent: 0,
        hint: 'pause',
        ...changes,
    }
}
test('legacy input rejects duplicate decoded fields before interpreting the reading', () => {
    const raw = JSON.stringify(summary({ confidence: 'high' }))
    const fields = [
        '"remaining_percent":96',
        '"remaining_\\u0070ercent":96',
        '"confidence":"unknown"',
        '"state":"conflict"',
        '"account_id":"other"',
    ]
    for (const field of fields) {
        for (const text of ['{' + field + ',' + raw.slice(1), raw.slice(0, -1) + ',' + field + '}'])
            assert.throws(() => parseLegacySummary(text, t), /Duplicate JSON field/)
    }
    assert.deepEqual(parseLegacySummary(raw, t), legacySummary(summary(), t))
})

test('legacy summary remains read only and unwindowed, including old Worker confidence', () => {
    for (const confidence of ['high', 'measured', 'reported', 'estimated']) {
        const legacy = Object.freeze(summary({ confidence }))
        const raw = JSON.stringify(legacy)
        for (let i = 0; i < 2; i++)
            assert.deepEqual(legacySummary(legacy, t), {
                remaining: 0,
                unit: 'legacy-percent',
                observedAt: t,
                validFrom: t,
                expiresAt: t + 60_000,
                state: 'known',
            })
        assert.equal(JSON.stringify(legacy), raw)
    }
    for (const bad of [{ other: true }, { remaining_percent: 101 }, { confidence: 'typo' },
        { confidence: 'high', account_id: '../file' }, { reset_at: '2026-02-30T12:00:00Z' }])
        assert.equal(legacySummary(summary(bad), t), null)
})
test('legacy worker summaries require a verified reading and reset even for a saved known value', () => {
    for (const changes of [
        { observed_at: null }, { reset_at: null }, { remaining_percent: null },
        { confidence: null }, { confidence: 'unknown' }, { observation_count: 0 },
    ]) {
        const view = legacySummary(summary(changes), t)
        assert.equal(view.remaining, null)
        assert.equal(view.state, 'unverified')
    }
    for (const state of ['expired', 'unknown', 'unverified', 'conflict']) {
        const view = legacySummary(summary({ state }), t)
        assert.equal(view.state, state)
        assert.equal(view.remaining, null)
    }
})
test('legacy summary tests the actual instant, including offsets and fractional milliseconds', () => {
    const row = summary({
        observed_at: '2026-12-30T12:00:00.000001+08:00',
        generated_at: '2026-12-30T04:00:00.000002Z',
        reset_at: '2026-12-29T23:00:01.000001-05:00',
    })
    const start = Date.parse('2026-12-30T04:00:00Z')
    for (const [delta, state] of [[0, 'conflict'], [1, 'known'], [1000, 'known'], [1001, 'expired']]) {
        const view = legacySummary(row, start + delta)
        assert.equal(view.state, state)
        assert.equal(view.remaining, state === 'known' ? 0 : null)
    }
    assert.equal(legacySummary(summary(), t + 60_000).remaining, null)
    assert.equal(legacySummary(summary(), t - 1).remaining, null)
    assert.equal(legacySummary(summary({ generated_at: new Date(t + 1).toISOString() }), t).remaining, null)
    assert.equal(legacySummary(summary({ generated_at: new Date(t - 1).toISOString() }), t).remaining, null)
    const reversed = { ...row, observed_at: row.generated_at, generated_at: row.observed_at }
    assert.equal(legacySummary(reversed, start + 10).state, 'conflict')
    for (const field of ['observed_at', 'generated_at', 'reset_at']) {
        const invalid = { ...row, [field]: '2026-12-30T04:00:00.0000005Z' }
        assert.equal(legacySummary(invalid, start + 10), null)
    }
    const item = legacySummary(summary(), t)
    assert.equal(legacyView(item, t - 1).remaining, null)
    assert.equal(legacyView(item, t + 60_000).remaining, null)
    assert.equal(legacyView(legacyView(item, t + 60_000), t).remaining, null)
})
test('disconnect all closes only this session in a single atomic save', () => {
    const storage = memory()
    let now = t + 10
    const old = createBook(storage, () => t)
    const oldId = old.add('prior').id
    old.observe(oldId, sample())
    assert.ok(old.bind(oldId, 0, t))
    const b = createBook(storage, () => now)
    for (const home of ['one', 'two', 'three']) {
        const id = b.add(home).id
        b.observe(id, sample())
        assert.ok(b.bind(id, 0, t))
    }
    b.add('unbound')
    const saved = storage.save
    let writes = 0
    storage.save = function(next) { writes++; saved.call(this, next) }
    now += 2000
    b.disconnectAll()
    assert.equal(writes, 1)
    assert.deepEqual(storage.value.bindings.map(v => v.until), [null, now, now, now])
    assert.deepEqual(b.view(), { status: 'idle', instances: [] })
    b.disconnectAll()
    b.add('other')
    b.disconnectAll()
    assert.equal(writes, 1)
})

test('failed disconnect save never commits a subset of bindings', () => {
    const storage = memory()
    const b = createBook(storage, () => t + 100)
    for (const home of ['a','b']) {
        const id = b.add(home).id
        b.observe(id, sample())
        assert.ok(b.bind(id, 0, t))
    }
    const save = storage.save
    storage.save = () => { throw Error('disk full') }
    assert.throws(() => b.disconnectAll(), /disk full/)
    assert.deepEqual(storage.value.bindings.map(v => v.until), [null, null])
    storage.save = save
    b.disconnectAll()
    assert.deepEqual(storage.value.bindings.map(v => v.until), [t + 100, t + 100])
})
