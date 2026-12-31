const { randomBytes } = require('node:crypto')
const fs = require('node:fs/promises')
const { dirname, join } = require('node:path')

async function saveDiagnostics(path, data) {
    const bytes = Buffer.from(JSON.stringify(data, null, 2) + '\n')
    const temp = join(dirname(path), '.madk-diagnostic-' + randomBytes(16).toString('hex') + '.tmp')
    const handle = await fs.open(temp, 'wx', 0o600)
    try {
        try {
            await handle.writeFile(bytes)
            await handle.sync()
        } finally {
            await handle.close()
        }
        if (!(await fs.readFile(temp)).equals(bytes)) throw Error('Diagnostic verification failed')
        // Unlike rename, link cannot replace a file created while we were writing.
        await fs.link(temp, path)
    } finally {
        // A cleanup failure must not turn an already published report into a failed save.
        await fs.unlink(temp).catch(() => {})
    }
}

module.exports = { saveDiagnostics }
