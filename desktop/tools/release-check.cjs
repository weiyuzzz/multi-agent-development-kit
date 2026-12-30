// Offline reviewer tool. Excluded from the desktop package.
const fs = require('node:fs')
const { createHash } = require('node:crypto')
const Ajv = require('ajv/dist/2020')
const schema = require('../../schemas/desktop-candidate.schema.json')
const validate = new Ajv().compile(schema)
const targets = {
    cold_start_ms: 3000, open_panel_ms: 250, local_update_ms: 3000, lan_update_ms: 5000,
}

function evaluate(evidence, candidate, digest) {
    if (!validate(evidence) || !/^[0-9a-f]{40}$/.test(candidate) ||
        !/^[0-9a-f]{64}$/.test(digest)) throw Error('Invalid review input')
    const missing = []
    if (evidence.candidate !== candidate) missing.push('candidate')
    if (evidence.artifact !== digest) missing.push('artifact')
    for (const [key, value] of Object.entries(evidence.checks)) {
        if (value?.candidate !== candidate || value?.artifact !== digest ||
            value?.platform !== evidence.platform || value?.passed !== true) missing.push(key)
    }
    const metrics = {}
    for (const [key, limit] of Object.entries(targets)) {
        const samples = [...evidence[key]].sort((a, b) => a - b)
        const p95 = samples[Math.ceil(samples.length * 0.95) - 1] ?? null
        metrics[key] = { count: samples.length, p95, limit }
        if (p95 === null || p95 > limit || (key === 'cold_start_ms' && samples.length < 30))
            missing.push(key)
    }
    const { hidden_seconds, cpu_percent, private_mb, soak_seconds } = evidence
    if (soak_seconds < 72 * 3600) missing.push('soak_seconds')
    if (hidden_seconds < 600) missing.push('hidden_seconds')
    if (cpu_percent === null || cpu_percent > 1) missing.push('cpu_percent')
    if (private_mb === null || private_mb > 350) missing.push('private_mb')
    return {
        status: missing.length ? 'incomplete' : 'manual-review',
        releaseAuthorized: false, candidate, artifact: digest, platform: evidence.platform,
        metrics, hidden_seconds, cpu_percent, private_mb, soak_seconds, missing,
    }
}

// JSON.parse keeps only the last occurrence of each decoded key. In valid JSON
// every colon outside a string introduces exactly one object member.
function parseEvidence(text) {
    const value = JSON.parse(text)
    let members = 0
    let quoted = false
    for (let i = 0; i < text.length; i++) {
        if (quoted && text[i] === '\\') i++
        else if (text[i] === '"') quoted = !quoted
        else if (!quoted && text[i] === ':') members++
    }
    if (members !== countMembers(value)) throw Error('Duplicate evidence field')
    return value
}

function countMembers(value) {
    if (value === null || typeof value !== 'object') return 0
    const array = Array.isArray(value)
    const children = array ? value : Object.values(value)
    let count = array ? 0 : children.length
    for (const child of children) count += countMembers(child)
    return count
}

async function inspect([candidate, artifact, evidence, ...extra]) {
    if (!evidence || extra.length || !fs.lstatSync(artifact).isFile() ||
        !fs.lstatSync(evidence).isFile() || fs.statSync(evidence).size > 4000000)
        throw Error('Invalid paths')
    const hash = createHash('sha256')
    for await (const chunk of fs.createReadStream(artifact)) hash.update(chunk)
    return evaluate(parseEvidence(fs.readFileSync(evidence, 'utf8').replace(/^\uFEFF/, '')),
        candidate, hash.digest('hex'))
}
if (require.main === module) {
    inspect(process.argv.slice(2)).then((report) => {
        console.log(JSON.stringify(report))
        if (report.missing.length) process.exitCode = 1
    }).catch(() => {
        console.error('Check candidate SHA, artifact and local evidence file')
        process.exitCode = 2
    })
}
module.exports = { evaluate, inspect }
