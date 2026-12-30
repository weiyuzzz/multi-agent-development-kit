// Only local, encrypted observations. No remote client or Worker state is reachable here.
const fs = require('node:fs')
const { randomBytes } = require('node:crypto')
const { check } = require('./validation.cjs')

function read(path) {
    const file = fs.lstatSync(path, { throwIfNoEntry: false })
    if (!file) return null
    if (!file.isFile() || file.isSymbolicLink()) throw Error('Expected a local file')
    return fs.readFileSync(path)
}

function decode(bytes, storage) {
    if (!storage.isEncryptionAvailable() ||
        storage.getSelectedStorageBackend?.() === 'basic_text') throw Error('Private storage required')
    // Both archive versions contain a 64-character salt alone. A truncated
    // native storage record can terminate Electron before JS can catch an error.
    if (bytes.length < 64) throw Error('Truncated observation archive')
    const value = JSON.parse(storage.decryptString(bytes))
    check(value)
    return value
}

function replace(path, bytes, expected) {
    const temp = path + '.' + randomBytes(16).toString('hex') + '.tmp'
    const fd = fs.openSync(temp, 'wx', 0o600)
    try {
        try {
            fs.writeFileSync(fd, bytes)
            fs.fsyncSync(fd)
        } finally {
            fs.closeSync(fd)
        }
        if (!fs.readFileSync(temp).equals(bytes)) throw Error('Staging failed')
        if (!expected) {
            // Exclusive create even if another copy appeared during staging.
            fs.linkSync(temp, path)
        } else {
            if (!read(path)?.equals(expected)) throw Error('Archive changed')
            fs.renameSync(temp, path)
        }
    } finally {
        try {
            fs.unlinkSync(temp)
        } catch (e) {
            if (e.code !== 'ENOENT') throw e
        }
    }
}

function openArchive(path, storage, previous, empty) {
    if (!storage.isEncryptionAvailable() ||
        storage.getSelectedStorageBackend?.() === 'basic_text') throw Error('Private storage required')
    let original = read(path)
    const backup = path + '.previous'
    if (!original && read(backup)) throw Error('Confirm recovery first')
    const input = original || (previous && read(previous))
    const value = input ? decode(input, storage) : empty()
    value.version = 2
    return {
        value,
        reopened: Boolean(input),
        save(next) {
            check(next)
            if (next.version !== 2) throw Error('Invalid version')
            const encoded = storage.encryptString(JSON.stringify(next))
            decode(encoded, storage)
            if (original) {
                if (!read(path)?.equals(original)) throw Error('Archive changed')
                replace(backup, original, read(backup))
            }
            replace(path, encoded, original)
            original = encoded
        },
    }
}

function recover(path, storage) {
    if (read(path)) throw Error('Keep the current file')
    const bytes = read(path + '.previous')
    if (!bytes || decode(bytes, storage).version !== 2) throw Error('Missing compatible backup')
    replace(path, bytes, null)
    if (!read(path).equals(bytes)) throw Error('Verify recovered archive')
}

module.exports = { openArchive, recover }
