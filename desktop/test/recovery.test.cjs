const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { archive, empty } = require('../host/book.cjs')
const { recover } = require('../host/recovery.cjs')

// Stub the OS key store only. Each test uses a separate real filesystem directory.
const storage = {
    isEncryptionAvailable: () => true,
    encryptString: (s) => Buffer.from(s, 'utf8'),
    decryptString: (bytes) => bytes.toString('utf8'),
}
const file = () => join(fs.mkdtempSync(join(tmpdir(), 'madk-recovery-')), 'local.bin')

test('the full-volume drill refuses an ordinary checkout before staging any files', () => {
    const { spawnSync } = require('node:child_process')
    const dir = fs.mkdtempSync(join(tmpdir(), 'madk-reject-'))
    try {
        const result = spawnSync(process.execPath, [join(__dirname, 'archive-full.cjs')], {
            cwd: dir, encoding: 'utf8', timeout: 10000,
        })
        assert.equal(result.status, 1)
        assert.match(result.stderr, /Requires the isolated Linux archive runner/)
        assert.deepEqual(fs.readdirSync(dir), [])
    } finally {
        fs.rmdirSync(dir)
    }
})

test('Previous version survives a corrupt projection and cannot replace a newer file', () => {
    const path = file()
    const store = archive(path, storage)
    store.save(store.value)
    const next = empty()
    store.save(next)
    assert.throws(() => recover(path, storage))
    assert.deepEqual(archive(path, storage).value, next)
    fs.writeFileSync(path, 'damaged')
    assert.throws(() => archive(path, storage))
    assert.throws(() => recover(path, storage))
    fs.renameSync(path, path + '.damaged')
    assert.throws(() => archive(path, storage))
    recover(path, storage)
    assert.deepEqual(archive(path, storage).value, store.value)
    assert.equal(fs.readFileSync(path + '.damaged', 'utf8'), 'damaged')
})

test('Stale writer and plaintext fallback are rejected', () => {
    const path = file()
    const initial = archive(path, storage)
    initial.save(initial.value)
    const stale = archive(path, storage)
    const next = empty()
    initial.save(next)
    assert.throws(() => stale.save(empty()))
    assert.throws(() => archive(path, { ...storage, getSelectedStorageBackend: () => 'basic_text' }))
    assert.deepEqual(archive(path, storage).value, next)
})

test('Interrupted migration and disk full preserve the last complete archive', (t) => {
    const path = file()
    const prior = path + '.v1'
    const raw = JSON.stringify({ ...empty(), version: 1 })
    fs.writeFileSync(prior, raw)
    const migrating = archive(path, storage, prior)
    const fail = () => { throw Object.assign(Error('disk full'), { code: 'ENOSPC' }) }
    const sync = t.mock.method(fs, 'fsyncSync', fail)
    assert.throws(() => migrating.save(migrating.value), { code: 'ENOSPC' })
    assert.equal(fs.existsSync(path), false)
    assert.equal(fs.readFileSync(prior, 'utf8'), raw)
    sync.mock.restore()
    migrating.save(migrating.value)
    t.mock.method(fs, 'renameSync', fail)
    assert.throws(() => migrating.save(empty()), { code: 'ENOSPC' })
    assert.deepEqual(archive(path, storage).value, migrating.value)
    assert.equal(fs.readFileSync(prior, 'utf8'), raw)
})

test('short current, legacy and backup files never reach native decryption', () => {
    const path = file()
    const prior = path + '.v1'
    const backup = path + '.previous'
    let reads = 0
    const monitored = {
        ...storage,
        decryptString(bytes) {
            reads++
            return storage.decryptString(bytes)
        },
    }
    for (const size of [0, 9, 63]) {
        const short = Buffer.alloc(size)
        fs.writeFileSync(prior, short)
        assert.throws(() => archive(path, monitored, prior), /Truncated/)
        assert.deepEqual(fs.readFileSync(prior), short)
        fs.writeFileSync(backup, short)
        assert.throws(() => recover(path, monitored), /Truncated/)
        assert.deepEqual(fs.readFileSync(backup), short)
        assert.equal(fs.existsSync(path), false)
        fs.writeFileSync(path, short)
        assert.throws(() => archive(path, monitored, prior), /Truncated/)
        assert.throws(() => recover(path, monitored))
        assert.deepEqual(fs.readFileSync(path), short)
        fs.unlinkSync(path)
        fs.unlinkSync(backup)
    }
    assert.equal(reads, 0)
})

test('Damaged backup cannot create a current projection', () => {
    const path = file()
    fs.writeFileSync(path + '.previous', 'invalid')
    assert.throws(() => recover(path, storage))
    assert.equal(fs.existsSync(path), false)
})
