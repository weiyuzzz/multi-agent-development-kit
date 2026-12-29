const { lstat } = require('node:fs/promises')
const { join } = require('node:path')
const { setTimeout: sleep } = require('node:timers/promises')

// On a fresh Windows profile, safeStorage can round-trip in memory before
// Electron first publishes Local State. Observe file metadata only.
async function waitForProfile(directory, canceled, timeoutMs = 15000) {
    const file = join(directory, 'Local State')
    const deadline = performance.now() + timeoutMs
    while (!canceled()) {
        let info
        try {
            info = await lstat(file)
        } catch (error) {
            if (error.code !== 'ENOENT') throw error
        }
        if (canceled()) return false
        if (info && !info.isFile()) throw Error('Invalid local profile')
        const remaining = deadline - performance.now()
        if (remaining <= 0) throw Error('Local profile unavailable')
        if (info?.size > 0) return true
        await sleep(Math.min(100, remaining))
    }
    return false
}

module.exports = { waitForProfile }
