const { test } = require('node:test')
const assert = require('node:assert/strict')
const { mkdtemp, mkdir, readFile, writeFile, readdir } = require('node:fs/promises')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { profileGuard } = require('../host/profile.cjs')
const { archive } = require('../host/book.cjs')

const fresh = () => mkdtemp(join(tmpdir(), 'madk-profile-'))
const active = () => false
const storage = {
    isEncryptionAvailable: () => true,
    encryptString: (s) => Buffer.from(s),
    decryptString: (bytes) => bytes.toString(),
}
const proof = 'profile-check.v2.bin'

test('a fresh profile must be published, then the next launch can verify an empty probe', async () => {
    const dir = await fresh()
    const prepare = profileGuard(dir)
    assert.deepEqual(await readdir(dir), [])
    const file = join(dir, 'Local State')
    await writeFile(file, '')
    const ready = prepare(storage, false, active)
    await writeFile(file, 'opaque')
    assert.equal(await ready, 'ready')
    assert.equal(await prepare(storage, false, active), 'ready')
    const saved = archive(join(dir, proof), storage)
    assert.ok(saved.reopened)
    assert.deepEqual(saved.value.pools, [])
    assert.deepEqual(saved.value.bindings, [])
    assert.equal(await profileGuard(dir)(storage, false, active), 'ready')
})

test('an unchanged placeholder of any size and a same-process retry cannot start collection', async () => {
    for (const input of ['{}', ' '.repeat(4096) + '{}']) {
        const dir = await fresh()
        const file = join(dir, 'Local State')
        await writeFile(file, input)
        const prepare = profileGuard(dir)
        assert.equal(await prepare(storage, false, active, 20), 'restart')
        const prior = await readFile(join(dir, proof))
        assert.equal(await prepare(storage, false, active, 20), 'restart')
        assert.deepEqual(await readFile(join(dir, proof)), prior)
        assert.equal(await readFile(file, 'utf8'), input)
        await writeFile(file, 'updated')
        assert.equal(await prepare(storage, false, active), 'ready')
    }
})

test('a reopened archive needs no probe but never bypasses an absent profile', async () => {
    const dir = await fresh()
    await writeFile(join(dir, 'Local State'), 'opaque')
    const prepare = profileGuard(dir)
    assert.equal(await prepare(storage, true, active), 'ready')
    assert.deepEqual(await readdir(dir), ['Local State'])
    await writeFile(join(dir, 'Local State'), '')
    await assert.rejects(prepare(storage, true, active, 10), /unavailable/)
})

test('missing, empty and non-file profiles cannot authorize observation', async () => {
    const dir = await fresh()
    const prepare = profileGuard(dir)
    await assert.rejects(prepare(storage, false, active, 10), /unavailable/)
    await writeFile(join(dir, 'Local State'), '')
    await assert.rejects(prepare(storage, false, active, 10), /unavailable/)
    assert.deepEqual(await readdir(dir), ['Local State'])
    const other = await fresh()
    await mkdir(join(other, 'Local State'))
    await assert.rejects(profileGuard(other)(storage, false, active), /initial profile/)
})

test('reject invalid probes before native decode, do not overwrite or use plaintext storage', async () => {
    const dir = await fresh()
    const prepare = profileGuard(dir)
    await writeFile(join(dir, 'Local State'), 'opaque')
    await assert.rejects(prepare({ ...storage, isEncryptionAvailable: () => false }, false, active))
    const path = join(dir, proof)
    await writeFile(path, 'truncated', { flag: 'wx' })
    await assert.rejects(prepare(storage, false, active), /Invalid profile check/)
    assert.equal(await readFile(path, 'utf8'), 'truncated')
})

test('disconnect before or during preparation cancels without leaving a probe', async () => {
    const dir = await fresh()
    const prepare = profileGuard(dir)
    assert.equal(await prepare(storage, false, () => true), 'cancel')
    let canceled = false
    const pending = prepare(storage, false, () => canceled)
    canceled = true
    await writeFile(join(dir, 'Local State'), 'opaque')
    assert.equal(await pending, 'cancel')
    assert.deepEqual(await readdir(dir), ['Local State'])
})
