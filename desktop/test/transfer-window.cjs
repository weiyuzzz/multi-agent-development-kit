// Offline Electron entry for the transfer UI test. No executable, GitHub, or device access.
const assert = require('node:assert/strict')
const adapter = require('../host/transfer.cjs')
const create = adapter.reviewer
const approval = 'a'.repeat(64)
let published = false
adapter.reviewer = (config, confirm) => create(config, confirm, async (_, argv) => {
    assert.equal(config.issue, 'one/business#12')
    if (argv.includes('--apply')) {
        assert.deepEqual(argv.slice(-3), ['--apply', '--approve-transfer', approval])
        assert.equal(published, false)
        published = true
    }
    return {
        issue: config.issue, worker: config.worker, handoff_id: config.id,
        previous: 'asg_first', assignment_id: 'asg_second', from_session: 'session-first',
        status: published ? 'published' : 'preview',
        expires: Number(argv[argv.indexOf('--expires') + 1]), execution_authorized: false,
        published, released: true,
        checkpoint: 'c'.repeat(40), revision: 'd'.repeat(40), branch: 'feat/12-export',
        completed: ['完成导出命令'], blockers: [], remaining: ['复验恢复过程'],
        tests_run: [{ command: 'python -m pytest', result: 'passed' }],
        approval, reason: 'eligible_online_with_capacity_and_independent_release',
        checklist: [{ id: 'ac-1', description: '导出记录可以复核', passes: false }],
        previous_checklist: [{ id: 'ac-1', description: '导出记录可以复核', passes: true }],
    }
})
require('../host/main.cjs')
