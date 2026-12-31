const { jsonLimit, consume, validate } = require('./hub-stream.cjs')
const { lifetime } = require('./windows.cjs')
const at = (s) =>
    typeof s === 'string' && /(?:Z|[+-]\d\d:\d\d)$/.test(s) && Number.isFinite(Date.parse(s))
        ? Date.parse(s)
        : null
const tokens = (n) => (Number.isSafeInteger(n) && n >= 0 ? n : null)
function endpoint(input) {
    const url = new URL(input)
    if (
        url.username ||
        url.password ||
        url.pathname !== '/' ||
        url.search ||
        url.hash ||
        !(
            url.protocol === 'https:' ||
            (url.protocol === 'http:' && ['127.0.0.1', '[::1]'].includes(url.hostname))
        )
    )
        throw Error('Use the authorized HTTPS origin or local loopback')
    return url.origin
}
const primary = (q) =>
    q != null &&
    q.additional !== true &&
    (!q.limitId || q.limitId === 'codex') &&
    Number.isSafeInteger(q.windowMinutes) &&
    q.windowMinutes > 0
const percent = (n) => Number.isFinite(n) && n >= 0 && n <= 100
const readable = (p) => ['ok', 'rateLimited'].includes(p.status)

// The Hub may pick one winner before sending the aggregate. Device details
// may veto a reading, but never introduce a pool, a window or a newer clock.
function checkDevices(stats, pools, latest) {
    for (const d of stats.devices) {
        const providers = d.limits?.providers
        if (!Array.isArray(providers)) continue
        for (const p of providers) {
            if (p?.provider !== 'codex' || !readable(p) || !Array.isArray(p.windows)) continue
            const pool = pools.get(p.accountKey)
            const observedAt = at(p.updatedAt)
            if (!pool || !observedAt) continue
            for (const q of p.windows) {
                if (!primary(q) || !percent(q.remainingPercent)) continue
                const entry = latest.get(pool + '/' + q.windowMinutes)
                if (!entry || entry.row.observedAt !== observedAt) continue
                const { row, reading } = entry
                const reset = at(q.resetsAt)
                if (!reset || !row.reset || !percent(reading)) continue
                if (reading !== q.remainingPercent || row.reset !== reset) {
                    row.conflict = true
                    row.remaining = null
                }
            }
        }
    }
}
// Aliases live only for this connection. Never send raw provider or device records to IPC.
function projection() {
    const devices = new Map(),
        pools = new Map()
    function alias(map, id) {
        if (!map.has(id)) map.set(id, map.size + 1)
        return map.get(id)
    }
    return (stats, history, now) => {
        validate(stats)
        const present = new Set(stats.devices.map((d) => d.deviceId))
        const rows = stats.devices.map((d) => ({
            id: alias(devices, d.deviceId),
            receivedAt: at(d.receivedAt),
            updatedAt: at(d.updatedAt),
            stale: d.stale === true,
            today: tokens(d.periods?.today?.totalTokens),
        }))
        const latest = new Map()
        const providers = stats.limits?.providers || []
        if (!Array.isArray(providers) || providers.length > 2048)
            throw Error('Unsupported providers')
        for (const [index, p] of providers.entries()) {
            if (p.provider !== 'codex' || !Array.isArray(p.windows)) continue
            const known = typeof p.accountKey === 'string' && !!p.accountKey.trim()
            const pool = known ? alias(pools, p.accountKey) : null
            const observedAt = at(p.updatedAt)
            for (const q of p.windows) {
                if (!primary(q)) continue
                const minutes = q.windowMinutes
                const reset = at(q.resetsAt)
                const remaining = q.remainingPercent
                const freshUntil = Math.min(reset || 0, (observedAt || 0) + lifetime)
                const valid =
                    !!observedAt &&
                    observedAt <= now &&
                    freshUntil > now &&
                    p.stale !== true &&
                    readable(p) &&
                    percent(remaining)
                const key = (pool || 'unknown-' + index) + '/' + minutes
                const row = {
                    pool,
                    minutes,
                    observedAt,
                    reset,
                    freshUntil,
                    remaining: valid ? remaining : null,
                    source: present.has(p.sourceDeviceId) ? devices.get(p.sourceDeviceId) : null,
                    conflict: false,
                }
                const previous = latest.get(key)?.row
                if (!previous || (previous.observedAt || 0) < (observedAt || 0))
                    latest.set(key, { row, reading: remaining })
                else if (
                    previous.observedAt === observedAt &&
                    (previous.remaining !== row.remaining || previous.reset !== reset)
                ) {
                    previous.remaining = null
                    previous.conflict = true
                }
            }
        }
        checkDevices(stats, pools, latest)
        // A partial preview is authoritative too. Never fill its gaps from another request.
        const summary = (Object.hasOwn(stats, 'historyPreview') ? stats.historyPreview : history)
            ?.summary
        return {
            asOf: at(stats.updatedAt),
            receivedAt: now,
            devices: rows,
            windows: Array.from(latest.values(), ({ row }) => row),
            today: tokens(stats.periods?.today?.totalTokens),
            historyDays: summary?.activeDaysComplete === true ? tokens(summary.activeDays) : null,
        }
    }
}
async function readJson(response) {
    let size = 0
    const blocks = []
    for await (const block of response.body) {
        size += block.length
        if (size > jsonLimit) throw Error('Hub data too large')
        blocks.push(block)
    }
    return JSON.parse(Buffer.concat(blocks).toString('utf8'))
}
function createHub({ origin, secret = '', send, request = fetch, now = Date.now, delay = 30000 }) {
    let active,
        timeout,
        retry,
        last,
        enabled = false
    const project = projection()
    function clear() {
        clearTimeout(timeout)
        clearTimeout(retry)
        const old = active
        active = undefined
        old?.abort()
    }
    function stop() {
        enabled = false
        clear()
        send({ status: 'disabled', last })
    }
    async function start() {
        clear()
        const control = new AbortController()
        let terminal = false
        active = control
        enabled = true
        const alive = () => {
            if (control !== active) throw Error('Closed')
            clearTimeout(timeout)
            timeout = setTimeout(() => control.abort(), 75000)
            timeout.unref?.()
        }
        const emit = (next) => {
            if (control === active && !control.signal.aborted) send(next)
        }
        const get = async (path, stream = false) => {
            if (control !== active || control.signal.aborted) throw Error('Closed')
            const headers = { Accept: stream ? 'text/event-stream' : 'application/json' }
            if (stream) headers['x-token-monitor-stream'] = '4'
            if (secret && path !== 'health') headers.Authorization = 'Bearer ' + secret
            const response = await request(endpoint(origin) + '/api/' + path, {
                method: 'GET',
                headers,
                redirect: 'error',
                credentials: 'omit',
                cache: 'no-store',
                signal: control.signal,
            })
            if ([401, 403, 404].includes(response.status)) terminal = true
            if (!response.ok || active !== control) throw Error('Hub unavailable')
            return stream ? response : readJson(response)
        }
        emit({ status: 'connecting', last })
        try {
            alive()
            const health = await get('health')
            if (health?.ok !== true || health.role !== 'hub' || health.version !== 1) {
                terminal = true
                throw Error('Unsupported Hub')
            }
            const [stats, inventory] = await Promise.all([get('stats'), get('devices?sessions=0')])
            if (active !== control) return
            if (!Array.isArray(inventory.devices)) throw Error('Unsupported Hub')
            let legacy = null
            if (!Object.hasOwn(stats, 'historyPreview')) {
                const history = await get('history')
                if (active !== control) return
                if (!history || typeof history !== 'object') throw Error('Unsupported Hub')
                const { activeDays, activeDaysComplete } = history.summary || {}
                legacy = { summary: { activeDays, activeDaysComplete } }
            }
            last = { ...project(stats, legacy, now()), inventory: inventory.devices.length }
            emit({ status: 'ready', last })
            const stream = await get('stats/stream', true)
            await consume(
                stream,
                (snapshot) => {
                    if (control !== active || control.signal.aborted) return
                    if (
                        !stats.historyRevision ||
                        stats.historyRevision !== snapshot.historyRevision ||
                        Object.hasOwn(snapshot, 'historyPreview')
                    )
                        legacy = null
                    last = {
                        ...project(snapshot, legacy, now()),
                        inventory: inventory.devices.length,
                    }
                    emit({ status: 'ready', last })
                },
                alive,
            )
        } catch {
            if (control !== active) return
            clear()
            if (terminal) {
                send({ status: 'rejected', last })
                return
            }
            send({ status: 'offline', last })
            if (enabled) {
                retry = setTimeout(start, delay)
                retry.unref?.()
            }
        }
    }
    return { start, stop }
}
module.exports = { endpoint, projection, createHub }
