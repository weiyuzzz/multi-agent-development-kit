const { test } = require('node:test')
const assert = require('node:assert/strict')
const { resolve } = require('node:path')
const { launchOptions, reviewer } = require('../host/transfer.cjs')

const args = ['--project-repository', 'one/control', '--device', 'leader-a',
    '--baseline', 'b1', '--state-dir', resolve('state'), '--planning', resolve('plan'),
    '--heartbeat-dir', resolve('heartbeats'), '--quota-snapshot', resolve('quota'),
    '--handoff-id', 'handoff-id', '--to-worker', 'worker-b']
function options(values = args) {
    const env = {
        MADK_DESKTOP_TRANSFER_ARGS: JSON.stringify(values),
        MADK_DESKTOP_LEADER_CLI: resolve('madk.exe'),
        MADK_DESKTOP_TRANSFER_ISSUE: 'one/business#1',
    }
    const result = launchOptions(env)
    assert.deepEqual(env, {})
    return result
}
const config = options()
const approval = 'a'.repeat(64)
function evidence(status = 'preview') {
    return {
        issue: config.issue, worker: config.worker, handoff_id: config.id,
        previous: 'old', assignment_id: 'next', from_session: 's1',
        status, expires: 500, execution_authorized: false,
        published: status === 'published', released: status !== 'awaiting_stop_confirmation',
        checkpoint: 'c'.repeat(40), revision: 'd'.repeat(40), branch: 'feat/work',
        completed: ['code'], blockers: [], remaining: ['test'], tests_run: [],
        approval, reason: 'eligible_online_with_capacity_and_independent_release',
        checklist: [{ id: 'ac-1', description: 'test', passes: false }],
        previous_checklist: [{ id: 'ac-1', description: 'test', passes: true }],
    }
}
test('only operator-defined read arguments are accepted', () => {
    assert.equal(launchOptions({}), undefined)
    assert.equal(config.worker, 'worker-b')
    assert.equal(options([...args, '--apply']).invalid, true)
    assert.equal(options(['--apply', ...args.slice(1)]).invalid, true)
    assert.equal(options([...args.slice(0, -1), '--apply']).invalid, true)
    assert.equal(options(['--device', ...args.slice(1)]).invalid, true)
})
test('preview exposes no approval, unreleased and published evidence cannot write', async () => {
    for (const state of ['awaiting_stop_confirmation', 'published']) {
        let calls = 0
        const host = reviewer(config, () => assert.fail(), async (_, argv) => {
            calls++
            assert.deepEqual(argv, ['leader', 'transfer', ...args, '--expires', '500'])
            return evidence(state)
        }, () => 200)
        const result = await host.request('preview')
        assert.equal(result.status, state)
        assert.equal(result.ticket, undefined)
        assert.equal(result.approval, undefined)
        await host.request('confirm')
        assert.equal(calls, 1)
    }
})
test('single-use approval after independent release, including partial publication', async () => {
    for (const mode of ['repair', 'preview']) {
        const calls = []
        const host = reviewer(config, async () => true, async (file, argv) => {
            calls.push(argv)
            return evidence(argv.includes('--apply') ? 'published' : mode)
        }, () => 200)
        const view = await host.request('preview')
        assert.equal(view.status, mode)
        assert.ok(!JSON.stringify(view).includes(approval))
        const published = await host.request('confirm', view.ticket)
        assert.equal(published.status, 'published')
        assert.deepEqual(calls[1], [...calls[0], '--apply', '--approve-transfer', approval])
        await host.request('confirm', view.ticket)
        assert.equal(calls.length, 2)
    }
})
test('in-flight confirmation cannot be repeated, revived after lock or used after expiry', async () => {
    for (const action of ['clear', 'expire', 'cancel']) {
        let finish, time = 200, calls = 0
        const host = reviewer(config, () => new Promise(resolve => { finish = resolve }), async () => {
            calls++
            return evidence()
        }, () => time)
        const view = await host.request('preview')
        const first = host.request('confirm', view.ticket)
        const second = await host.request('confirm', view.ticket)
        assert.equal(second.status, 'unavailable')
        if (action === 'clear') host.clear()
        if (action === 'expire') time = 500
        finish(action !== 'cancel')
        const result = await first
        assert.equal(result.status, action === 'cancel' ? 'cancelled' : 'unknown')
        await host.request('confirm', view.ticket)
        assert.equal(calls, 1)
    }
})
test('unknown write outcome requires fresh readback, no automatic resend or CLI leak', async () => {
    const calls = []
    const host = reviewer(config, () => true, async (_, argv) => {
        calls.push(argv)
        if (argv.includes('--apply')) throw Error('private path')
        return evidence(calls.length === 1 ? 'preview' : 'published')
    }, () => 200)
    const view = await host.request('preview')
    assert.deepEqual(await host.request('confirm', view.ticket), { status: 'unknown' })
    await host.request('confirm', view.ticket)
    assert.equal((await host.request('preview')).status, 'published')
    assert.deepEqual(calls[2], calls[0])
    assert.equal(calls.length, 3)
})
test('mismatched issue, worker, checklist, release or readback are never accepted', async () => {
    for (const delta of [{ issue: 'other/business#1' }, { worker: 'other' }, { released: false },
        { execution_authorized: true }, { checklist: [] }, { approval: null }, { from_session: 'a\nb' }]) {
        const host = reviewer(config, () => true, async () => ({ ...evidence(), ...delta }), () => 200)
        assert.deepEqual(await host.request('preview'), { status: 'unavailable' })
    }
    const host = reviewer(config, () => true, async (_, argv) => argv.includes('--apply')
        ? { ...evidence('published'), assignment_id: 'different' } : evidence(), () => 200)
    const view = await host.request('preview')
    assert.deepEqual(await host.request('confirm', view.ticket), { status: 'unknown' })
})

test('publication and repair must echo the preview evidence, even when IDs and SHA match', async () => {
    const original = { command: 'test', result: 'ok · done' }
    for (const status of ['preview', 'repair']) {
        for (const delta of [
            { branch: 'feat/other' },
            { from_session: 's2' },
            { previous_checklist: [{ id: 'ac-1', description: 'test', passes: false }] },
            {
                previous_checklist: [{ id: 'ac-1', description: 'other', passes: true }],
                checklist: [{ id: 'ac-1', description: 'other', passes: false }],
            },
            { completed: ['different'] },
            { remaining: [] },
            { blockers: ['new blocker'] },
            { tests_run: [{ command: 'test', result: 'failed' }] },
            // The display string is identical. Compare command and result separately.
            { tests_run: [{ command: 'test · ok', result: 'done' }] },
        ]) {
            let writes = 0, calls = 0
            const host = reviewer(config, () => true, async (_, argv) => {
                calls++
                if (argv.includes('--apply')) {
                    writes++
                    return { ...evidence('published'), tests_run: [original], ...delta }
                }
                return { ...evidence(writes ? 'published' : status), tests_run: [original] }
            }, () => 200)
            const view = await host.request('preview')
            assert.deepEqual(await host.request('confirm', view.ticket), { status: 'unknown' })
            assert.deepEqual(await host.request('confirm', view.ticket), { status: 'unknown' })
            assert.equal(calls, 2)
            const reread = await host.request('preview')
            assert.equal(reread.status, 'published')
            assert.equal(reread.ticket, undefined)
            assert.equal(writes, 1)
        }
    }
})

test('the management revision may advance while publishing the same handoff', async () => {
    const revision = 'e'.repeat(40)
    const host = reviewer(config, () => true, async (_, argv) => argv.includes('--apply')
        ? { ...evidence('published'), revision, tests_run: [{ result: 'ok', command: 'test' }] }
        : { ...evidence(), tests_run: [{ command: 'test', result: 'ok' }] }, () => 200)
    const view = await host.request('preview')
    const result = await host.request('confirm', view.ticket)
    assert.equal(result.status, 'published')
    assert.equal(result.revision, revision)
    assert.deepEqual(result.tests, ['test · ok'])
    assert.equal(result.approval, undefined)
})

test('duplicate CLI fields invalidate preview and readback, including escaped keys', async (t) => {
    const fs = require('node:fs')
    const cwd = process.cwd()
    const dir = fs.mkdtempSync(resolve(require('node:os').tmpdir(), 'transfer-'))
    t.after(() => {
        process.chdir(cwd)
        fs.rmSync(dir, { recursive: true, force: true })
    })
    // Run the real execFile path against a temporary Node script named "leader".
    process.chdir(dir)
    function reply(data, duplicate = false) {
        const json = JSON.stringify(data)
        const raw = duplicate ? '{"branc\\u0068":"other",' + json.slice(1) : json
        fs.writeFileSync('leader', 'process.stdout.write(' + JSON.stringify(raw) + ')')
    }
    const host = reviewer({ ...config, cli: process.execPath }, () => true, undefined, () => 200)
    reply(evidence(), true)
    assert.deepEqual(await host.request('preview'), { status: 'unavailable' })
    reply(evidence())
    const view = await host.request('preview')
    assert.equal(view.status, 'preview')
    reply(evidence('published'), true)
    assert.deepEqual(await host.request('confirm', view.ticket), { status: 'unknown' })
    reply(evidence('published'))
    assert.equal((await host.request('preview')).status, 'published')
})
