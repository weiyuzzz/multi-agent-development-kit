const { createMonitor } = require('./monitor.cjs')
const port = process.parentPort
function send(result) {
    if (port) port.postMessage(result)
    else if (process.connected) process.send(result, (error) => { if (error) stop() })
}
const monitors = new Map()
function stop() {
    for (const monitor of monitors.values()) monitor.clear()
    process.exit(0)
}
function receive(data) {
    if (data.action === 'select') {
        const monitor = createMonitor(send)
        monitors.set(data.selection.generation, monitor)
        monitor.select(data.selection)
    }
    if (data.action === 'refresh') monitors.get(data.id)?.poll()
    if (data.action === 'remove') {
        monitors.get(data.id)?.clear()
        monitors.delete(data.id)
    }
    if (data.action === 'stop') stop()
}
if (port) {
    port.on('message', ({ data }) => receive(data))
    port.on('close', stop)
} else if (process.send) {
    process.on('disconnect', stop)
    process.on('message', receive)
} else {
    process.exitCode = 1
}
