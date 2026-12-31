const { test } = require('node:test')
const assert = require('node:assert/strict')
const { once, EventEmitter } = require('node:events')
const { tmpdir } = require('node:os')
const { mkdtempSync, mkdirSync } = require('node:fs')
const { join } = require('node:path')
const { startCollector, stopCollector, collectorPids } = require('../host/collector.cjs')

test(
    'Windows observer uses one private IPC channel and exits on stop or parent disconnect',
    { skip: process.platform !== 'win32', timeout: 30000 },
    async (t) => {
        const root = mkdtempSync(join(tmpdir(), 'madk-fork-'))
        const home = join(root, 'profile')
        mkdirSync(home)
        const env = { SYSTEMROOT: process.env.SYSTEMROOT, HOME: root, USERPROFILE: root,
            TEMP: root, TMP: root, APPDATA: root, LOCALAPPDATA: root, PATH: root }
        for (const disconnect of [false, true]) {
            const child = startCollector(env)
            t.after(() => { if (child.exitCode === null && !child.killed) child.kill() })
            assert.deepEqual(collectorPids(), [child.pid])
            const message = new Promise((resolve, reject) => {
                child.on('message', result => {
                    if (result.status !== 'loading') resolve(result)
                })
                child.once('exit', () => reject(Error('Exited before reporting')))
            })
            const exited = once(child, 'exit')
            child.postMessage({ action: 'select', selection: {
                generation: 1, home, key: Buffer.alloc(32),
            } })
            const sample = await message
            assert.equal(sample.generation, 1)
            assert.equal(sample.status, 'missing')
            if (disconnect) child.disconnect()
            else stopCollector(child)
            assert.deepEqual(await exited, [0, null])
            assert.deepEqual(collectorPids(), [])
        }
    },
)

test('a clean shutdown cancels escalation and a lost channel stops only its child', t => {
    t.mock.timers.enable({ apis: ['setTimeout'] })
    let kills = 0
    const child = Object.assign(new EventEmitter(), {
        postMessage: message => assert.deepEqual(message, { action: 'stop' }),
        kill: () => { kills++ },
    })
    stopCollector(child)
    child.emit('exit', 0)
    t.mock.timers.tick(1600)
    assert.equal(kills, 0)
    stopCollector(child)
    t.mock.timers.tick(1600)
    assert.equal(kills, 1)
    child.postMessage = () => { throw Error('closed') }
    stopCollector(child)
    t.mock.timers.tick(1600)
    assert.equal(kills, 2)
})
