const test = require('node:test')
const assert = require('node:assert/strict')
const { Readable } = require('node:stream')
const { collect, claudeStatus } = require('../host/headless.cjs')

const input = (value) => Readable.from([Buffer.from(JSON.stringify(value))])
test('Status line is context, not billable usage or a binding', async () => {
    const value = await collect(['--claude-status'], input({
        session_id: 'private', cwd: '/private', transcript_path: 'private',
        rate_limits: { seven_day: { used_percentage: 2.7, resets_at: 4_000_000_000 } },
        context_window: { total_input_tokens: 125, total_output_tokens: 0 },
    }), () => assert.fail('unselected provider'))
    assert.deepEqual(value.contextTokens, { input: 125, output: 0 })
    assert.deepEqual(value.windows, [{ minutes: 10080, remaining: 97, reset: 4_000_000_000 }])
    assert.equal(value.sessionPresent, true)
    assert.equal(value.taskBound, false)
    assert.equal(value.executionAuthorized, false)
    assert.equal(JSON.stringify(value).includes('private'), false)
})
test('Invalid and expired readings remain unknown', () => {
    const value = claudeStatus({
        rate_limits: {
            five_hour: { used_percentage: 1, resets_at: 100 },
            seven_day: { used_percentage: -1, resets_at: 2000 },
        },
        context_window: { total_input_tokens: '1' },
    }, 100000)
    assert.equal(value.status, 'unknown')
    assert.deepEqual(value.windows, [])
    assert.deepEqual(value.contextTokens, { input: null, output: null })
})
test('Auth changes do not carry the prior identity or session', async () => {
    for (const [loggedIn, status] of [[true,'signed-in'], [false,'signed-out'], [1,'unknown']]) {
        const value = await collect(['--claude-auth'], input({ loggedIn, email: 'private' }))
        assert.equal(value.status, status)
        assert.equal(value.identity, 'unknown')
        assert.equal(JSON.stringify(value).includes('private'), false)
    }
})
test('Codex only returns verified windows, never reads stdin', async () => {
    for (const status of ['ready', 'changed', 'login']) {
        const value = await collect(['--codex-home', __dirname], null, async () => ({
            status, fingerprint: 'private', workspace: 'private', observedAt: Date.now(),
            quota: [{ minutes: 300, remaining: 32, reset: 4_000_000_000 }],
        }))
        assert.equal(value.windows.length, status === 'ready' ? 1 : 0)
        assert.equal(JSON.stringify(value).includes('private'), false)
    }
})

const now = 2_000_000_000_000
const reset = now / 1000 + 1
const week = { minutes: 10080, remaining: 0, reset }
const codex = sample => collect(['--codex-home', __dirname], null, async () => ({
    status: 'ready', fingerprint: 'private', observedAt: now - 1000, ...sample,
}), () => now)

test('a credits-only Codex response is not an empty success or a percentage', async () => {
    for (const credits of [0, 7.25]) {
        const value = await codex({ credits, quota: [] })
        assert.equal(value.status, 'ready')
        assert.equal(value.credits, credits)
        assert.equal(value.observedAt, now - 1000)
        assert.equal(value.receivedAt, now)
        assert.deepEqual(value.windows, [])
    }
    for (const credits of [null, -1, '0', NaN, Infinity]) {
        const value = await codex({ credits, quota: [] })
        assert.equal(value.status, 'unknown')
        assert.equal(value.credits, null)
    }
})

test('only current Codex windows survive the second identity read', async () => {
    const expired = { minutes: 300, remaining: 71, reset: now / 1000 }
    const value = await codex({ credits: 0, quota: [expired, { ...week, label: 'private' }] })
    assert.equal(value.status, 'ready')
    assert.deepEqual(value.windows, [week])
    assert.equal(value.credits, 0)
    assert.equal(JSON.stringify(value).includes('private'), false)
    assert.equal((await codex({ quota: [expired] })).status, 'unknown')
    assert.equal((await codex({ quota: [week], observedAt: now - 239999 })).status, 'ready')
    for (const observedAt of [undefined, null, now + 1, now - 240000]) {
        const result = await codex({ observedAt, credits: 7, quota: [week] })
        assert.equal(result.status, 'unknown')
        assert.deepEqual(result.windows, [])
        assert.equal(result.credits, null)
    }
})

test('a changed or missing Codex identity never carries a previous observation', async () => {
    for (const state of [{ status: 'changed' }, { status: 'login' }, { fingerprint: null }]) {
        const result = await codex({ ...state, quota: [week], credits: 9 })
        assert.equal(result.identity, 'unknown')
        assert.notEqual(result.status, 'ready')
        assert.equal(result.observedAt, null)
        assert.deepEqual(result.windows, [])
        assert.equal(result.credits, null)
    }
})

test('gateway limits are independent of subscription windows, spend and token counts', () => {
    const entry = { used_percentage: 3.2, resets_at: reset, limit_usd: 999, period: 'private' }
    const cases = [
        [0, 100, false],
        [3.2, 96, false],
        [100, 0, false],
        [105.5, 0, true],
    ]
    for (const [used, remaining, overLimit] of cases) {
        const spend_limit = { ...entry, used_percentage: used }
        const result = claudeStatus({ rate_limits: { spend_limit } }, now)
        assert.equal(result.status, 'observed')
        assert.deepEqual(result.spendLimit, { remaining, reset, overLimit })
        assert.deepEqual(result.windows, [])
        assert.deepEqual(result.contextTokens, { input: null, output: null })
        assert.doesNotMatch(JSON.stringify(result), /private|999|usd/)
    }
    for (const invalid of [
        { resets_at: now / 1000 },
        { used_percentage: -1 },
        { used_percentage: '5' },
        { used_percentage: Infinity },
        { resets_at: null },
    ]) {
        const result = claudeStatus({
            rate_limits: { spend_limit: { ...entry, ...invalid }, seven_day: entry },
        }, now)
        assert.equal(result.spendLimit, null)
        assert.deepEqual(result.windows, [{ minutes: 10080, remaining: 96, reset }])
    }
})

test('No default home or unbounded status input', async () => {
    await assert.rejects(collect([], null))
    await assert.rejects(collect(['--codex-home', '.'], null))
    await assert.rejects(collect(['--claude-auth'], input('x'.repeat(262144))))
    await assert.rejects(collect(['--claude-status'], Readable.from([Buffer.from('{')])))
})

for (const [label, mode, json] of [
    ['conflicting login', '--claude-auth', '{"loggedIn":false,"loggedIn":true}'],
    ['escaped login key', '--claude-auth', '{"loggedIn":true,"logged\\u0049n":false}'],
    ['window usage', '--claude-status',
        '{"rate_limits":{"five_hour":{"used_percentage":100,"used_percentage":0,"resets_at":4000000000}}}'],
    ['spend limit', '--claude-status',
        '{"rate_limits":{"spend_limit":null,"spend_limit":{"used_percentage":111,"resets_at":4000000000}}}'],
    ['identical fields inside an array', '--claude-status', '{"extra":[{"a":0,"a":0}]}'],
]) {
    test('Reject ambiguous Claude input: ' + label, async () => {
        const stream = Readable.from([Buffer.from(json)])
        await assert.rejects(collect([mode], stream), /Duplicate/)
    })
}

test('Claude input rejects invalid UTF-8 even in an ignored field', async () => {
    const bytes = Buffer.from('{"loggedIn":true,"extra":"\xff"}', 'latin1')
    for (const mode of ['--claude-status', '--claude-auth'])
        await assert.rejects(collect([mode], Readable.from([bytes])))
})

test('A split BOM and multibyte text count toward the Claude byte limit', async () => {
    const text = '\uFEFF' + JSON.stringify({
        loggedIn: true, extra: [{ name: '汉:"\\' }, { name: 'é' }], 'a:b': null,
    })
    const data = Buffer.from(text + ' '.repeat(262144 - Buffer.byteLength(text)))
    const split = data.indexOf('汉') + 1
    const chunks = [data.subarray(0, 2), data.subarray(2, split), data.subarray(split)]
    const auth = await collect(['--claude-auth'], Readable.from(chunks))
    assert.equal(auth.status, 'signed-in')
    await assert.rejects(collect(['--claude-auth'], Readable.from([...chunks, Buffer.from(' ')])))
    await assert.rejects(collect(['--claude-auth'], Readable.from([Buffer.from('\uFEFF' + text)])))
})
