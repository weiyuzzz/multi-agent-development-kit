const test = require('node:test')
const assert = require('node:assert/strict')
const schema = require('../../schemas/desktop-candidate.schema.json')
const { evaluate } = require('../tools/release-check.cjs')
const candidate = 'a'.repeat(40)
const artifact = 'b'.repeat(64)
const platform = 'win32'
function evidence() {
    return {
        version: 1, candidate, artifact, platform,
        checks: Object.fromEntries(schema.properties.checks.required.map((key) =>
            [key, { candidate, artifact, platform, passed: true, evidence: 'proof-' + key }])),
        cold_start_ms: Array(30).fill(3000), open_panel_ms: [250],
        local_update_ms: [3000], lan_update_ms: [5000], hidden_seconds: 600,
        cpu_percent: 1, private_mb: 350, soak_seconds: 72 * 3600,
    }
}
test('Even complete evidence only invites manual review', () => {
    const result = evaluate(evidence(), candidate, artifact)
    assert.equal(result.status, 'manual-review')
    assert.equal(result.releaseAuthorized, false)
    assert.equal(JSON.stringify(result).includes('proof-'), false)
})
test('Mixed versions, missing signatures and short observations stay outstanding', () => {
    const sample = evidence()
    sample.checks.D04.artifact = 'c'.repeat(64)
    sample.checks.D10.platform = 'linux'
    sample.checks.signature = null
    sample.cold_start_ms.pop()
    sample.cpu_percent = null
    sample.soak_seconds -= 1
    assert.deepEqual(evaluate(sample, candidate, artifact).missing,
        ['D04', 'D10', 'signature', 'cold_start_ms', 'soak_seconds', 'cpu_percent'])
    assert.ok(evaluate(sample, candidate, 'd'.repeat(64)).missing.includes('artifact'))
    delete sample.checks.signature
    assert.throws(() => evaluate(sample, candidate, artifact))
})
test('Nearest rank p95 and missing latency measurements', () => {
    const sample = evidence()
    sample.cold_start_ms.splice(-2, 2, 3120, 3425)
    sample.open_panel_ms = []
    const result = evaluate(sample, candidate, artifact)
    assert.equal(result.metrics.cold_start_ms.p95, 3120)
    assert.deepEqual(result.missing, ['cold_start_ms', 'open_panel_ms'])
})
