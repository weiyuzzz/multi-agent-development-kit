const { createMonitor } = require('./monitor.cjs')
const port = process.parentPort
const monitor = createMonitor((data) => port.postMessage(data))
port.on('message', ({ data }) => {
    if (data.action === 'select') monitor.select(data.selection)
    if (data.action === 'refresh') monitor.poll()
    if (data.action === 'stop') {
        monitor.clear()
        process.exit(0)
    }
})
port.on('close', () => {
    monitor.clear()
    process.exit(0)
})
