const { test } = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { PassThrough } = require('node:stream')
const Ajv = require('ajv/dist/2020')
const { observe, windows } = require('../host/observer.cjs')
const { collect } = require('../host/headless.cjs')
const { createMonitor, diagnostics } = require('../host/monitor.cjs')
const validate = new Ajv().compile(require('../../schemas/desktop-diagnostics.schema.json'))
const quota = (usedPercent = 80, minutes = 300) => ({
    windowDurationMins: minutes,
    usedPercent,
    resetsAt: 2100000000,
})
const limits = (data) => ({ rateLimitsByLimitId: { codex: data } })
const chat = (workspaceName) => ({
    account: { type: 'chatgpt', workspaceName, email: 'unit@example.invalid' },
})

function client(replies) {
    const child = Object.assign(new EventEmitter(), {
        stdin: new PassThrough(),
        stdout: new PassThrough(),
        messages: [],
        kills: 0,
        kill() {
            this.kills++
        },
    })
    child.stdin.on('data', (chunk) => {
        const msg = JSON.parse(chunk)
        child.messages.push(msg)
        if (msg.id === undefined || !(msg.id in replies)) return
        queueMicrotask(() => {
            child.stdout.write('{"method":"irrelevant"}\n')
            child.stdout.write(JSON.stringify({ id: msg.id, result: replies[msg.id] }) + '\n')
        })
    })
    return child
}

test('native RPC uses selected instance and only returns scoped values', async () => {
    const child = client([
        {},
        chat('Studio'),
        limits({ secondary: quota(100, 10080) }),
        chat('Studio'),
    ])
    const data = await observe('chosen', {
        launch: (exe, args, opts) => {
            assert.deepEqual(args, ['app-server', '--stdio'])
            assert.equal(opts.env.CODEX_HOME, 'chosen')
            assert.equal(opts.shell, false)
            assert.equal(opts.stdio[2], 'ignore')
            return child
        },
    })
    assert.equal(data.status, 'ready')
    assert.equal(data.workspace, 'Studio')
    assert.deepEqual(data.quota, [{ minutes: 10080, remaining: 0, reset: 2100000000 }])
    assert.equal(child.kills, 1)
    assert.equal(JSON.stringify(data).includes('unit@'), false)
    assert.deepEqual(
        child.messages.map((m) => m.method),
        ['initialize', 'initialized', 'account/read', 'account/rateLimits/read', 'account/read'],
    )
    assert.equal(child.messages[2].params.refreshToken, false)
})

test('login change during RPC rejects the entire sample', async () => {
    const child = client([{}, chat('one'), limits({ primary: quota() }), chat('two')])
    const result = await observe('one', { launch: () => child })
    assert.equal(result.status, 'changed')
    assert.equal(result.quota, undefined)
    const signedOut = client([{}, { account: null }])
    assert.equal((await observe('out', { launch: () => signedOut })).status, 'login')
    assert.equal(signedOut.messages.length, 3)
})

function routed(id) {
    return {
        ...chat('Studio'),
        userId: 'same-user',
        workspaceRouting: id === undefined ? null : { chatgptAccountId: id },
    }
}
function weekly(before, accountId, after = before, key) {
    const response = { ...limits({ secondary: quota(92, 10080) }), accountId }
    return observe('chosen', { key, launch: () => client([{}, before, response, after]) })
}

test('routing change during the read discards even a matching usage reply', async () => {
    const first = routed('private-a')
    for (const [before, after] of [
        [first, routed('private-b')],
        [first, routed()],
        [routed(), first],
    ]) {
        const sample = await weekly(before, 'private-a', after)
        assert.deepEqual(sample, { status: 'changed', source: 'Codex App Server' })
    }
})

test('conflicting and malformed workspace identifiers fail closed', async () => {
    for (const id of ['private-b', ' ', false, 1, {}]) {
        const sample = await weekly(routed('private-a'), id)
        assert.deepEqual(sample, { status: 'changed', source: 'Codex App Server' })
    }
    for (const id of [null, '', ' ', 1, false, {}])
        assert.equal((await weekly(routed(id))).status, 'changed')
    assert.equal((await weekly({ ...routed(), workspaceRouting: {} })).status, 'changed')
})

test('usage-only identity is scoped separately and legacy proof stays readable', async () => {
    const legacy = routed()
    const key = Buffer.alloc(32, 1)
    const read = (login, id) => weekly(login, id, login, key)
    const a = await read(legacy, 'private-a')
    const b = await read(legacy, 'private-b')
    const old = await read(legacy, null)
    const expected = require('node:crypto')
        .createHmac('sha256', key)
        .update(JSON.stringify(['same-user', 'unit@example.invalid', 'Studio', null]))
        .digest('hex')
    assert.equal(old.fingerprint, expected)
    const both = await read(routed('private-a'), 'private-a')
    const route = await read(routed('private-a'))
    assert.equal(both.fingerprint, route.fingerprint)
    for (const sample of [a, b, old, both, route]) {
        assert.equal(sample.status, 'ready')
        assert.equal(sample.quota[0].remaining, 8)
        assert.doesNotMatch(JSON.stringify(sample), /private-|same-user|accountId|unit@/)
    }
    assert.equal(new Set([a, b, old, route].map((s) => s.fingerprint)).size, 4)
})

test('same-name workspace cannot join a different pool or extend its history', async () => {
    const { createBook, empty } = require('../host/book.cjs')
    const storage = {
        value: empty(),
        save(data) {
            this.value = data
        },
    }
    const book = createBook(storage)
    const first = await weekly(routed('private-a'), 'private-a', undefined, book.key)
    const other = await weekly(routed('private-b'), 'private-b', undefined, book.key)
    const a = book.add('a').id
    book.observe(a, first)
    assert.ok(book.bind(a, 0, first.observedAt))
    const b = book.add('b').id
    book.observe(b, other)
    assert.deepEqual(book.view().options, [])
    assert.equal(book.bind(b, 1, other.observedAt), false)
    const c = book.add('c').id
    book.observe(c, first)
    assert.ok(book.bind(c, 1, first.observedAt))
    book.observe(a, other)
    assert.equal(book.view(a).status, 'changed')
    assert.equal(book.view(a).pool, null)
    assert.equal(book.view(c).pool, 1)
    assert.equal(book.view(c).history.length, 1)
    assert.ok(storage.value.bindings[0].until)
    assert.equal(storage.value.bindings[1].until, null)
    assert.doesNotMatch(JSON.stringify([book.rows(), storage.value]), /private-|same-user|unit@/)
})

test('headless output hides workspace IDs and withholds mismatched usage', async () => {
    const { collect } = require('../host/headless.cjs')
    for (const same of [true, false]) {
        const reading = await collect(['--codex-home', __dirname], null, () =>
            weekly(routed('private-a'), same ? 'private-a' : 'private-b'),
        )
        assert.equal(reading.status, same ? 'ready' : 'changed')
        assert.equal(reading.identity, same ? 'stable-during-read' : 'unknown')
        assert.equal(reading.windows.length, same ? 1 : 0)
        assert.doesNotMatch(JSON.stringify(reading), /private-|fingerprint|Studio|same-user|unit@/)
    }
})

test('Business primary can be a single weekly window, without a session lane', async () => {
    const account = chat('C')
    account.account.planType = 'self_serve_business_prolite'
    const weekly = limits({ primary: quota(35, 10080), secondary: null })
    const child = client([{}, account, weekly, account])
    const result = await observe('chosen', { launch: () => child })
    assert.equal(result.plan, 'Business')
    assert.deepEqual(result.quota, [{ minutes: 10080, remaining: 65, reset: 2100000000 }])
    assert.deepEqual(windows({ rateLimits: { primary: quota(35, 10080) } }), result.quota)
    assert.deepEqual(
        windows({ rateLimits: { primary: quota() }, rateLimitsByLimitId: { codex: null } }),
        [],
    )
    assert.deepEqual(windows({ rateLimitsByLimitId: { feature: { primary: quota() } } }), [])
    // A plan label must never force a missing period or mask an actual one.
    const both = client([
        {},
        account,
        limits({ primary: quota(20), secondary: quota(35, 10080) }),
        account,
    ])
    assert.deepEqual(
        (await observe('chosen', { launch: () => both })).quota.map((q) => q.minutes),
        [300, 10080],
    )
})

test('offline App Server frames reach the headless client without inventing a session window', async () => {
    const account = chat('Private Studio')
    account.account.planType = 'self_serve_business_prolite'
    const reply = limits({
        primary: quota(35, 10080),
        credits: { hasCredits: true, unlimited: false, balance: '0.00' },
    })
    for (const after of [account, chat('Changed')]) {
        const child = client([{}, account, reply, after])
        const value = await collect(['--codex-home', __dirname], null,
            home => observe(home, { launch: () => child }))
        assert.doesNotMatch(JSON.stringify(value), /Private Studio|unit@example|business_prolite/)
        assert.equal(child.kills, 1)
        if (after === account) {
            assert.equal(value.status, 'ready')
            assert.equal(value.credits, 0)
            assert.ok(value.receivedAt >= value.observedAt)
            assert.deepEqual(value.windows, [{ minutes: 10080, remaining: 65, reset: 2100000000 }])
        } else {
            assert.equal(value.status, 'changed')
            assert.equal(value.credits, null)
            assert.equal(value.observedAt, null)
            assert.deepEqual(value.windows, [])
        }
    }
})

test('timeout, cancellation and missing CLI do not report known usage', async () => {
    const child = client([])
    assert.equal((await observe('one', { timeout: 8, launch: () => child })).status, 'timeout')
    assert.equal(child.kills, 1)
    const abort = new AbortController()
    const pending = observe('one', { signal: abort.signal, launch: () => client([]) })
    abort.abort()
    assert.equal((await pending).status, 'cancelled')
    const absent = client([])
    const missing = observe('two', { launch: () => absent })
    absent.emit('error', { code: 'ENOENT' })
    assert.equal((await missing).status, 'missing')
})

test('reject malformed or ambiguous limits and preserve independent periods', () => {
    for (const val of [null, true, '0', -1, 101, 4.1])
        assert.deepEqual(windows(limits({ primary: quota(val) })), [])
    assert.deepEqual(windows(limits({ primary: quota(), secondary: quota(50) })), [])
    assert.deepEqual(windows({ rateLimits: { limitId: 'different', primary: quota() } }), [])
    assert.deepEqual(
        windows(limits({ primary: quota(92, 10080), secondary: quota(20) })).map(
            (w) => w.remaining,
        ),
        [80, 8],
    )
})

test('single flight, rate limit, changed identity and no directory in snapshots', async () => {
    let n = 0,
        clock = 1
    const events = []
    const monitor = createMonitor(
        (s) => events.push(s),
        async () => {
            n++
            return { status: 'ready', fingerprint: String(n), workspace: 'Studio' }
        },
        () => clock,
        () => clock,
    )
    await monitor.poll()
    assert.equal(n, 0)
    await Promise.all([monitor.select({ generation: 1, home: 'private' }), monitor.poll()])
    await monitor.poll()
    assert.equal(n, 1)
    assert.equal(events.at(-1).status, 'ready')
    assert.doesNotMatch(JSON.stringify(events), /private|fingerprint/)
    clock += 60_001
    await monitor.poll()
    assert.equal(events.at(-1).status, 'changed')
    clock += 60_001
    await monitor.poll()
    assert.equal(n, 2)
})

test('unlink and reselect discard pending earlier observations', async () => {
    let settle, signal
    const events = []
    const monitor = createMonitor(
        (e) => events.push(e),
        (home, options) => {
            if (home === 'old')
                return new Promise((resolve) => {
                    settle = resolve
                    signal = options.signal
                })
            return Promise.resolve({ status: 'unknown' })
        },
    )
    const pending = monitor.select({ generation: 1, home: 'old' })
    await monitor.select({ generation: 2, home: 'new' })
    assert.ok(signal.aborted)
    settle({ status: 'ready', workspace: 'old' })
    await pending
    assert.equal(events.at(-1).generation, 2)
    assert.doesNotMatch(JSON.stringify(events), /old/)
    monitor.clear()
})

test('diagnostic JSON uses a closed schema with no names, values or paths', () => {
    const data = diagnostics(
        {
            status: 'ready',
            workspace: 'private',
            observedAt: 20,
            home: 'private',
            quota: [{ minutes: 300, remaining: 91 }],
        },
        '0.1.0-alpha.1',
        'win32',
        [{ scaleFactor: 1.25 }],
    )
    assert.ok(validate(data))
    assert.doesNotMatch(JSON.stringify(data), /private|91|remaining|workspace/)
    assert.equal(validate({ ...data, email: 'unexpected' }), false)
})

const business = () => ({
    ...routed('studio'),
    account: { ...chat('Studio').account, planType: 'business' },
})
const withCredits = {
    secondary: quota(92, 10080),
    credits: { hasCredits: true, unlimited: false, balance: '37.50' },
}
const sample = (reply, login = business(), after = login) =>
    observe('chosen', { launch: () => client([{}, login, reply, after]) })

test('a nonempty map without codex cannot fall back to legacy windows or credits', async () => {
    const { balance } = require('../host/windows.cjs')
    const reply = { rateLimits: withCredits, rateLimitsByLimitId: { other: withCredits } }
    assert.deepEqual(windows(reply), [])
    assert.equal(balance(reply), null)
    assert.equal((await sample(reply)).status, 'unknown')
    for (const map of [null, {}, undefined]) {
        const legacy = await sample({ ...reply, rateLimitsByLimitId: map })
        assert.equal(legacy.status, 'ready')
        assert.equal(legacy.quota[0].remaining, 8)
        assert.equal(legacy.credits, 37.5)
    }
})

test('provider denials suppress both windows and credits, even with two views', async () => {
    const { collect } = require('../host/headless.cjs')
    for (const payload of [
        { ...limits(withCredits), ordinaryUsageAllowed: false },
        limits({ ...withCredits, spendControlReached: true }),
        { rateLimits: { ...withCredits, rateLimitReachedType: 'rate_limit_reached' } },
        { ...limits(withCredits), rateLimits: { limitId: 'codex', spendControlReached: true } },
        { rateLimits: { credits: withCredits.credits }, ordinaryUsageAllowed: false },
    ]) {
        const row = await sample(payload)
        assert.equal(row.status, 'unknown')
        assert.equal(row.restricted, true)
        assert.deepEqual(row.quota, [])
        assert.equal(row.credits, null)
        const report = await collect(['--codex-home', __dirname], null, () => row)
        assert.equal(report.status, 'unknown')
        assert.deepEqual(report.windows, [])
        assert.equal(report.executionAuthorized, false)
        assert.doesNotMatch(JSON.stringify(report), /37\.5|unit@|same-user|studio|fingerprint/i)
    }
})

test('plan mismatch discards the entire sample, even with a restriction', async () => {
    for (const reply of [
        limits({ ...withCredits, planType: 'plus' }),
        { rateLimits: { ...withCredits, planType: 'plus' }, ordinaryUsageAllowed: false },
    ]) {
        assert.deepEqual(await sample(reply), { status: 'changed', source: 'Codex App Server' })
    }
    const changed = await sample({ ...limits(withCredits), ordinaryUsageAllowed: false },
        business(), routed('another'))
    assert.equal(changed.status, 'changed')
})

test('unrelated restrictions do not hide weekly zero or explicit credits', async () => {
    for (const ordinaryUsageAllowed of [null, undefined, true]) {
        const row = await sample({
            ...limits({ ...withCredits, secondary: quota(100, 10080), planType: 'business' }),
            rateLimits: { limitId: 'other', spendControlReached: true, planType: 'plus' },
            ordinaryUsageAllowed,
        })
        assert.equal(row.status, 'ready')
        assert.deepEqual(row.quota, [{ minutes: 10080, remaining: 0, reset: 2100000000 }])
        assert.equal(row.credits, 37.5)
    }
})

test('restricted observation hides prior values without writing or unbinding', async () => {
    const { createBook, empty } = require('../host/book.cjs')
    const store = { value: empty(), save(data) { this.value = data } }
    const book = createBook(store, () => Date.now() + 1000)
    const { id } = book.add('local')
    const first = await sample(limits(withCredits))
    book.observe(id, first)
    assert.ok(book.bind(id, 0, first.observedAt))
    const before = structuredClone(store.value)
    book.observe(id, await sample({ ...limits(withCredits), ordinaryUsageAllowed: false }))
    assert.equal(book.view().restricted, true)
    assert.deepEqual(book.view().quota, [])
    assert.equal(book.view().balance, undefined)
    assert.equal(book.view().pool, 1)
    assert.deepEqual(store.value, before)
    const fresh = await sample(limits({ secondary: quota(50, 10080) }))
    book.observe(id, { ...fresh, observedAt: first.observedAt + 1 })
    assert.equal(book.view().quota[0].remaining, 50)
    assert.ok(!book.view().restricted)
    book.observe(id, await sample(limits({ ...withCredits, planType: 'plus' })))
    assert.equal(book.view().pool, null)
    assert.ok(store.value.bindings[0].until)
})
