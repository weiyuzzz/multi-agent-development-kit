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
