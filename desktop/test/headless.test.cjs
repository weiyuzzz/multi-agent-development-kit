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
            status, fingerprint: 'private', workspace: 'private',
            quota: [{ minutes: 300, remaining: 32, reset: 4_000_000_000 }],
        }))
        assert.equal(value.windows.length, status === 'ready' ? 1 : 0)
        assert.equal(JSON.stringify(value).includes('private'), false)
    }
})
test('No default home or unbounded status input', async () => {
    await assert.rejects(collect([], null))
    await assert.rejects(collect(['--codex-home', '.'], null))
    await assert.rejects(collect(['--claude-auth'], input('x'.repeat(262144))))
    await assert.rejects(collect(['--claude-status'], Readable.from([Buffer.from('{')])))
})
