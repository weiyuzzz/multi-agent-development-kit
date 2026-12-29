// One stream, one immutable revision baseline. Never derive a patch base from REST.
function requireState(value) {
    if (!value) throw Error('Hub snapshot required')
}
const object = (value) => value !== null && typeof value === 'object' && !Array.isArray(value)
const rev = (n) => Number.isSafeInteger(n) && n >= 0
const jsonLimit = 8 * 1024 * 1024
function validate(stats) {
    requireState(
        object(stats) &&
            Array.isArray(stats.devices) &&
            stats.devices.length <= 4096 &&
            stats.devices.every(
                (d) => object(d) && typeof d.deviceId === 'string' && d.deviceId.length > 0,
            ) &&
            new Set(stats.devices.map((d) => d.deviceId)).size === stats.devices.length,
    )
    requireState(Buffer.byteLength(JSON.stringify(stats)) <= jsonLimit)
    return stats
}
function patch(base, changes) {
    requireState(Array.isArray(changes) && changes.length <= 4096)
    const next = structuredClone(base)
    for (const change of changes) {
        const { path, op, value } = change
        requireState(
            ['add', 'remove', 'replace'].includes(op) &&
                typeof path === 'string' &&
                path.startsWith('/') &&
                path.length < 4096 &&
                !/~(?![01])/.test(path) &&
                (op === 'remove' || Object.hasOwn(change, 'value')),
        )
        const parts = path
            .slice(1)
            .split('/')
            .map((p) => p.replaceAll('~1', '/').replaceAll('~0', '~'))
        requireState(parts.length < 64)
        let target = next
        for (const [index, name] of parts.entries()) {
            const end = index === parts.length - 1
            requireState(
                (object(target) || Array.isArray(target)) &&
                    !['__proto__', 'prototype', 'constructor'].includes(name),
            )
            if (Array.isArray(target))
                requireState(/^(0|[1-9]\d*)$/.test(name) || (end && op === 'add' && name === '-'))
            if (!end || op !== 'add') requireState(Object.hasOwn(target, name))
            if (!end) {
                target = target[name]
                continue
            }
            if (Array.isArray(target) && op !== 'replace') {
                const pos = name === '-' ? target.length : Number(name)
                requireState(pos <= target.length)
                if (op === 'add') target.splice(pos, 0, value)
                else target.splice(pos, 1)
            } else if (op === 'remove') delete target[name]
            else target[name] = value
        }
    }
    return next
}
function refresh(base, clocks) {
    requireState(
        object(clocks) &&
            Array.isArray(clocks.devices) &&
            clocks.devices.length === base.devices.length,
    )
    const next = structuredClone(base)
    const byId = new Map(clocks.devices.map((d) => [d.deviceId, d]))
    function copy(to, from, keys) {
        for (const key of keys) if (Object.hasOwn(from, key)) to[key] = from[key]
    }
    copy(next, clocks, ['updatedAt', 'staleAfterMs'])
    if (next.limits && clocks.limits) copy(next.limits, clocks.limits, ['updatedAt'])
    for (const d of next.devices) {
        const clock = byId.get(d.deviceId)
        requireState(clock)
        copy(d, clock, ['updatedAt', 'receivedAt', 'ageMs', 'stale'])
    }
    // Provider windows are never renewed by device or aggregate heartbeats.
    return next
}
function createStream() {
    let revision, base
    return (event) => {
        try {
            const n = event.revision
            let next
            if (event.type === 'stats' || event.type === 'snapshot') {
                requireState(n == null || rev(n))
                requireState(revision == null || (rev(n) && n >= revision))
                next = event.stats
            } else {
                requireState(
                    base &&
                        rev(revision) &&
                        event.baseRevision === revision &&
                        rev(n) &&
                        n === revision + 1,
                )
                if (event.type === 'delta') next = patch(base, event.patch)
                else if (event.type === 'freshness') next = refresh(base, event.stats)
                else throw Error('Unknown stream event')
            }
            base = validate(next)
            revision = n
            return base
        } catch {
            base = revision = undefined
            throw Error('Hub snapshot required')
        }
    }
}
async function consume(response, onSnapshot, alive) {
    const decoder = new TextDecoder('utf-8', { fatal: true })
    const advance = createStream()
    let pending = ''
    for await (const chunk of response.body) {
        alive()
        pending += decoder.decode(chunk, { stream: true })
        requireState(pending.length <= jsonLimit + 65536)
        const frames = pending.split(/\r?\n\r?\n/)
        pending = frames.pop()
        for (const frame of frames) {
            const text = frame
                .split(/\r?\n/)
                .filter((s) => s.startsWith('data:'))
                .map((s) => s.slice(5).trimStart())
                .join('\n')
            if (text) onSnapshot(advance(JSON.parse(text)))
        }
    }
    throw Error('Hub stream closed')
}
module.exports = { jsonLimit, consume, createStream, validate }
