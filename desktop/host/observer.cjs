// One short-lived, owned stdio client. No rollout, credential or project file reads.
const { spawn } = require('node:child_process')
const { createHmac, randomBytes } = require('node:crypto')
const { join } = require('node:path')
const { homedir } = require('node:os')
const { mainUsage } = require('./codex-limits.cjs')
const { balance } = require('./windows.cjs')

const sessionKey = randomBytes(32)
const source = 'Codex App Server'
const plans = new Map([
    ['self_serve_business_prolite', 'Business'],
    ['self_serve_business_usage_based', 'Business'],
    ['business', 'Business'],
    ['team', 'Team'],
    ['enterprise', 'Enterprise'],
    ['enterprise_cbp_usage_based', 'Enterprise'],
    ['free', 'Free'],
    ['pro', 'Pro'],
    ['prolite', 'Pro'],
    ['plus', 'Plus'],
    ['go', 'Go'],
])
const clean = (s) =>
    typeof s === 'string'
        ? s
              .replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g, '')
              .trim()
              .slice(0, 72)
        : ''
const signedIn = (a) => a?.type === 'chatgpt' && Boolean(clean(a.email))
const validId = (id) => typeof id === 'string' && id.trim().length > 0

function account(result, key = sessionKey, usageId) {
    const a = result?.account
    if (!signedIn(a)) return null
    const workspace = clean(a.workspaceName)
    const route = result.workspaceRouting
    const workspaceId = route?.chatgptAccountId
    if (route != null && !validId(workspaceId)) return null
    if (usageId != null && (!validId(usageId) || (route != null && workspaceId !== usageId)))
        return null

    // A usage account is not a user. Keep legacy proofs unchanged when neither ID exists.
    const fields = [result.userId, a.email, a.workspaceName, a.planType]
    if (route != null) fields.push('workspace', workspaceId)
    else if (usageId != null) fields.push('usage', usageId)
    const fingerprint = createHmac('sha256', key)
        .update(JSON.stringify(fields))
        .digest('hex')
    return { fingerprint, workspace: workspace || null, plan: plans.get(a.planType) || null }
}
function windows(result) {
    const group = mainUsage(result).bucket
    if (!group) return []
    const out = new Map()
    for (const item of [group.primary, group.secondary]) {
        if (!item) continue
        const { windowDurationMins: minutes, usedPercent: used, resetsAt: reset } = item
        if (
            !Number.isSafeInteger(minutes) ||
            minutes <= 0 ||
            !Number.isInteger(used) ||
            used < 0 ||
            used > 100 ||
            !Number.isSafeInteger(reset) ||
            reset < 1 ||
            reset >= 253402300800
        )
            continue
        if (out.has(minutes)) return []
        out.set(minutes, { minutes, remaining: 100 - used, reset })
    }
    return [...out.values()].sort((a, b) => a.minutes - b.minutes)
}
function observe(home, { signal, launch = spawn, timeout = 20000, key } = {}) {
    const env = { CODEX_HOME: home }
    for (const key of [
        'USERPROFILE',
        'HOME',
        'APPDATA',
        'LOCALAPPDATA',
        'SYSTEMROOT',
        'TEMP',
        'TMP',
        'PATH',
        'PROGRAMFILES',
        'COMSPEC',
        'PATHEXT',
    ]) {
        if (process.env[key]) env[key] = process.env[key]
    }
    const exe =
        process.platform === 'win32'
            ? join(env.LOCALAPPDATA, 'Programs', 'OpenAI', 'Codex', 'bin', 'codex.exe')
            : 'codex'
    return new Promise((resolve) => {
        let child,
            timer,
            before,
            usageId,
            usagePlan,
            restricted,
            quota,
            credits,
            observedAt,
            pending = '',
            id = 0,
            done = false
        const abort = () => finish('cancelled')
        function finish(status, data = {}) {
            if (done) return
            done = true
            clearTimeout(timer)
            signal?.removeEventListener('abort', abort)
            if (child) {
                child.stdin.destroy()
                child.stdout.destroy()
                child.kill()
            }
            resolve({ status, source, ...data })
        }
        if (signal?.aborted) return abort()
        try {
            child = launch(exe, ['app-server', '--stdio'], {
                windowsHide: true,
                shell: false,
                cwd: homedir(),
                env,
                stdio: ['pipe', 'pipe', 'ignore'],
            })
        } catch {
            return finish('unavailable')
        }
        signal?.addEventListener('abort', abort, { once: true })
        timer = setTimeout(() => finish('timeout'), timeout)
        child.once('error', (e) => finish(e.code === 'ENOENT' ? 'missing' : 'unavailable'))
        child.once('exit', () => finish('unavailable'))
        child.stdin.on('error', () => finish('unavailable'))
        child.stdout.on('error', () => finish('unavailable'))
        const send = (msg) => child.stdin.write(JSON.stringify(msg) + '\n')
        const read = () => send({ method: 'account/read', id, params: { refreshToken: false } })
        child.stdout.setEncoding('utf8')
        child.stdout.on('data', (data) => {
            pending += data
            if (pending.length > 1024 * 1024) return finish('unavailable')
            while (!done && pending.includes('\n')) {
                const end = pending.indexOf('\n')
                let reply
                try {
                    reply = JSON.parse(pending.slice(0, end))
                } catch {
                    return finish('unavailable')
                }
                pending = pending.slice(end + 1)
                if (reply?.id !== id || reply.method) continue
                if (reply.error || !reply.result) {
                    const wait = reply.error?.data?.retryAfterMs
                    return finish(
                        'unavailable',
                        Number.isSafeInteger(wait) && wait > 0 ? { retryAfterMs: wait } : {},
                    )
                }
                switch (id++) {
                    case 0:
                        send({ method: 'initialized' })
                        read()
                        break
                    case 1:
                        before = account(reply.result, key)
                        if (!before) return finish(signedIn(reply.result.account) ? 'changed' : 'login')
                        send({
                            method: 'account/rateLimits/read',
                            id,
                            params: { excludeResetCreditDetails: true },
                        })
                        break
                    case 2: {
                        const usage = mainUsage(reply.result)
                        usageId = reply.result.accountId
                        usagePlan = usage.plan
                        restricted = usage.restricted
                        quota = windows(reply.result)
                        credits = balance(reply.result)
                        observedAt = Date.now()
                        read()
                        break
                    }
                    case 3: {
                        if (before.fingerprint !== account(reply.result, key)?.fingerprint)
                            return finish('changed')
                        const identity = usageId == null ? before : account(reply.result, key, usageId)
                        const loginPlan = reply.result.account.planType
                        if (!identity || (usagePlan != null && loginPlan != null && usagePlan !== loginPlan))
                            return finish('changed')
                        return finish(quota.length || credits !== null ? 'ready' : 'unknown', {
                            ...identity,
                            restricted,
                            quota,
                            credits,
                            observedAt,
                        })
                    }
                }
            }
        })
        send({
            method: 'initialize',
            id,
            params: { clientInfo: { name: 'madk_observer', version: '1.0' } },
        })
    })
}
module.exports = { observe, windows, account, source }
