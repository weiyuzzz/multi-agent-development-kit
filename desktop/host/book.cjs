// Host-only identity decisions. A candidate match never binds a new instance.
const { randomBytes, createHmac } = require('node:crypto')
const { openArchive } = require('./recovery.cjs')
const { record, project, bindUntil } = require('./windows.cjs')
const { source } = require('./observer.cjs')
const { summarize } = require('./risk.cjs')
const empty = () => ({ version: 2, salt: randomBytes(32).toString('hex'), pools: [], bindings: [] })

function archive(path, storage, previous) {
    return openArchive(path, storage, previous, empty)
}

function createBook(storage, now = Date.now, elapsed = () => performance.now()) {
    let data = storage.value,
        current,
        serial = 0
    const instances = new Map()
    const identities = new Map()
    const key = Buffer.from(data.salt, 'hex')
    const instanceKey = (home) =>
        createHmac('sha256', key)
            .update('home\0' + home)
            .digest('hex')
    function update(change) {
        const copy = structuredClone(data)
        change(copy)
        for (const pool of copy.pools)
            pool.history = pool.history.filter((r) => r.receivedAt >= now() - 14 * 86400000)
        storage.save(copy)
        data = copy
    }
    const lookup = (id, copy = data) => copy.pools.find((p) => p.id === id)
    function closeBinding(slot) {
        const id = slot.pool
        slot.pool = null
        if (id)
            update((copy) => {
                for (const b of copy.bindings) {
                    if (!b.until && b.instance === slot.instance) b.until = now()
                }
            })
    }
    function add(home) {
        const instance = instanceKey(home)
        const known = [...instances.values()].find((row) => row.instance === instance)
        if (known && ['changed', 'login'].includes(known.sample.status)) instances.delete(known.id)
        else if (known) {
            current = known.id
            return { id: current, exists: true }
        }
        current = ++serial
        instances.set(current, { id: current, instance, pool: null, sample: { status: 'loading' } })
        return { id: current, exists: false, retired: known?.id }
    }
    function observe(id, sample) {
        const slot = instances.get(id)
        if (!slot) return
        if (
            sample.status === 'changed' ||
            sample.status === 'login' ||
            (slot.pool &&
                (sample.fingerprint || sample.status === 'ready') &&
                lookup(slot.pool).proof !== sample.fingerprint)
        ) {
            slot.sample = { status: sample.status === 'login' ? 'login' : 'changed' }
            closeBinding(slot)
            return
        }
        if (sample.fingerprint && !identities.has(sample.fingerprint))
            identities.set(sample.fingerprint, identities.size + 1)
        // Monotonic origins differ by process. Anchor the duration once per response.
        slot.sample = {
            ...sample,
            receivedAt: now(),
            refreshAt: elapsed() + (sample.refreshInMs || 0),
        }
        if (slot.pool && sample.status === 'ready')
            update((copy) => record(lookup(slot.pool, copy), sample, slot.sample.receivedAt))
    }
    function candidates(s) {
        if (!s.sample.workspace || !s.sample.fingerprint) return []
        return data.pools.filter((p) => p.proof === s.sample.fingerprint)
    }
    function bind(id, pool, observedAt) {
        const slot = instances.get(id)
        if (
            !slot ||
            id !== current ||
            slot.pool ||
            !slot.sample.fingerprint ||
            slot.sample.status !== 'ready' ||
            slot.sample.observedAt !== observedAt ||
            !Number.isSafeInteger(observedAt) ||
            observedAt > slot.sample.receivedAt ||
            slot.sample.receivedAt > now() ||
            !(now() < bindUntil(slot.sample))
        )
            return false
        const options = candidates(slot)
        if (pool !== 0 && !options.some((p) => p.id === pool)) return false
        const poolId = pool || data.pools.length + 1
        update((copy) => {
            if (!pool)
                copy.pools.push({
                    id: poolId,
                    proof: slot.sample.fingerprint,
                    history: [],
                    note: '',
                })
            for (const b of copy.bindings)
                if (b.instance === slot.instance && !b.until) b.until = now()
            copy.bindings.push({ instance: slot.instance, pool: poolId, from: now(), until: null })
            record(lookup(poolId, copy), slot.sample, slot.sample.receivedAt)
        })
        slot.pool = poolId
        return true
    }
    function note(id, value) {
        const slot = instances.get(id)
        if (
            current !== id ||
            !slot?.pool ||
            typeof value !== 'string' ||
            value.length > 48 ||
            /[\x00-\x1f\u202a-\u202e\u2066-\u2069]/.test(value)
        )
            return false
        update((copy) => {
            lookup(slot.pool, copy).note = value.trim()
        })
        return true
    }
    function focus(id) {
        if (!instances.has(id)) return false
        current = id
        return true
    }
    function remove(id) {
        if (!instances.has(id)) return
        closeBinding(instances.get(id))
        instances.delete(id)
        if (current === id) current = instances.keys().next().value
    }
    function disconnectAll() {
        // One durable revision. Do not close unrelated bindings from a prior session.
        const bound = new Set()
        for (const slot of instances.values())
            if (slot.pool) bound.add(slot.instance)
        if (bound.size) {
            const until = now()
            update((copy) => {
                for (const b of copy.bindings)
                    if (b.until == null && bound.has(b.instance)) b.until = until
            })
        }
        instances.clear()
        identities.clear()
        current = undefined
    }
    function view(id = current) {
        const slot = instances.get(id)
        if (!slot) return { status: 'idle', instances: [] }
        const { status, workspace, plan, observedAt, refreshAt, scheduled } = slot.sample
        const pool = lookup(slot.pool)
        const active = [...instances.values()].map((s) => ({
            id: s.id,
            status: s.sample.status,
            pool: s.pool,
        }))
        const readable = status === 'ready'
        const options =
            !pool && readable ? candidates(slot).map((p) => ({ id: p.id, note: p.note })) : []
        const projected = pool && readable ? project(pool.history, now()) : []
        return {
            status,
            source,
            workspace,
            plan,
            observedAt,
            refreshAt,
            scheduled,
            restricted: slot.sample.restricted === true,
            focus: id,
            identity: identities.get(slot.sample.fingerprint),
            pool: slot.pool,
            note: pool?.note,
            instances: active,
            options,
            bindUntil: !pool && readable ? bindUntil(slot.sample) : undefined,
            quota: projected
                .filter((q) => q.minutes !== 0)
                .map((q) => ({ ...q, coverage: summarize(pool.history, q).observed })),
            balance: projected.find((q) => q.minutes === 0),
            history: pool?.history.slice(-40).reverse() || [],
        }
    }
    function rows() {
        return Array.from(instances.keys(), view)
    }
    return { key, add, focus, observe, bind, note, remove, disconnectAll, view, rows }
}
module.exports = { empty, archive, createBook }
