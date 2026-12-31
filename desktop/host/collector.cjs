const { fork } = require('node:child_process')
const { join } = require('node:path')
const children = new Set()

function startCollector(env) {
    const script = join(__dirname, 'service.cjs')
    if (process.platform !== 'win32')
        return require('electron').utilityProcess.fork(script, [], {
            env, serviceName: 'MADK Observer', stdio: 'ignore',
        })

    // This service needs only Node. Avoid creating a Chromium utility process on Windows.
    const child = fork(script, [], {
        execPath: process.execPath,
        execArgv: [],
        env: { ...env, ELECTRON_RUN_AS_NODE: '1' },
        windowsHide: true,
        stdio: 'ignore',
        serialization: 'advanced',
    })
    // A disconnected IPC channel need not emit 'close' after the process exits.
    if (child.pid) children.add(child)
    child.once('exit', () => children.delete(child))
    child.postMessage = (data) => {
        if (!child.connected) throw Error('Observer disconnected')
        child.send(data, (err) => { if (err) child.emit('error', err) })
    }
    return child
}

function stopCollector(child) {
    const timer = setTimeout(() => child.kill(), 1500)
    timer.unref()
    child.once('exit', () => clearTimeout(timer))
    try {
        child.postMessage({ action: 'stop' })
    } catch {
        clearTimeout(timer)
        child.kill()
    }
}

// Main-process diagnostics only. app.getAppMetrics() does not enumerate Node forks.
function collectorPids() {
    return [...children].map(child => child.pid).filter(Number.isSafeInteger)
}

module.exports = { startCollector, stopCollector, collectorPids }
