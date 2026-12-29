const { createMonitor } = require('./monitor.cjs')
const port = process.parentPort
const monitors = new Map()
function stop() {
    for (const monitor of monitors.values()) monitor.clear()
    process.exit(0)
}
port.on('message', ({ data }) => {
    if (data.action === 'select') {
        const monitor = createMonitor((result) => port.postMessage(result))
        monitors.set(data.selection.generation, monitor)
        monitor.select(data.selection)
    }
    if (data.action === 'refresh') monitors.get(data.id)?.poll()
    if (data.action === 'remove') {
        monitors.get(data.id)?.clear()
        monitors.delete(data.id)
    }
    if (data.action === 'stop') stop()
})
port.on('close', stop)
