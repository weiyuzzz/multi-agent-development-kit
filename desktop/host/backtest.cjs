// Offline, per-platform backtest over a deliberately selected numeric history.
const fs = require('node:fs')
const { parseUniqueJson } = require('./unique-json.cjs')
const { boundaryTime } = require('./time.cjs')
const { evaluate } = require('./risk.cjs')
try {
    const [path, timestamp] = process.argv.slice(2)
    const cutoff = boundaryTime(timestamp)
    const stat = fs.lstatSync(path)
    if (!stat.isFile() || stat.size > 32 * 1024 * 1024 || !Number.isSafeInteger(cutoff))
        throw Error()
    const text = new TextDecoder('utf-8', { fatal: true }).decode(fs.readFileSync(path))
    const rows = parseUniqueJson(text)
    const fields = new Set([
        'minutes',
        'pool',
        'observedAt',
        'receivedAt',
        'remaining',
        'reset',
        'intervention',
        'intervalMs',
    ])
    if (
        !Array.isArray(rows) ||
        rows.some((row) => Object.keys(row).some((key) => !fields.has(key)))
    )
        throw Error()
    const metrics = evaluate(rows, cutoff)
    console.log(JSON.stringify({ platform: 'codex', cutoff, ...metrics }, null, 2))
} catch {
    console.error('Expected an authorized numeric Codex history and a UTC cutoff')
    process.exitCode = 1
}
