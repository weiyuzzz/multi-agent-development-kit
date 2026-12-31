// No filesystem, IPC or provider access. All displays consume the same observation.
function issue(url) {
    if (typeof url !== 'string' || url.length > 240) return null
    const result =
        /^https:\/\/github\.com\/([a-zA-Z0-9-]{1,39})\/([a-zA-Z0-9_.-]{1,100})\/issues\/([1-9][0-9]{0,14})$/.exec(
            url,
        )
    if (!result || ['.', '..'].includes(result[2])) return null
    return { url, project: result[1] + '/' + result[2], number: result[3] }
}
function panels(rows, links) {
    const ready = new Map()
    for (const row of rows) {
        if (!row.pool) continue
        const existing = ready.get(row.pool)
        if (
            existing?.status === 'ready' &&
            (links.has(existing.focus) || !links.has(row.focus) || row.status !== 'ready')
        )
            continue
        ready.set(row.pool, row)
    }
    return Array.from(ready.values(), (r) => ({
        id: r.focus,
        pool: r.pool,
        status: r.status,
        windows: r.status === 'ready' ? [...r.quota, ...(r.balance ? [r.balance] : [])] : [],
        history: r.history.slice(0, 6),
        linked: !!links.get(r.focus),
    }))
}
function current(r, now) {
    return r.state === 'current' && r.remaining != null && r.receivedAt <= now && now < r.freshUntil
}
function severity(q, now) {
    if (!q.minutes || !current(q, now)) return 0
    return q.remaining === 0 ? 3 : q.remaining <= 5 ? 2 : q.remaining <= 15 ? 1 : 0
}
function alertQueue() {
    const seen = new Map()
    return (cards, now, muted) => {
        const raised = []
        for (const [key, record] of seen) if (record.reset * 1000 <= now) seen.delete(key)
        for (const c of cards)
            for (const q of c.windows) {
                const level = severity(q, now)
                if (!level) continue
                const key = c.pool + '/' + q.minutes + '/' + q.reset
                if (level <= (seen.get(key)?.level || 0)) continue
                seen.set(key, { reset: q.reset, level })
                if (!muted) raised.push({ pool: c.pool, minutes: q.minutes, level })
            }
        return raised
    }
}
function clamp(rect, area) {
    const width = Math.min(rect.width, area.width),
        height = Math.min(rect.height, area.height)
    return {
        width,
        height,
        x: Math.min(Math.max(rect.x, area.x), area.x + area.width - width),
        y: Math.min(Math.max(rect.y, area.y), area.y + area.height - height),
    }
}
function layout(area, mode, expanded, count, previous) {
    const edge = mode !== 'mini'
    const width = edge && !expanded ? 62 : 380
    const height =
        edge && !expanded
            ? 82 + Math.min(4, Math.max(1, count)) * 76
            : count === 0
              ? 156
              : Math.min(640, 300 + Math.min(4, count) * 128)
    const x = edge
        ? mode === 'left'
            ? area.x
            : area.x + area.width - width
        : (previous?.x ?? area.x + area.width - width - 16)
    const y = edge ? area.y + Math.round((area.height - height) / 2) : (previous?.y ?? area.y + 32)
    return clamp({ x, y, width, height }, area)
}
const tipLimit = 124
function tipReading(r, now) {
    const label =
        r.minutes === 10080 ? '周' : r.minutes === 300 ? '5h' : r.minutes ? r.minutes + 'm' : '点'
    if (!current(r, now)) return { text: label + ' —', level: -2 }
    return {
        text: label + ' ' + r.remaining + (r.minutes ? '%' : ''),
        level: r.minutes ? severity(r, now) : -1,
    }
}
function tooltip(cards, now, privateMode) {
    if (privateMode || !cards.length) return 'MADK · 本机工作台'
    const lines = ['MADK']
    const items = []
    for (const { pool, windows } of cards) {
        const prefix = '池 ' + pool + ' · '
        if (!windows.length) {
            lines.push(prefix + '待核对')
            items.push({ text: prefix + '待核对', level: -2 })
            continue
        }
        const groups = new Map()
        for (const r of windows) {
            if (!groups.has(r.observedAt)) groups.set(r.observedAt, [])
            groups.get(r.observedAt).push(tipReading(r, now))
        }
        for (const [time, readings] of groups) {
            const stamp = ' @' + new Date(time).toTimeString().slice(0, 8)
            const values = readings.map((r) => r.text).join(' / ')
            lines.push(prefix + values + stamp)
            for (const { text, level } of readings)
                items.push({ text: prefix + text + stamp, level })
        }
    }
    const full = lines.join('\n')
    if (full.length <= tipLimit) return full

    // A clipped percentage or timestamp can look like a different reading.
    items.sort((a, b) => b.level - a.level)
    let brief = 'MADK'
    for (const [i, item] of items.entries()) {
        const next = brief + '\n' + item.text
        const more = '\n… 另有 ' + (items.length - i) + ' 项'
        if (next.length + more.length > tipLimit) return brief + more
        brief = next
    }
    return brief
}
function trayUpdater(write) {
    let timer
    return function update(cards, privateMode) {
        clearTimeout(timer)
        const now = Date.now()
        write(tooltip(cards, now, privateMode))
        if (privateMode) return
        let next = Infinity
        for (const card of cards)
            for (const r of card.windows)
                if (r.state === 'current' && r.freshUntil > now)
                    next = Math.min(next, r.freshUntil)
        if (next !== Infinity) {
            const delay = Math.max(1, Math.min(15000, next - Date.now()))
            timer = setTimeout(() => update(cards, false), delay)
            timer.unref()
        }
    }
}
module.exports = { issue, panels, alertQueue, clamp, layout, tooltip, trayUpdater }
