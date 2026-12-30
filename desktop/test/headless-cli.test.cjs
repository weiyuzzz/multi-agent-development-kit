const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const cli = path.resolve(__dirname, '../host/headless.cjs')

test('headless CLI works without a desktop, an installed provider or a default account', t => {
    t.diagnostic('MADK headless: ' + [process.platform, os.release(), process.arch, process.version].join(' '))
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'madk cli-'))
    t.after(() => fs.rmSync(root, { recursive: true, force: true }))
    // Never inherit provider credentials, a logged-in home, PATH, or display variables.
    const env = {
        HOME: root, USERPROFILE: root, LOCALAPPDATA: root, APPDATA: root,
        PATH: root, TMP: root, TEMP: root, TMPDIR: root,
    }
    if (process.platform === 'win32') env.SYSTEMROOT = process.env.SYSTEMROOT
    function run(args, input, expected = 0) {
        const result = spawnSync(process.execPath, [cli, ...args], {
            cwd: root, env, windowsHide: true, input, encoding: 'utf8', timeout: 30000,
        })
        assert.ifError(result.error)
        assert.equal(result.status, expected)
        assert.ok(!result.stderr.includes(root))
        if (expected) {
            assert.equal(result.stdout, '')
            assert.ok(!result.stderr.includes('private-marker'))
            assert.match(result.stderr, /Expected --claude-status/)
            return
        }
        assert.equal(result.stderr, '')
        assert.equal(result.stdout.trim().split('\n').length, 1)
        const value = JSON.parse(result.stdout)
        assert.equal(value.platform, process.platform)
        assert.equal(value.taskBound, false)
        assert.equal(value.executionAuthorized, false)
        assert.equal(value.identity, 'unknown')
        assert.ok(!JSON.stringify(value).includes(JSON.stringify(root).slice(1, -1)))
        return value
    }

    run([], '', 2)
    run(['--codex-home', '.'], '', 2)
    const args = ['--codex-home', root]
    const first = run(args, 'not JSON')
    assert.equal(first.provider, 'codex')
    assert.equal(first.status, 'missing')
    assert.deepEqual(first.windows, [])

    run(['--claude-status'], '{', 2)
    run(['--claude-auth'], '{"loggedIn":false,"loggedIn":true,"name":"private-marker"}', 2)
    run(['--claude-status'], '{"context_window":{"total_input_tokens":5,"total_input_tokens":0}}', 2)
    run(['--claude-status'], Buffer.from('{"session_id":"private-marker\xff"}', 'latin1'), 2)
    const reset = Math.floor(Date.now() / 1000) + 3600
    const spend = run(['--claude-status'], JSON.stringify({
        transcript_path: root,
        rate_limits: { spend_limit: {
            used_percentage: 110, resets_at: reset, used_usd: 55, limit_usd: 50,
        } },
    }))
    assert.equal(spend.version, 1)
    assert.equal(spend.status, 'observed')
    assert.deepEqual(spend.windows, [])
    assert.deepEqual(spend.spendLimit, { remaining: 0, reset, overLimit: true })
    const auth = run(['--claude-auth'], '{}')
    assert.equal(auth.provider, 'claude-code')
    assert.equal(auth.status, 'unknown')
    assert.equal(auth.windows, undefined)
    assert.equal(auth.spendLimit, undefined)
    const restarted = run(args, '')
    assert.equal(restarted.status, 'missing')
    assert.equal(restarted.provider, first.provider)
    assert.equal(restarted.spendLimit, undefined)
    assert.deepEqual(restarted.windows, [])
    assert.deepEqual(fs.readdirSync(root), [])
})
