const { test } = require('node:test')
const assert = require('node:assert/strict')
const { once } = require('node:events')
const http = require('node:http')
const { endpoint, projection, createHub } = require('../host/hub.cjs')
const { createStream, consume } = require('../host/hub-stream.cjs')
const t = 1800000000000
const iso = (ms) => new Date(t + ms).toISOString()
test('unsupported service or denied read stops attempts, health never receives authorization', async () => {
    for (const status of [401, 403, 404, 200]) {
        const seen = []
        const hub = createHub({
            origin: 'https://hub.example.invalid',
            secret: 'unit-only',
            send: (s) => seen.push(s.status),
            request: async (url, options) => {
                assert.equal(url, 'https://hub.example.invalid/api/health')
                assert.equal(options.headers.Authorization, undefined)
                assert.equal(options.redirect, 'error')
                return new Response('{}', { status })
            },
        })
        await hub.start()
        assert.deepEqual(seen, ['connecting', 'rejected'])
        hub.stop()
    }
})
const device = (id) => ({
    deviceId: id,
    receivedAt: iso(0),
    updatedAt: iso(-25),
    periods: { today: { totalTokens: 10, sessions: { secret: { title: 'private title' } } } },
})
function sample() {
    const p = {
        accountKey: 'hidden-id',
        provider: 'codex',
        accountEmail: 'not-for-display',
        status: 'ok',
        updatedAt: iso(0),
        sourceDeviceId: 'first',
        windows: [
            {
                windowMinutes: 10080,
                limitId: 'codex',
                remainingPercent: 0,
                resetsAt: iso(86400000),
            },
        ],
    }
    return {
        updatedAt: iso(20),
        periods: { today: { totalTokens: 20 } },
        devices: [device('first'), device('second')],
        limits: { providers: [p, { ...p, sourceDeviceId: 'second' }] },
    }
}
// Token Monitor v0.115.0 can select just one of two simultaneous readings.
function singleWinner() {
    const raw = sample()
    for (const [index, d] of raw.devices.entries())
        d.limits = { providers: [structuredClone(raw.limits.providers[index])] }
    raw.limits.providers.pop()
    return raw
}
test('same-pool device disagreement survives either aggregate winner and clears on new evidence', () => {
    for (const field of ['remainingPercent', 'resetsAt']) {
        const raw = singleWinner()
        const other = raw.devices[1].limits.providers[0]
        other.windows[0][field] = field === 'resetsAt' ? iso(90000000) : 19
        for (const winner of [raw.devices[0], raw.devices[1]]) {
            raw.limits.providers = structuredClone(winner.limits.providers)
            const apply = createStream()
            const project = projection()
            const first = project(apply({ ...base(), stats: raw }), null, t + 30)
            assert.equal(first.windows.length, 1)
            assert.equal(first.windows[0].conflict, true)
            assert.equal(first.windows[0].remaining, null)
            assert.doesNotMatch(JSON.stringify(first), /hidden-id|not-for-display|first|second/)
            const next = apply(delta([
                { op: 'replace', path: '/limits/providers/0/updatedAt', value: iso(31) },
            ]))
            const row = project(next, null, t + 35).windows[0]
            assert.equal(row.conflict, false)
            assert.equal(row.remaining, winner.limits.providers[0].windows[0].remainingPercent)
        }
    }
})
test('device detail can only contradict the same identifiable primary window', () => {
    for (const change of [
        (p) => (p.accountKey = ''),
        (p) => (p.accountKey = 'other'),
        (p) => (p.provider = 'other'),
        (p) => (p.updatedAt = iso(-1)),
        (p) => (p.updatedAt = iso(1)),
        (p) => (p.windows[0].windowMinutes = 300),
        (p) => (p.windows[0].additional = true),
        (p) => (p.windows[0].limitId = 'other'),
        (p) => (p.windows[0].remainingPercent = null),
        (p) => (p.windows[0].resetsAt = null),
        (p) => (p.status = 'disabled'),
    ]) {
        const raw = singleWinner()
        const other = raw.devices[1].limits.providers[0]
        other.windows[0].remainingPercent = 19
        change(other)
        const project = projection()
        const [row] = project(raw, null, t + 20).windows
        assert.equal(row.conflict, false)
        assert.equal(row.remaining, 0)
        raw.limits.providers = []
        assert.deepEqual(project(raw, null, t + 20).windows, [])
    }
})
test('removed devices cannot supply a source alias or retain a conflict', () => {
    const raw = singleWinner()
    const project = projection()
    assert.equal(project(raw, null, t + 20).windows[0].source, 1)
    raw.devices.shift()
    const [row] = project(raw, null, t + 30).windows
    assert.equal(row.source, null)
    assert.equal(row.conflict, false)
})
const base = () => ({ type: 'stats', revision: 3, stats: sample() })
const delta = (patch) => ({ type: 'delta', baseRevision: 3, revision: 4, patch })
test('separate device, aggregate, provider and receipt clocks, no personal fields', () => {
    const apply = createStream()
    const raw = apply(base())
    const project = projection()
    const view = project(raw, { summary: { activeDaysComplete: true, activeDays: 5 } }, t + 80)
    assert.equal(view.historyDays, 5)
    assert.equal(view.today, 20)
    assert.equal(view.devices.length, 2)
    assert.equal(view.windows.length, 1)
    assert.equal(view.windows[0].remaining, 0)
    assert.doesNotMatch(
        JSON.stringify(view),
        /hidden-id|first|second|private title|sessions|not-for-display/,
    )
    const renewed = apply({
        type: 'freshness',
        baseRevision: 3,
        revision: 4,
        stats: {
            updatedAt: iso(250000),
            limits: { updatedAt: iso(250000) },
            devices: raw.devices.map((d) => ({ deviceId: d.deviceId, receivedAt: iso(249000) })),
        },
    })
    const later = project(renewed, null, t + 251000)
    assert.equal(later.devices[0].receivedAt, t + 249000)
    assert.equal(later.windows[0].observedAt, t)
    assert.equal(later.windows[0].remaining, null)
    assert.equal(raw.devices[0].receivedAt, iso(0))
    const next = apply({
        type: 'delta',
        baseRevision: 4,
        revision: 5,
        patch: [
            { op: 'replace', path: '/periods/today/totalTokens', value: 13 },
            { op: 'remove', path: '/devices/1' },
        ],
    })
    assert.equal(next.periods.today.totalTokens, 13)
    assert.equal(next.devices.length, 1)
    assert.equal(raw.devices.length, 2)
})
test('no link by label, independent unknown identities and conflict suppression', () => {
    const raw = sample(),
        project = projection()
    raw.limits.providers[1] = structuredClone(raw.limits.providers[1])
    raw.limits.providers[1].windows[0].remainingPercent = 13
    const view = project(raw, null, t + 10)
    assert.equal(view.windows[0].conflict, true)
    assert.equal(view.windows[0].remaining, null)
    for (const p of raw.limits.providers) delete p.accountKey
    assert.deepEqual(
        project(raw, null, t + 10).windows.map((w) => w.pool),
        [null, null],
    )
    raw.limits.providers = []
    assert.deepEqual(project(raw, null, t + 10).windows, [])
})
test('strict revision chain, atomic patch, lost frame, reconnect and legacy snapshot', () => {
    const apply = createStream()
    let prior = apply(base())
    for (const item of [
        { ...delta([]), revision: 5 },
        { ...delta([]), baseRevision: 2 },
        delta([{ op: 'remove', path: '/missing' }]),
        delta([
            { op: 'replace', path: '/devices/0/receivedAt', value: 'x' },
            { op: 'replace', path: '/devices/9/receivedAt', value: null },
        ]),
        delta([{ op: 'add', path: '/devices/7', value: device('x') }]),
        delta([{ op: 'add', path: '/constructor/x', value: 10 }]),
        { type: 'freshness', baseRevision: 3, revision: 4, stats: { devices: [] } },
        { type: 'stats', revision: 2, stats: sample() },
    ]) {
        assert.throws(() => apply(item))
        assert.equal(prior.devices[0].receivedAt, iso(0))
        assert.throws(() => apply(delta([])))
        prior = apply(base())
    }
    const upd = delta([
        { op: 'add', path: '/devices/-', value: device('new') },
        { op: 'add', path: '/a~1b~0', value: null },
    ])
    assert.equal(apply(upd)['a/b~'], null)
    assert.throws(() => apply(upd))
    assert.equal(apply({ type: 'stats', stats: sample() }).devices.length, 2)
    assert.equal(apply({ type: 'stats', stats: sample() }).devices.length, 2)
    assert.throws(() => apply(delta([])))
})
test('old streams, split chunks, CRLF, comments and premature close', async () => {
    const body =
        ': hb\r\n\r\nevent: snapshot\r\ndata: ' +
        JSON.stringify({ type: 'stats', stats: sample() }) +
        '\r\n\r\n'
    const reads = []
    const response = { body: [...Buffer.from(body)].map((b) => Buffer.from([b])) }
    await assert.rejects(
        consume(
            response,
            (r) => reads.push(r),
            () => {},
        ),
    )
    assert.equal(reads.length, 1)
})
test('use an origin only, with cleartext restricted to loopback', () => {
    for (const url of [
        'http://example.invalid',
        'https://example.invalid/api/ingest',
        'https://example.invalid/?value',
        'file:///path',
        'https://user@example.invalid',
    ])
        assert.throws(() => endpoint(url))
    assert.equal(endpoint('https://hub.example.invalid/'), 'https://hub.example.invalid')
})
test(
    'real loopback GET-only client reconnects from full snapshots and retains only a stale redacted view on stop',
    { timeout: 12000 },
    async () => {
        const requests = [],
            observations = []
        let streams = 0
        const server = http.createServer((req, res) => {
            requests.push([req.method, req.url, req.headers['x-token-monitor-stream']])
            res.setHeader('Content-Type', 'application/json')
            if (req.url === '/api/health')
                return res.end(JSON.stringify({ ok: true, role: 'hub', version: 1 }))
            if (req.url === '/api/devices?sessions=0')
                return res.end(JSON.stringify({ devices: sample().devices }))
            if (req.url === '/api/history')
                return res.end(JSON.stringify({ summary: { activeDaysComplete: false } }))
            if (req.url === '/api/stats') return res.end(JSON.stringify(sample()))
            if (req.url !== '/api/stats/stream') return res.writeHead(404).end()
            res.setHeader('Content-Type', 'text/event-stream')
            res.write('event: snapshot\ndata: ' + JSON.stringify(base()) + '\n\n')
            if (++streams === 1)
                res.end(
                    'event: delta\ndata: ' + JSON.stringify({ ...delta([]), revision: 6 }) + '\n\n',
                )
        })
        server.listen(0, '127.0.0.1')
        await once(server, 'listening')
        let finish
        const done = new Promise((resolve) => {
            finish = resolve
        })
        const hub = createHub({
            origin: 'http://127.0.0.1:' + server.address().port,
            delay: 15,
            now: () => t + 50,
            send: (state) => {
                observations.push(state)
                if (streams === 2 && state.status === 'ready') finish()
            },
        })
        try {
            void hub.start()
            await done
            hub.stop()
            assert.ok(observations.some((o) => o.status === 'offline' && o.last.today === 20))
            assert.equal(observations.at(-1).status, 'disabled')
            assert.equal(observations.at(-1).last.windows.length, 1)
            assert.equal(requests.length, 10)
            assert.ok(requests.every(([method]) => method === 'GET'))
            assert.equal(requests.filter((r) => r[2] === '4').length, 2)
            assert.doesNotMatch(
                JSON.stringify(observations),
                /hidden-id|private title|sessions|not-for-display/,
            )
        } finally {
            hub.stop()
            server.closeAllConnections()
            server.close()
        }
    },
)

const preview = (activeDays, activeDaysComplete = true) => ({
    summary: { activeDays, activeDaysComplete },
    daily: [{ date: 'private-date' }],
})

test('only a complete current Hub summary can supply active days, including zero', () => {
    const project = projection()
    for (const [value, expected] of [
        [preview(0), 0],
        [preview(365), 365],
        [preview(4, false), null],
        [preview(4, 'true'), null],
        [preview(1.5), null],
        [preview(-1), null],
        [preview('4'), null],
        [null, null],
        [{}, null],
    ]) {
        const last = project({ ...sample(), historyPreview: value }, preview(9), t)
        assert.equal(last.historyDays, expected)
        assert.doesNotMatch(JSON.stringify(last), /private-date|activeDaysComplete/)
    }
})

async function historyStream(stats, events) {
    const paths = [], states = []
    const hub = createHub({
        origin: 'https://hub.example.invalid',
        now: () => t + 60,
        send: (state) => states.push(state),
        request: async (url, options) => {
            assert.equal(options.method, 'GET')
            const route = url.split('/api/')[1]
            paths.push(route)
            if (route === 'health') return Response.json({ ok: true, role: 'hub', version: 1 })
            if (route === 'stats') return Response.json(stats)
            if (route === 'devices?sessions=0') return Response.json({ devices: [] })
            if (route === 'history') return Response.json(preview(7))
            if (route === 'stats/stream')
                return new Response(events.map((e) => 'data: ' + JSON.stringify(e) + '\n\n').join(''))
            throw Error('Unexpected route')
        },
    })
    await hub.start()
    hub.stop()
    assert.equal(states.at(-2).status, 'offline')
    assert.equal(states.at(-1).status, 'disabled')
    assert.deepEqual(states.at(-1).last, states.at(-2).last)
    assert.doesNotMatch(JSON.stringify(states), /private-date|historyPreview|historyRevision/)
    const days = states.filter((s) => s.status === 'ready').map((s) => s.last.historyDays)
    assert.equal(states.at(-1).last.historyDays, days.at(-1))
    return { paths, days }
}

test('Hub uses same-frame active days through snapshots, deltas and freshness without full history', async () => {
    const stats = { ...sample(), historyRevision: 'one', historyPreview: preview(3) }
    const { paths, days } = await historyStream(stats, [
        { ...base(), stats: { ...stats, historyPreview: preview(4), historyRevision: 'two' } },
        delta([
            { op: 'replace', path: '/historyRevision', value: 'three' },
            { op: 'replace', path: '/historyPreview', value: preview(5, false) },
        ]),
        {
            type: 'delta', baseRevision: 4, revision: 5,
            patch: [
                { op: 'replace', path: '/historyRevision', value: 'four' },
                { op: 'replace', path: '/historyPreview', value: preview(6) },
            ],
        },
        { type: 'freshness', baseRevision: 5, revision: 6, stats: { devices: stats.devices } },
    ])
    assert.deepEqual(days, [3, 4, null, 6, 6])
    assert.deepEqual(paths, ['health', 'stats', 'devices?sessions=0', 'stats/stream'])
})

test('legacy history fallback is limited to the original revision and yields to inline evidence', async () => {
    const stats = { ...sample(), historyRevision: 'one' }
    const { paths, days } = await historyStream(stats, [
        { ...base(), stats },
        delta([{ op: 'replace', path: '/historyRevision', value: 'two' }]),
        { type: 'stats', revision: 5, stats: { ...stats, historyPreview: preview(0) } },
        { type: 'stats', revision: 6, stats },
    ])
    assert.deepEqual(days, [7, 7, null, 0, null])
    assert.equal(paths.filter((p) => p === 'history').length, 1)
})
