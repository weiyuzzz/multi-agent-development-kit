// Single input, one redacted result. Never open a session, transcript, or settings file.
const { isAbsolute } = require('node:path')
const { observe } = require('./observer.cjs')

const count = (n) => (Number.isSafeInteger(n) && n >= 0 ? n : null)
const present = (s) => typeof s === 'string' && s.trim().length > 0
function claudeStatus(data, now = Date.now()) {
    const context = data?.context_window
    const windows = []
    for (const [name, minutes] of [['five_hour', 300], ['seven_day', 10080]]) {
        const entry = data?.rate_limits?.[name]
        if (!entry) continue
        const used = entry.used_percentage
        const reset = count(entry.resets_at)
        if (!Number.isFinite(used) || used < 0 || used > 100 || !reset ||
            reset >= 253402300800 || reset * 1000 <= now) continue
        windows.push({ minutes, remaining: Math.floor(100 - used), reset })
    }
    const input = count(context?.total_input_tokens)
    const output = count(context?.total_output_tokens)
    return {
        provider: 'claude-code', source: 'status-line', identity: 'unknown',
        status: windows.length || input !== null || output !== null ? 'observed' : 'unknown',
        sessionPresent: present(data?.session_id), windows,
        contextTokens: { input, output },
    }
}

function claudeAuth(data) {
    return {
        provider: 'claude-code', source: 'auth-status',
        status: data?.loggedIn === true ? 'signed-in' :
            data?.loggedIn === false ? 'signed-out' : 'unknown',
        identity: 'unknown',
    }
}

async function readInput(stream) {
    const chunks = []
    let size = 0
    for await (const bytes of stream) {
        size += bytes.length
        if (size > 262144) throw Error('size')
        chunks.push(bytes)
    }
    return JSON.parse(Buffer.concat(chunks).toString('utf8').replace(/^\uFEFF/, ''))
}

async function collect(args, stream, readCodex = observe) {
    const [mode, home] = args
    let reading
    if (args.length === 1 && mode === '--claude-status') {
        reading = claudeStatus(await readInput(stream))
    } else if (args.length === 1 && mode === '--claude-auth') {
        reading = claudeAuth(await readInput(stream))
    } else if (args.length === 2 && mode === '--codex-home' && isAbsolute(home)) {
        const result = await readCodex(home)
        reading = {
            provider: 'codex', source: 'app-server', status: result.status,
            identity: result.fingerprint && ['ready', 'unknown'].includes(result.status)
                ? 'stable-during-read' : 'unknown',
            windows: result.status === 'ready' ? (result.quota || []) : [],
        }
    } else {
        throw Error('usage')
    }
    return {
        version: 1, platform: process.platform, receivedAt: Date.now(),
        taskBound: false, executionAuthorized: false, ...reading,
    }
}

if (require.main === module) {
    collect(process.argv.slice(2), process.stdin).then(
        (value) => console.log(JSON.stringify(value)),
        () => {
            console.error('Expected --claude-status or --claude-auth with JSON stdin, or --codex-home ABSOLUTE_PATH')
            process.exitCode = 2
        },
    )
}
module.exports = { collect, claudeStatus, claudeAuth }
