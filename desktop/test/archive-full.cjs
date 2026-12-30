// CI only. Never accept a target directory from the caller.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { join } = require('node:path')
const { spawnSync } = require('node:child_process')
const { archive, empty } = require('../host/book.cjs')
const { recover } = require('../host/recovery.cjs')

const dir = '/trial'
const limit = 1024 * 1024
const file = join(dir, 'observations.v2.bin')
const backup = file + '.previous'
const legacy = join(dir, 'observations.v1.bin')
const filler = join(dir, 'reserved')
const kept = join(dir, 'kept')
// No real observations or OS keys. The recovery and schema code is unmodified.
const storage = {
    isEncryptionAvailable: () => true,
    encryptString: (s) => Buffer.from(s),
    decryptString: (bytes) => bytes.toString(),
}
const bytes = (value) => Buffer.from(JSON.stringify(value))
const read = (name) => fs.readFileSync(name)

function capacity() {
    assert.equal(process.platform, 'linux')
    assert.notEqual(process.getuid(), 0)
    assert.ok(fs.lstatSync(dir).isDirectory())
    assert.notEqual(fs.statSync(dir).dev, fs.statSync('/').dev)
    const { type, blocks, bsize, bavail } = fs.statfsSync(dir)
    assert.equal(type, 0x01021994) // TMPFS_MAGIC
    assert.equal(blocks * bsize, limit)
    assert.equal(bsize, 4096)
    assert.ok(bavail >= 0 && bavail <= blocks)
    return { free: bavail * bsize, bsize }
}

function full(phase, leave, action) {
    const { free, bsize } = capacity()
    const size = free - leave * bsize
    assert.ok(Number.isSafeInteger(size) && size > 0 && size <= limit)
    fs.writeFileSync(filler, Buffer.alloc(size, 1), { flag: 'wx' })
    try {
        assert.equal(capacity().free, leave * bsize)
        assert.throws(action, { code: 'ENOSPC', syscall: 'write' })
        assert.ok(!fs.readdirSync(dir).some((name) => name.endsWith('.tmp')))
        console.log('MADK tmpfs ENOSPC write', phase)
    } finally {
        fs.unlinkSync(filler)
    }
}

function reopen(expected) {
    const result = spawnSync(process.execPath, [__filename, 'read'], { timeout: 10000 })
    assert.equal(result.status, 0, result.stderr?.toString())
    assert.deepEqual(result.stdout, bytes(expected))
    assert.deepEqual(read(file), bytes(expected))
}

function pools(count) {
    return Array.from({ length: count }, (_, i) => ({
        id: i + 1, proof: i.toString(16).padStart(64, '0'), note: '', history: [],
    }))
}

function run() {
    assert.equal(fs.readdirSync(dir).length, 0)
    assert.equal(capacity().free, limit)
    const old = { ...empty(), version: 1, pools: pools(80) }
    const first = { ...old, version: 2 }
    const second = structuredClone(first)
    second.pools[0].note = 'second'
    const next = { ...second, pools: pools(600) }
    fs.writeFileSync(legacy, bytes(old), { flag: 'wx' })
    const migrating = archive(file, storage, legacy)
    full('migration', 1, () => migrating.save(migrating.value))
    assert.deepEqual(fs.readdirSync(dir), ['observations.v1.bin'])
    assert.deepEqual(read(legacy), bytes(old))
    migrating.save(migrating.value)
    reopen(first)

    const writer = archive(file, storage)
    writer.save(second)
    full('backup', 1, () => writer.save(next))
    assert.deepEqual(read(backup), bytes(first))
    reopen(second)

    // Let rotation finish. The larger replacement must exhaust the remaining pages.
    const pages = Math.ceil(read(file).length / capacity().bsize)
    full('current', pages + 1, () => writer.save(next))
    assert.deepEqual(read(backup), bytes(second))
    reopen(second)
    writer.save(next)
    reopen(next)

    fs.renameSync(file, kept)
    full('restore', 1, () => recover(file, storage))
    assert.ok(!fs.existsSync(file))
    assert.deepEqual(read(backup), bytes(second))
    assert.deepEqual(read(kept), bytes(next))
    recover(file, storage)
    reopen(second)
    assert.deepEqual(read(legacy), bytes(old))
    assert.deepEqual(read(kept), bytes(next))
    assert.deepEqual(read(backup), bytes(second))
    console.log('MADK tmpfs verified: 1048576 bytes, 4 failed writes, 5 independent reopens')
}

if (process.platform !== 'linux' || __filename !== '/app/desktop/test/archive-full.cjs')
    throw Error('Requires the isolated Linux archive runner')
capacity()
if (process.argv[2] === 'read') {
    process.stdout.write(bytes(archive(file, storage).value))
} else {
    run()
}
