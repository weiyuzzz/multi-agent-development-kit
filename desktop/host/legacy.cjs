const { boundaryTime, outOfOrder } = require('./time.cjs')

function legacyView(entry, now = Date.now()) {
    if (!entry || entry.state !== 'known') return entry
    if (now < entry.validFrom) return { ...entry, remaining: null, state: 'conflict' }
    if (now >= entry.expiresAt) return { ...entry, remaining: null, state: 'expired' }
    return entry
}
function parseLegacySummary(text, now) {
    return legacySummary(require('./unique-json.cjs').parseUniqueJson(text), now)
}
function legacySummary(row, now = Date.now()) {
    // Only this original Worker spelling predates the 1.0 confidence enum.
    if (row?.confidence === 'high') row = { ...row, confidence: 'reported' }
    if (!require('./validation.cjs').validateLegacy(row)) return null
    const observedAt = boundaryTime(row.observed_at)
    const validFrom = boundaryTime(row.generated_at)
    const expiresAt = boundaryTime(row.reset_at)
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
module.exports = { parseLegacySummary, legacySummary, legacyView }
