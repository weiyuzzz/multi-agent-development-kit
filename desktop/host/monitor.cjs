const { observe, source } = require('./observer.cjs')
const { cadence } = require('./risk.cjs')
const retryAfter = 60_000

// All state is in memory. The renderer never receives the directory or account key.
function createMonitor(emit, read = observe, now = Date.now, elapsed = () => performance.now()) {
    let selected,
        running,
        timer,
        identity,
        next = 0
    function clear() {
        clearTimeout(timer)
        selected = undefined
        identity = undefined
        next = 0
        running?.abort()
        running = undefined
    }
    async function poll() {
        if (!selected || running || next > elapsed()) return
        clearTimeout(timer)
        const controller = new AbortController()
        running = controller
        // Only elapsed time gates reads. Wall time is for observation and display.
        next = elapsed() + retryAfter
        const { generation, home } = selected
        emit({ generation, status: 'loading', source, refreshInMs: retryAfter })
        let report
        try {
            report = await read(home, { signal: controller.signal, key: selected.key })
        } catch {
            report = { status: 'unavailable', source }
        }
        if (running !== controller) return
        running = undefined
        const { fingerprint, ...safe } = report
        if (
            report.status === 'changed' ||
            report.status === 'login' ||
            (identity && fingerprint && fingerprint !== identity)
        ) {
            clear()
            emit({ generation, status: report.status === 'login' ? 'login' : 'changed', source })
            return
        }
        if (fingerprint) identity = fingerprint
        const policy = cadence(report, selected.adaptive)
        const received = elapsed()
        if (report.retryAfterMs) next = Math.max(next, received + policy.manual)
        const due = received + policy.wait
        emit({
            ...safe,
            ...(selected.key ? { fingerprint } : {}),
            generation,
            refreshInMs: Math.max(0, next - received),
            scheduled: now() + policy.wait,
            intervalMs: policy.interval,
        })
        function schedule() {
            const remaining = due - elapsed()
            if (remaining <= 0) return void poll()
            timer = setTimeout(schedule, Math.min(Math.ceil(remaining), 2_147_483_647))
            timer.unref()
        }
        schedule()
    }
    return {
        select(selection) {
            clear()
            selected = selection
            return poll()
        },
        poll,
        clear,
    }
}

function diagnostics(state, version, platform, screens) {
    return {
        schemaVersion: 1,
        version,
        platform,
        displayScales: screens.map((d) => d.scaleFactor),
        status: state.status,
        source,
        observedAt: state.observedAt ?? null,
        periods: state.quota?.map((q) => q.minutes) ?? [],
    }
}
module.exports = { createMonitor, diagnostics }
