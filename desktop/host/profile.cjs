const { lstatSync } = require('node:fs')
const { lstat } = require('node:fs/promises')
const { join } = require('node:path')
const { setTimeout: sleep } = require('node:timers/promises')

// Never inspect Local State contents. Even a large file can be an uninitialized
// profile. A round trip using only this process's safeStorage proves nothing.
function revision(info) {
    if (!info) return null
    if (!info.isFile()) throw Error('Invalid local profile')
    return info.size ? [info.dev, info.ino, info.size, info.mtimeNs].join('/') : null
}

// Snapshot before app.ready, even when the first selection comes much later.
// Do not load the archive validators, create files or start a collector here.
function profileGuard(directory) {
    const file = join(directory, 'Local State')
    const probe = join(directory, 'profile-check.v2.bin')
    let initial
    try {
        initial = revision(lstatSync(file, { throwIfNoEntry: false, bigint: true }))
    } catch {
        return async () => { throw Error('Cannot establish initial profile state') }
    }
    let createdHere = false
    return async function prepare(storage, reopened, canceled, timeoutMs = 15000) {
        if (canceled()) return 'cancel'
        const deadline = performance.now() + timeoutMs
        let prior = reopened
        let check
        if (!prior && !createdHere) {
            const stat = lstatSync(probe, { throwIfNoEntry: false })
            if (stat && (!stat.isFile() || stat.size < 64 || stat.size > 4096))
                throw Error('Invalid profile check')
            check = require('./book.cjs').archive(probe, storage)
            prior = check.reopened
        }
        while (!canceled()) {
            const info = await lstat(file, { bigint: true }).catch((error) => {
                if (error.code !== 'ENOENT') throw error
            })
            if (canceled()) return 'cancel'
            const current = revision(info)
            const remaining = deadline - performance.now()
            const ready = current && (prior || current !== initial)
            if (remaining <= 0 && (!current || ready)) throw Error('Local profile unavailable')
            if (ready || remaining <= 0) {
                if (check && !prior) {
                    // This empty v2 book holds no account data. Only another
                    // process may use it as evidence, never a same-process retry.
                    check.save(check.value)
                    createdHere = true
                }
                return ready ? 'ready' : 'restart'
            }
            await sleep(Math.min(100, remaining))
        }
        return 'cancel'
    }
}

module.exports = { profileGuard }
