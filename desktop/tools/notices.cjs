// Windows afterPack hook. The verifier and the build dependencies stay outside app.asar.
const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')
const asar = require('@electron/asar')
const { path7za } = require('7zip-bin')
const lock = require('../package-lock.json').packages
const root = path.resolve(__dirname, '..')
const output = 'LICENSES.madk.txt'
const manifest = 'dist/renderer-licenses.json'
const read = file => fs.readFileSync(file, 'utf8').trim()

function license(dir) {
    const name = fs.readdirSync(dir).find(file => /^licen[cs]e(\.(md|txt))?$/i.test(file))
    assert(name, 'Missing license in ' + dir)
    const text = read(path.join(dir, name))
    assert(text, 'Empty license in ' + dir)
    return { name, text }
}

function renderer(entries) {
    const required = new Set(['lucide-react', 'react', 'react-dom', 'scheduler'])
    const seen = new Set()
    const notices = []
    for (const { name, version, identifier, text } of entries) {
        const key = 'node_modules/' + name
        const pkg = lock[key]
        assert(pkg && pkg.version === version && pkg.license && pkg.license === identifier,
            'Unexpected renderer package ' + name)
        assert(!seen.has(name), 'Duplicate renderer package ' + name)
        seen.add(name)
        required.delete(name)
        const source = license(path.join(root, key)).text
        assert(text === source, 'Incomplete renderer license for ' + name)
        notices.push(name + '@' + version + ' (' + identifier + ')\n' + source)
    }
    assert(!required.size, 'Missing renderer packages: ' + [...required].join(', '))
    return notices
}

// Check the archive in both directions. A dependency can ship a nested project
// that isn't a production package in our lockfile.
function inventory(files) {
    const expected = new Set(['package.json'])
    for (const [key, entry] of Object.entries(lock)) {
        if (key && !entry.dev) expected.add(key + '/package.json')
    }
    for (const file of files) {
        const name = file.replaceAll('\\', '/').replace(/^\//, '')
        assert(!/^node_modules\/fast-uri\/benchmark(\/|$)/i.test(name),
            'Unexpected benchmark content: ' + name)
        if (/(^|\/)package\.json$/i.test(name)) {
            assert(expected.delete(name), 'Unexpected or duplicate package manifest: ' + name)
        }
    }
    assert(!expected.size, 'Missing package manifests: ' + [...expected].join(', '))
}

function collect(folder) {
    const archive = path.join(folder, 'resources', 'app.asar')
    asar.uncache(archive)
    inventory(asar.listPackage(archive))
    const extract = name => asar.extractFile(archive, path.normalize(name)).toString('utf8').trim()
    const pkg = JSON.parse(extract('package.json'))
    assert(pkg.name === lock[''].name && pkg.version === lock[''].version, 'Unexpected app version')
    const project = read(path.join(root, '..', 'LICENSE'))
    assert(project, 'Missing MADK license')
    const notices = [pkg.name + '@' + pkg.version + '\n' + project]
    const data = extract(manifest)
    assert(data === read(path.join(root, manifest)), 'Renderer manifest changed during packaging')
    notices.push(...renderer(JSON.parse(data)))

    // Check production dependencies against the actual files in the archive.
    for (const [key, entry] of Object.entries(lock)) {
        if (!key || entry.dev) continue
        const info = JSON.parse(extract(key + '/package.json'))
        assert(key.endsWith('/' + info.name) && info.version === entry.version &&
            entry.license && entry.license === info.license, 'Unexpected runtime package ' + key)
        const { name, text } = license(path.join(root, key))
        assert(extract(key + '/' + name) === text, 'Incomplete runtime license for ' + key)
        notices.push(info.name + '@' + info.version + ' (' + info.license + ')\n' + text)
    }
    for (const name of ['LICENSE.electron.txt', 'LICENSES.chromium.html']) {
        assert(fs.statSync(path.join(folder, name)).size > 0, 'Empty ' + name)
    }
    notices.push('Electron: LICENSE.electron.txt\nChromium: LICENSES.chromium.html')
    return notices.join('\n\n' + '-'.repeat(72) + '\n\n') + '\n'
}

function check(folder, expected = collect(folder)) {
    assert(fs.readFileSync(path.join(folder, output), 'utf8') === expected,
        'Packaged notices do not match the build')
}

async function afterPack({ appOutDir, electronPlatformName }) {
    if (electronPlatformName !== 'win32') return
    const text = collect(appOutDir)
    fs.writeFileSync(path.join(appOutDir, output), text, { flag: 'wx' })
    check(appOutDir, text)
    console.log('MADK package notices verified')
}

// Read only the embedded payload of our own x64 build. Never launch the installer.
function verifyInstaller(folder, installer) {
    check(folder)
    for (const name of [output, 'LICENSE.electron.txt', 'LICENSES.chromium.html', 'resources/app.asar']) {
        const bytes = execFileSync(path7za, ['x', '-so', installer, name], {
            windowsHide: true, maxBuffer: 64 * 1024 * 1024,
        })
        assert(bytes.length && bytes.equals(fs.readFileSync(path.join(folder, name))),
            'Missing or changed installer payload: ' + name)
    }
}

module.exports = Object.assign(afterPack, { renderer, inventory, check, verifyInstaller })
if (require.main === module) {
    const pkg = require('../package.json')
    const release = path.join(root, pkg.build.directories.output)
    verifyInstaller(path.join(release, 'win-unpacked'),
        path.join(release, pkg.build.productName + ' Setup ' + pkg.version + '.exe'))
    console.log('MADK Windows installer payload verified')
}
