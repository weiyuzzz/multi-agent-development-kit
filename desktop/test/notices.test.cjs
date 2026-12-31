const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const test = require('node:test')
const notices = require('../tools/notices.cjs')

function inputs() {
    return ['react', 'react-dom', 'scheduler', 'lucide-react'].map(name => {
        const dir = path.join(__dirname, '..', 'node_modules', name)
        const { version, license } = require(path.join(dir, 'package.json'))
        const text = fs.readFileSync(path.join(dir, 'LICENSE'), 'utf8').trim()
        return { name, version, identifier: license, text }
    })
}

test('preserves the full text including both Lucide and Feather notices', () => {
    const entries = inputs()
    const result = notices.renderer(entries)
    assert.equal(result.length, entries.length)
    assert.ok(result.at(-1).includes('Lucide Icons'))
    assert.ok(result.at(-1).includes('Cole Bemis'))
    assert.deepEqual(notices.renderer(entries), result)
})

test('missing, duplicate, unknown, changed or truncated renderer notices stop the build', () => {
    const entries = inputs()
    assert.throws(() => notices.renderer(entries.slice(1)), /Missing renderer/)
    assert.throws(() => notices.renderer([...entries, entries[0]]), /Duplicate/)
    for (const changes of [
        { name: 'missing-dependency' }, { version: '0' }, { identifier: 'unknown' },
        { text: undefined }, { text: entries.at(-1).text.split('The MIT License')[0] },
    ]) {
        assert.throws(() => notices.renderer([...entries.slice(0, -1), { ...entries.at(-1), ...changes }]),
            /Unexpected renderer|Incomplete renderer/)
    }
})

test('checks the on-disk file and never repairs or overwrites changed output', t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'madk-notices-'))
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
    const file = path.join(dir, 'LICENSES.madk.txt')
    const text = notices.renderer(inputs()).join('\n')
    assert.throws(() => notices.check(dir, text), /ENOENT/)
    fs.writeFileSync(file, text)
    notices.check(dir, text)
    fs.writeFileSync(file, 'truncated')
    assert.throws(() => notices.check(dir, text), /do not match/)
    assert.equal(fs.readFileSync(file, 'utf8'), 'truncated')
})

function runtimeFiles(separator) {
    const entries = require('../package-lock.json').packages
    return Object.entries(entries)
        .filter(([key, entry]) => key === '' || !entry.dev)
        .map(([key]) => separator + path.posix.join(key, 'package.json').replaceAll('/', separator))
}

test('inventory matches root and runtime manifests in either archive path style', () => {
    for (const sep of ['/', '\\']) {
        const files = runtimeFiles(sep)
        notices.inventory([...files.reverse(), sep + 'host', sep + 'test-package.json'])
        assert.throws(() => notices.inventory(files.slice(1)), /Missing/)
        assert.throws(() => notices.inventory(files.slice(0, -1)), /Missing/)
        assert.throws(() => notices.inventory([...files, files[0]]), /Unexpected/)
    }
})

test('rejects the fast-uri benchmark and unlisted manifests anywhere in the archive', () => {
    const files = runtimeFiles('/')
    for (const entry of [
        '/node_modules/fast-uri/benchmark/package.json',
        '\\node_modules\\fast-uri\\benchmark\\equal.mjs',
        '/node_modules/ajv/node_modules/other/package.json',
        '/node_modules/@hidden/unlisted/PACKAGE.JSON',
        '/dist/other/package.json',
        '/node_modules/fast-uri-copy/package.json',
    ]) {
        assert.throws(() => notices.inventory([...files, entry]), /Unexpected/)
    }
})
