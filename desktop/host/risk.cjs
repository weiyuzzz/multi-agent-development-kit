// Diagnostic only: no host, dispatch or quota writes. All durations below are milliseconds.
const { arrivalOrder } = require('./windows.cjs')
const minute = 60000
function cadence(reading, adaptive = false) {
    const values = (reading.quota || []).map((w) => w.remaining)
    const low = values.length ? Math.min(...values) : null
    let interval = 3 * minute
    if (adaptive && low !== null)
        interval = low <= 15 ? 2 * minute : low > 50 ? 5 * minute : 3 * minute
    const cooldown =
        Number.isSafeInteger(reading.retryAfterMs) && reading.retryAfterMs > 0
            ? reading.retryAfterMs
            : 0
    return {
        interval,
        validFor: interval + minute,
        wait: Math.max(interval, cooldown),
        manual: Math.max(minute, cooldown),
    }
}
function summarize(history, item) {
    const samples = []
    let reason = null
    let slot
    // The book supplies a single pool. Each period and reset boundary is independent.
    for (const r of history) {
        if (r.minutes !== item.minutes || r.observedAt > item.observedAt) continue
        const prev = samples.at(-1)
        // History is ordered by observation time. Discard the entire conflicting
        // timestamp, even if a third instance arrives with another value.
        if (slot?.observedAt === r.observedAt) {
            if (slot.reset !== r.reset || slot.remaining !== r.remaining) {
                samples.length = 0
                reason = 'conflict'
            } else if (prev && arrivalOrder(r, prev) < 0) {
                samples[samples.length - 1] = r
            }
            continue
        }
        slot = r
        if (
            r.reset !== item.reset ||
            r.receivedAt < r.observedAt ||
            r.observedAt >= r.reset * 1000
        ) {
            samples.length = 0
            reason = 'boundary'
            continue
        }
        if (prev && r.remaining > prev.remaining) {
            samples.length = 0
            reason = 'refill'
        }
        samples.push(r)
    }
    let span = 0,
        gap = 0,
        covered = 0
    const rates = []
    for (let i = 1; i < samples.length; i++) {
        const before = samples[i - 1],
            after = samples[i]
        const elapsed = after.observedAt - before.observedAt
        if (elapsed <= 0) continue
        span += elapsed
        gap = Math.max(gap, elapsed)
        const valid = (before.intervalMs || 180000) + minute
        covered += Math.min(elapsed, valid)
        if (elapsed > valid) {
            reason = 'gap'
            rates.length = 0
            continue
        }
        rates.push(((before.remaining - after.remaining) * minute) / elapsed)
    }
    const count = samples.length
    const enough = rates.length >= 3 && covered === span && span >= 6 * minute
    const net = count ? samples[0].remaining - samples.at(-1).remaining : null
    const observed = { count, span, covered, gap, net, reason }
    if (!enough || item.state !== 'current' || item.remaining == null || !item.minutes || !net)
        return { observed, range: null }
    const mean = (net * minute) / span
    const recent = rates.slice(-3).reduce((a, b) => a + b, 0) / 3
    if (recent <= 0) return { observed, range: null }
    const earliest = item.remaining / Math.max(mean, recent)
    const latest = item.remaining / Math.min(mean, recent)
    if (item.observedAt + latest * minute >= item.reset * 1000) return { observed, range: null }
    return { observed, range: [earliest, latest] }
}

function periods(events) {
    for (const row of events) {
        const { observedAt, receivedAt, reset, remaining, minutes, pool } = row
        if (
            ![observedAt, receivedAt, reset, minutes, pool, remaining].every(
                Number.isSafeInteger,
            ) ||
            receivedAt < observedAt ||
            observedAt <= 0 ||
            reset * 1000 <= observedAt ||
            minutes <= 0 ||
            pool < 1 ||
            remaining < 0 ||
            remaining > 100 ||
            (row.intervention !== undefined && typeof row.intervention !== 'boolean') ||
            (row.intervalMs !== undefined && ![120000, 180000, 300000].includes(row.intervalMs))
        )
            throw Error('Invalid replay event')
    }
    // Establish ground truth in observation order. Neither a late zero nor a
    // different reset between two readings is visible in a per-reset arrival scan.
    const timeline = [...events].sort(
        (a, b) => a.pool - b.pool || a.minutes - b.minutes || a.observedAt - b.observedAt,
    )
    const groups = new Map()
    let previous
    for (const row of timeline) {
        const key = [row.pool, row.minutes, row.reset].join('/')
        let group = groups.get(key)
        if (!group) {
            group = { rows: [], conflict: false, firstZero: Infinity }
            groups.set(key, group)
        } else if (group !== previous) {
            // A -> B -> A cannot be treated as a single continuous A period.
            group.conflict = true
        }
        const last = previous?.rows.at(-1)
        if (
            last &&
            last.pool === row.pool &&
            last.minutes === row.minutes &&
            last.observedAt === row.observedAt &&
            (last.reset !== row.reset || last.remaining !== row.remaining)
        ) {
            previous.conflict = true
            group.conflict = true
        }
        if (row.remaining === 0) group.firstZero = Math.min(group.firstZero, row.observedAt)
        group.rows.push(row)
        previous = group
    }
    return groups.values()
}

function evaluate(events, cutoff) {
    if (!Number.isSafeInteger(cutoff)) throw Error('Evaluation cutoff required')
    const counter = () => ({
        alerts: 0,
        hits: 0,
        falseAlarms: 0,
        early: 0,
        leadMinutes: [],
        censored: 0,
    })
    let eventsSeen = 0,
        interventions = 0,
        controls = 0,
        excluded = 0
    const fixed = counter(),
        adaptive = counter()
    for (const { rows, conflict, firstZero } of periods(events)) {
        // Whole periods only. Never leak a crossing in the training period into evaluation.
        if (rows.some((r) => r.receivedAt < cutoff || r.observedAt < cutoff)) continue
        if (rows.some((r) => r.intervention)) {
            interventions++
            continue
        }
        if (conflict) {
            excluded++
            continue
        }
        // Keep the first arrival, using the shorter validity when arrivals tie.
        rows.sort(arrivalOrder)
        const prefix = []
        let crossing = null,
            rule = null,
            warning = null,
            bad = false
        for (const r of rows) {
            // A post-refill reading can arrive before the zero. It cannot be
            // used to predict that earlier event or turn it into a control.
            if (r.observedAt > firstZero) continue
            const last = prefix.at(-1)
            if (last && last.observedAt >= r.observedAt) continue
            if (
                r.receivedAt >= r.reset * 1000 ||
                r.receivedAt - r.observedAt >= (r.intervalMs || 180000) + minute
            ) {
                bad = true
                break
            }
            if (last && r.observedAt - last.observedAt > (last.intervalMs || 180000) + minute) {
                bad = true
                break
            }
            prefix.push(r)
            if (r.remaining <= 15 && rule == null) rule = r.receivedAt
            if (r.remaining === 0) {
                crossing = r.observedAt
                break
            }
            if (warning == null) {
                const { range } = summarize(prefix.slice(-61), { ...r, state: 'current' })
                if (range && range[1] <= 120) warning = r.receivedAt
            }
        }
        if (bad || !prefix.length) {
            excluded++
            continue
        }
        const end = prefix.at(-1).observedAt
        if (crossing != null) eventsSeen++
        else if (end - prefix[0].observedAt >= 120 * minute) controls++
        else {
            excluded++
            continue
        }
        for (const [metrics, alarm] of [
            [fixed, rule],
            [adaptive, warning],
        ]) {
            if (alarm == null) continue
            const lead = crossing == null ? null : (crossing - alarm) / minute
            if (lead != null && lead >= 0 && lead <= 120) {
                metrics.hits++
                metrics.leadMinutes.push(lead)
                if (lead >= 15) metrics.early++
            } else if (end - alarm >= 120 * minute) metrics.falseAlarms++
            else {
                metrics.censored++
                continue
            }
            metrics.alerts++
        }
    }
    for (const score of [fixed, adaptive]) {
        score.earlyRate = eventsSeen ? score.early / eventsSeen : null
        score.falseRate = score.alerts ? score.falseAlarms / score.alerts : null
    }
    const thresholdMet =
        eventsSeen >= 30 &&
        controls > 0 &&
        adaptive.earlyRate >= 0.8 &&
        adaptive.falseRate !== null &&
        adaptive.falseRate <= 0.2
    // Provenance and promotion require independent review. A fixture can never enable predictions.
    return {
        events: eventsSeen,
        controls,
        interventions,
        excluded,
        fixed,
        adaptive,
        thresholdMet,
        enabled: false,
    }
}
module.exports = { cadence, summarize, evaluate }
