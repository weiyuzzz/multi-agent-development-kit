const { test } = require('node:test')
const assert = require('node:assert/strict')
const { mkdtemp, mkdir, writeFile } = require('node:fs/promises')
const { tmpdir } = require('node:os')
const { join } = require('node:path')
const { waitForProfile } = require('../host/profile.cjs')

const fresh = () => mkdtemp(join(tmpdir(), 'madk-profile-'))
const active = () => false

test('new Windows profile waits for the first nonempty file, without parsing it', async () => {
    const dir = await fresh()
    const file = join(dir, 'Local State')
    await writeFile(file, '')
    const ready = waitForProfile(dir, active)
    await writeFile(file, 'opaque')
    assert.equal(await ready, true)
    assert.equal(await waitForProfile(dir, active), true)
})

test('missing, empty or non-file profile cannot silently enable observation', async () => {
    const dir = await fresh()
    await assert.rejects(waitForProfile(dir, active, 5), /unavailable/)
    await writeFile(join(dir, 'Local State'), '')
    await assert.rejects(waitForProfile(dir, active, 5), /unavailable/)
    const other = await fresh()
    await mkdir(join(other, 'Local State'))
    await assert.rejects(waitForProfile(other, active), /Invalid local profile/)
})

test('disconnect before or during the file check cancels even a ready profile', async () => {
    const dir = await fresh()
    await writeFile(join(dir, 'Local State'), 'opaque')
    assert.equal(await waitForProfile(dir, () => true), false)
    let canceled = false
    const pending = waitForProfile(dir, () => canceled)
    canceled = true
    assert.equal(await pending, false)
})
