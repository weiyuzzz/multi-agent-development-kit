// Offline, per-platform backtest over a deliberately selected numeric history.
const fs = require('node:fs')
const { evaluate } = require('./risk.cjs')
try {
    const [path, cutoff] = process.argv.slice(2)
    const stat = fs.lstatSync(path)
    if (
        !stat.isFile() ||
        stat.size > 32 * 1024 * 1024 ||
        !Number.isSafeInteger(Date.parse(cutoff)) ||
        !/(Z|[+-]\d\d:\d\d)$/.test(cutoff)
    )
        throw Error()
    const rows = JSON.parse(fs.readFileSync(path, 'utf8'))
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
    const metrics = evaluate(rows, Date.parse(cutoff))
    console.log(
        JSON.stringify({ platform: 'codex', cutoff: Date.parse(cutoff), ...metrics }, null, 2),
    )
} catch {
    console.error('Expected an authorized numeric Codex history and a UTC cutoff')
    process.exitCode = 1
}
