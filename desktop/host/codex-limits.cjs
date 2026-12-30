// The legacy view may still carry a denial omitted by the multi-bucket view.
const codex = (group) => group && (group.limitId == null || group.limitId === 'codex')
const capped = (group) =>
    group?.spendControlReached === true || group?.rateLimitReachedType != null

function mainUsage(reply) {
    const map = reply?.rateLimitsByLimitId
    const legacy = reply?.rateLimits
    const group = map != null && Object.keys(map).length ? map.codex : legacy
    const main = codex(group) ? group : null
    const restricted = reply?.ordinaryUsageAllowed === false ||
        capped(main) || (codex(legacy) && capped(legacy))
    return {
        bucket: restricted ? null : main,
        restricted: Boolean(restricted),
        plan: main?.planType,
    }
}
module.exports = { mainUsage }
