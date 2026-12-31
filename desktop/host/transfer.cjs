// Only the Leader's launch environment can select a project, executable and candidate.
// Do not send CLI arguments, errors or the one-use approval digest to either renderer.
const { execFile } = require('node:child_process')
const { isAbsolute, basename } = require('node:path')
const { randomUUID } = require('node:crypto')
const { isDeepStrictEqual, promisify } = require('node:util')
const { parseUniqueJson } = require('./unique-json.cjs')
const execute = promisify(execFile)
const keys = ['--project-repository', '--device', '--baseline', '--state-dir', '--planning',
    '--heartbeat-dir', '--quota-snapshot', '--handoff-id', '--to-worker']
const valid = (value) => typeof value === 'string' && value.length > 0 &&
    !/[\x00-\x1f\u202a-\u202e\u2066-\u2069]/u.test(value)
const sha = (value) => valid(value) && /^[a-f0-9]{40}$/.test(value)
function requireValid(ok) {
    if (!ok) throw Error('Invalid transfer evidence')
}

function launchOptions(env) {
    const cli = env.MADK_DESKTOP_LEADER_CLI
    const raw = env.MADK_DESKTOP_TRANSFER_ARGS
    const issue = env.MADK_DESKTOP_TRANSFER_ISSUE
    delete env.MADK_DESKTOP_LEADER_CLI
    delete env.MADK_DESKTOP_TRANSFER_ARGS
    delete env.MADK_DESKTOP_TRANSFER_ISSUE
    if (!cli && !raw && !issue) return
    try {
        requireValid(valid(cli) && isAbsolute(cli) && /^madk(\.exe)?$/i.test(basename(cli)))
        requireValid(valid(issue) && /^[\w.-]+\/[\w.-]+#[1-9]\d*$/.test(issue))
        const args = JSON.parse(raw)
        requireValid(Array.isArray(args) && args.length === 2 * keys.length)
        const fields = new Map()
        for (let i = 0; i < args.length; i += 2) {
            const key = args[i], value = args[i + 1]
            requireValid(keys.includes(key) && !fields.has(key) && valid(value) && !value.startsWith('-'))
            if (keys.slice(3, 7).includes(key)) requireValid(isAbsolute(value))
            fields.set(key, value)
        }
        return { cli, args, issue, worker: fields.get('--to-worker'), id: fields.get('--handoff-id'),
            project: fields.get('--project-repository') }
    } catch {
        return { invalid: true }
    }
}
async function invoke(file, args) {
    const { stdout } = await execute(file, args, {
        shell: false, windowsHide: true, timeout: 120000, maxBuffer: 1024 * 1024,
        env: { ...process.env, PYTHONUTF8: '1' },
    })
    return parseUniqueJson(stdout)
}
function evidence(data, config, expires) {
    const { status, issue, previous, assignment_id, worker, branch, checkpoint, revision,
        from_session, remaining, blockers, previous_checklist, checklist, completed, tests_run } = data
    const awaiting = status === 'awaiting_stop_confirmation'
    const published = status === 'published'
    requireValid(awaiting || published || status === 'preview' || status === 'repair')
    requireValid(data.execution_authorized === false && data.published === published &&
        data.released === !awaiting && data.expires === expires && data.handoff_id === config.id &&
        issue === config.issue && worker === config.worker && previous !== assignment_id &&
        [previous, assignment_id, from_session, branch].every(valid) && sha(checkpoint) && sha(revision))
    if (!awaiting && !published) {
        requireValid(valid(data.approval) && /^[a-f0-9]{64}$/.test(data.approval) &&
            data.reason === 'eligible_online_with_capacity_and_independent_release')
    }
    requireValid(Array.isArray(checklist) && Array.isArray(previous_checklist) &&
        checklist.length > 0 && checklist.length === previous_checklist.length)
    const items = checklist.map((item, index) => {
        const old = previous_checklist[index]
        requireValid(item.id === 'ac-' + (index + 1) && item.id === old.id && item.passes === false &&
            valid(item.description) && item.description === old.description && typeof old.passes === 'boolean')
        return { text: item.description, passed: old.passes }
    })
    for (const list of [completed, remaining, blockers]) requireValid(Array.isArray(list) && list.every(valid))
    requireValid(Array.isArray(tests_run))
    const tests = tests_run.map(({ command, result }) => {
        requireValid(valid(command) && valid(result))
        return command + ' · ' + result
    })
    // Publication may advance the management revision. Compare the reviewed
    // evidence before formatting tests, since distinct pairs can render alike.
    const fixed = { issue, previous, assignment_id, worker, branch, checkpoint, from_session,
        remaining, blockers, completed, items, expires, handoff: config.id, project: config.project }
    return {
        view: { ...fixed, status, revision, tests },
        binding: { ...fixed, tests_run },
    }
}
function reviewer(config, confirm, run = invoke, now = () => Math.floor(Date.now() / 1000)) {
    let pending, busy = false, generation = 0
    function clear() {
        generation++
        pending = undefined
    }
    async function request(action, ticket) {
        if (busy || !config || config.invalid) return { status: 'unavailable' }
        const prior = pending
        clear()
        const current = generation
        busy = true
        try {
            const apply = action === 'confirm'
            requireValid(action === 'preview' || apply)
            const expires = apply ? prior.view.expires : now() + 300
            const args = ['leader', 'transfer', ...config.args, '--expires', String(expires)]
            if (apply) {
                requireValid(prior.ticket === ticket && expires > now())
                if (!(await confirm(prior.view))) return { status: 'cancelled' }
                requireValid(current === generation && expires > now())
                args.push('--apply', '--approve-transfer', prior.approval)
            }
            const result = await run(config.cli, args)
            requireValid(current === generation)
            const { view, binding } = evidence(result, config, expires)
            if (apply) {
                requireValid(view.status === 'published' && isDeepStrictEqual(binding, prior.binding))
            }
            if (['preview', 'repair'].includes(view.status)) {
                requireValid(expires > now())
                const ticket = randomUUID()
                pending = { ticket, view, binding, approval: result.approval }
                return { ...view, ticket }
            }
            return view
        } catch {
            // A lost acknowledgement may already have created an assignment. Re-read before retry.
            return { status: action === 'confirm' ? 'unknown' : 'unavailable' }
        } finally {
            busy = false
        }
    }
    return { request, clear }
}
module.exports = { launchOptions, reviewer }
