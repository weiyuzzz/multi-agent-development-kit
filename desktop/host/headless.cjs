// Single input, one redacted result. Never open a session, transcript, or settings file.
const { isAbsolute } = require('node:path')
const { parseUniqueJson } = require('./unique-json.cjs')
const { observe } = require('./observer.cjs')
const { project, record } = require('./windows.cjs')

const count = (n) => (Number.isSafeInteger(n) && n >= 0 ? n : null)
const present = (s) => typeof s === 'string' && s.trim().length > 0
function limit(entry, now, spending = false) {
    const used = entry?.used_percentage
    const reset = count(entry?.resets_at)
    if (!Number.isFinite(used) || used < 0 || (!spending && used > 100) ||
        !reset || reset >= 253402300800 || reset * 1000 <= now) return null
    const remaining = Math.max(0, Math.floor(100 - used))
    return spending ? { remaining, reset, overLimit: used > 100 } : { remaining, reset }
}

function claudeStatus(data, now = Date.now()) {
    const context = data?.context_window
    const windows = []
    for (const [name, minutes] of [['five_hour', 300], ['seven_day', 10080]]) {
        const value = limit(data?.rate_limits?.[name], now)
        if (value) windows.push({ minutes, ...value })
    }
    const spendLimit = limit(data?.rate_limits?.spend_limit, now, true)
    const input = count(context?.total_input_tokens)
    const output = count(context?.total_output_tokens)
    return {
        provider: 'claude-code', source: 'status-line', identity: 'unknown',
        status: windows.length || spendLimit || input !== null || output !== null
            ? 'observed' : 'unknown',
        sessionPresent: present(data?.session_id), windows, spendLimit,
        contextTokens: { input, output },
    }
}

function codexStatus(result, receivedAt) {
    const stable = present(result.fingerprint) && ['ready', 'unknown'].includes(result.status)
    const time = result.observedAt
    const observedAt = stable && Number.isSafeInteger(time) && time > 0 && time <= receivedAt
        ? time : null
    const windows = []
    let credits = null
    if (observedAt !== null && result.status === 'ready') {
        // Use the same per-window clock as the desktop, without opening its local archive.
        const pool = { history: [] }
        record(pool, { observedAt, quota: result.quota, credits: result.credits }, receivedAt)
        for (const row of project(pool.history, receivedAt)) {
            if (row.state !== 'current') continue
            const { minutes, remaining, reset } = row
            if (row.unit === 'credits') credits = remaining
            else windows.push({ minutes, remaining, reset })
        }
    }
    return {
        provider: 'codex', source: 'app-server',
        status: result.status === 'ready' && !windows.length && credits === null
            ? 'unknown' : result.status,
        identity: stable ? 'stable-during-read' : 'unknown',
        observedAt, windows, credits,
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
    // Decode once so a split multibyte character or leading BOM is handled as one unit.
    const text = new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks))
    return parseUniqueJson(text)
}

async function collect(args, stream, readCodex = observe, now = Date.now) {
    const [mode, home] = args
    let reading, receivedAt
    if (args.length === 1 && (mode === '--claude-status' || mode === '--claude-auth')) {
        const data = await readInput(stream)
        receivedAt = now()
        reading = mode === '--claude-status' ? claudeStatus(data, receivedAt) : claudeAuth(data)
    } else if (args.length === 2 && mode === '--codex-home' && isAbsolute(home)) {
        const result = await readCodex(home)
        receivedAt = now()
        reading = codexStatus(result, receivedAt)
    } else {
        throw Error('usage')
    }
    return {
        version: 1, platform: process.platform, receivedAt,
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
