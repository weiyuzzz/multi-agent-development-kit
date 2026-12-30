// The Worker writes UTC timestamps with microseconds. Date.parse truncates them.
// Use the first whole millisecond at or after the boundary for the desktop clock.
function fraction(text) {
    return text.split('.')[1]?.split(/[Z+-]/)[0] ?? ''
}
// Compare before rounding so a generation timestamp just before the
// observation cannot make the file valid, even within one millisecond.
function outOfOrder(observed, generated) {
    const difference = Date.parse(observed) - Date.parse(generated)
    if (difference !== 0) return difference > 0
    const a = fraction(observed)
    const b = fraction(generated)
    return a.padEnd(b.length, '0') > b.padEnd(a.length, '0')
}
function legacyTime(text) {
    if (text === null) return null
    const [year, month, day] = text.slice(0, 10).split('-').map(Number)
    const date = new Date(0)
    date.setUTCFullYear(year, month - 1, day)
    if (date.getUTCDate() !== day || Number(text.slice(11, 13)) >= 24) return NaN
    return Date.parse(text) + (/[1-9]/.test(fraction(text).slice(3)) ? 1 : 0)
}
function legacyView(entry, now = Date.now()) {
    if (!entry || entry.state !== 'known') return entry
    if (now < entry.validFrom) return { ...entry, remaining: null, state: 'conflict' }
    if (now >= entry.expiresAt) return { ...entry, remaining: null, state: 'expired' }
    return entry
}
function legacySummary(row, now = Date.now()) {
    // Only this original Worker spelling predates the 1.0 confidence enum.
    if (row?.confidence === 'high') row = { ...row, confidence: 'reported' }
    if (!require('./validation.cjs').validateLegacy(row)) return null
    const observedAt = legacyTime(row.observed_at)
    const validFrom = legacyTime(row.generated_at)
    const expiresAt = legacyTime(row.reset_at)
    if ([observedAt, validFrom, expiresAt].some(Number.isNaN)) return null
    let state = row.state
    if (state === 'known') {
        if (observedAt === null || expiresAt === null || row.remaining_percent === null ||
            !row.observation_count || !row.confidence || row.confidence === 'unknown')
            state = 'unverified'
        else if (outOfOrder(row.observed_at, row.generated_at)) state = 'conflict'
    }
    return legacyView({
        remaining: state === 'known' ? row.remaining_percent : null,
        observedAt, validFrom, expiresAt, unit: 'legacy-percent', state,
    }, now)
}
module.exports = { legacySummary, legacyView }
