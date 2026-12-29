// Pure window projection. Poll and heartbeat times never replace observedAt.
const lifetime = 240_000
const validTime = (t) => Number.isSafeInteger(t) && t > 0 && t < 253402300800000
function balance(payload) {
    const fields = payload?.rateLimitsByLimitId
    const main = fields && Object.hasOwn(fields, 'codex') ? fields.codex : payload?.rateLimits
    if (
        (main?.limitId && main.limitId !== 'codex') ||
        main?.credits?.hasCredits !== true ||
        main.credits.unlimited === true
    )
        return null
    const digits = main.credits.balance
    if (typeof digits !== 'string' || !/^\d{1,14}(\.\d{1,8})?$/.test(digits)) return null
    return Number(digits)
}
function arrivalOrder(a, b) {
    return (
        a.receivedAt - b.receivedAt ||
        a.observedAt - b.observedAt ||
        (a.intervalMs ?? 180000) - (b.intervalMs ?? 180000)
    )
}
function expiry(reading, reset) {
    return Math.min(
        reading.observedAt + (reading.intervalMs ?? 180000) + 60000,
        reset === null ? Infinity : reset * 1000,
    )
}
function bindUntil(reading) {
    if (!validTime(reading.observedAt) || reading.observedAt > reading.receivedAt) return 0
    // A pool can be confirmed while at least one independent reading is usable.
    if (Number.isFinite(reading.credits) && reading.credits >= 0) return expiry(reading, null)
    return Math.max(0, ...(reading.quota || []).map((q) => expiry(reading, q.reset)))
}
function record(pool, reading, receivedAt) {
    if (!validTime(receivedAt) || !validTime(reading.observedAt)) throw Error('Invalid observation')
    for (const sample of reading.quota || []) {
        if (
            !Number.isSafeInteger(sample.minutes) ||
            sample.minutes <= 0 ||
            !Number.isInteger(sample.remaining) ||
            sample.remaining < 0 ||
            sample.remaining > 100 ||
            !Number.isSafeInteger(sample.reset) ||
            !validTime(sample.reset * 1000)
        )
            throw Error('Invalid window')
    }
    const samples = (reading.quota || []).map(({ minutes, remaining, reset }) => ({
        minutes,
        remaining,
        reset,
    }))
    if (Number.isFinite(reading.credits) && reading.credits >= 0)
        samples.push({ minutes: 0, remaining: reading.credits, reset: null })
    // Keep the first arrival for an identical observation. Conflicts are retained, not averaged.
    const observedAt = reading.observedAt
    for (const sample of samples) {
        const equal = (e) =>
            e.observedAt === observedAt &&
            e.minutes === sample.minutes &&
            e.remaining === sample.remaining &&
            e.reset === sample.reset
        const index = pool.history.findIndex(equal)
        const row = { ...sample, observedAt, receivedAt, intervalMs: reading.intervalMs ?? 180000 }
        if (index === -1) pool.history.push(row)
        else if (arrivalOrder(row, pool.history[index]) < 0) pool.history[index] = row
    }
    if (pool.history.length > 0) {
        pool.history = pool.history
            .filter((s) => s.receivedAt >= receivedAt - 14 * 86400000)
            .sort((a, b) => a.observedAt - b.observedAt || a.receivedAt - b.receivedAt)
            .slice(-16384)
    }
}
function project(history, now) {
    const groups = new Map()
    for (const s of history) {
        const rows = groups.get(s.minutes)
        if (!rows || s.observedAt > rows[0].observedAt) groups.set(s.minutes, [s])
        else if (s.observedAt === rows[0].observedAt) rows.push(s)
    }
    return [...groups]
        .sort(([a], [b]) => a - b)
        .map(([minutes, latest]) => {
            const first = latest.reduce((a, b) => (arrivalOrder(a, b) <= 0 ? a : b))
            const t = first.observedAt
            const freshUntil = expiry(first, first.reset)
            let state = 'current'
            if (latest.some((s) => s.receivedAt < s.observedAt || s.receivedAt > now))
                state = 'future'
            else if (latest.some((s) => s.remaining !== first.remaining || s.reset !== first.reset))
                state = 'conflict'
            else if (first.reset !== null && now >= first.reset * 1000) state = 'reset'
            else if (now >= freshUntil) state = 'stale'
            return {
                minutes,
                unit: minutes === 0 ? 'credits' : 'percent',
                state,
                observedAt: t,
                receivedAt: first.receivedAt,
                reset: first.reset,
                freshUntil,
                remaining: state === 'current' ? first.remaining : null,
            }
        })
}
function legacySummary(row) {
    if (!require('./validation.cjs').validateLegacy(row)) return null
    const observedAt = row.observed_at === null ? null : Date.parse(row.observed_at)
    const remaining = row.state === 'known' && observedAt !== null ? row.remaining_percent : null
    return { remaining, observedAt, unit: 'legacy-percent', state: row.state }
}
module.exports = { project, record, balance, legacySummary, lifetime, bindUntil, arrivalOrder }
