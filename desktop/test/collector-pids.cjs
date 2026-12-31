// Chromium lists utility processes, but not the Windows Node child. Keep both
// sources in the check so a duplicate or a late exit cannot go undetected.
function collectorPids(client) {
    return client.evaluate(({ app }, entry) => {
        const load = process.getBuiltinModule('node:module').createRequire(entry)
        const node = load('../host/collector.cjs').collectorPids()
        const utility = app.getAppMetrics().filter(m => m.name === 'MADK Observer')
        return [...node, ...utility.map(m => m.pid)]
    }, __filename)
}
module.exports = { collectorPids }
