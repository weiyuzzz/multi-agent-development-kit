const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const test = require('node:test')
const { saveDiagnostics } = require('../host/diagnostics.cjs')
const { diagnostics } = require('../host/monitor.cjs')

const report = diagnostics({ status: 'idle' }, '0.1.0', 'win32', [{ scaleFactor: 1.25 }])
const expected = JSON.stringify(report, null, 2) + '\n'

async function destination(t) {
    const dir = await fs.mkdtemp(join(tmpdir(), 'madk-diag-'))
    t.after(() => fs.rm(dir, { recursive: true }))
    return { dir, file: join(dir, '诊断 1.json') }
}

test('diagnostic is complete before its name appears and never replaces an existing file', async (t) => {
    const { dir, file } = await destination(t)
    const link = fs.link
    let checked = false
    t.mock.method(fs, 'link', async (temp, target) => {
        assert.equal(target, file)
        assert.equal(await fs.readFile(temp, 'utf8'), expected)
        await assert.rejects(fs.stat(file), { code: 'ENOENT' })
        checked = true
        await link(temp, target)
    })
    await saveDiagnostics(file, report)
    assert.ok(checked)
    t.mock.restoreAll()
    await assert.rejects(saveDiagnostics(file, { ...report, status: 'missing' }), { code: 'EEXIST' })
    assert.equal(await fs.readFile(file, 'utf8'), expected)
    assert.deepEqual(await fs.readdir(dir), ['诊断 1.json'])
})

for (const phase of ['partial', 'sync', 'readback', 'link']) {
    test('diagnostic failure before publication allows same-name retry: ' + phase, async (t) => {
        const { dir, file } = await destination(t)
        const full = () => { throw Object.assign(Error('full'), { code: 'ENOSPC' }) }
        if (phase === 'link') t.mock.method(fs, 'link', full)
        else if (phase === 'readback') t.mock.method(fs, 'readFile', async () => Buffer.from('{'))
        else {
            const open = fs.open
            t.mock.method(fs, 'open', async (...args) => {
                const handle = await open(...args)
                if (phase === 'sync') t.mock.method(handle, 'sync', full)
                else t.mock.method(handle, 'writeFile', async () => {
                    await handle.write('{')
                    full()
                })
                return handle
            })
        }
        await assert.rejects(saveDiagnostics(file, report),
            phase === 'readback' ? /verification/ : { code: 'ENOSPC' })
        t.mock.restoreAll()
        assert.deepEqual(await fs.readdir(dir), [])
        await saveDiagnostics(file, report)
        assert.equal(await fs.readFile(file, 'utf8'), expected)
    })
}

test('only one simultaneous diagnostic save wins', async (t) => {
    const { dir, file } = await destination(t)
    const reports = [report, { ...report, status: 'missing' }]
    const results = await Promise.allSettled(reports.map(data => saveDiagnostics(file, data)))
    const winner = results.findIndex(r => r.status === 'fulfilled')
    assert.notEqual(winner, -1)
    assert.equal(results[1 - winner].reason.code, 'EEXIST')
    assert.deepEqual(JSON.parse(await fs.readFile(file, 'utf8')), reports[winner])
    assert.deepEqual(await fs.readdir(dir), ['诊断 1.json'])
})

test('failed staging cleanup does not invalidate a published diagnostic', async (t) => {
    const { dir, file } = await destination(t)
    t.mock.method(fs, 'unlink', async () => { throw Error('busy') })
    await saveDiagnostics(file, report)
    t.mock.restoreAll()
    assert.equal(await fs.readFile(file, 'utf8'), expected)
    const leftovers = (await fs.readdir(dir)).filter(name => name.endsWith('.tmp'))
    assert.equal(leftovers.length, 1)
    await fs.unlink(join(dir, leftovers[0]))
    assert.equal(await fs.readFile(file, 'utf8'), expected)
})
