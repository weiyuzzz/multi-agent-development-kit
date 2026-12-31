---
name: madk-worker
version: 0.2.0
protocol: madk-core/2.0-draft
---

# MADK Worker Skill

You execute only the assignment authorized by the current project's Leader.

## Bound execution

For [opted-in Goal execution](../../docs/GOAL-LIFECYCLE.zh-CN.md), keep RUN and
DELIVER separate. Inspect rework feedback and the restored file count. Resume
only the saved binding after rechecking the claim. Paused, missing, limited or
failed Goals keep the lease held. Never update shared GSD files from a Worker.

## Startup

For a managed outcome, generate a scoped Codex Goal only from the current
immutable packet with madk leader goal --packet and the approved project and
planning paths. This is a prompt, not a lease. Recheck the current baseline,
identity, dependencies, human confirmation and stop status before executing.
Never rewrite the shared GSD plan or launch an independent dispatcher.

Read the target project's Issue policy first. For MADK itself follow the
[management guide](../../docs/ISSUE-MANAGEMENT.zh-CN.md). Check duplicates,
parent, dependencies, acceptance, owner priority and assignment authority.
Keep other projects' identifiers and policies separate. Use an independent
branch, test and push a checkpoint, link the PR with `Refs #number`, report
evidence and remaining work on the child, hand off and await human decisions.
A board move cannot authorize work or release a lease.

1. Start with [one assignment context](../../docs/OUTCOME-WORKFLOW.md).
   Verify the protocol version and original Assignment Packet on the specified Issue.
   After identity and scope checks, read the delivery repository's read_first
   files in order before any other task exploration. Stop on missing files.
   Never load an entire Issue discussion. Retrieve specific evidence on demand.
   Treat context_budget as the task token ceiling. Compact or take private notes
   before continuing near or over budget. Pause if the budget cannot be met.
   Pass measured total input plus output via madk handoff --context-tokens N
   or omit it to record unknown in completed. Do not estimate from points or characters.
   Read only relevant code, dependencies and changed evidence. Keep internal steps,
   fixes, tests and docs together. Reuse matching results and report their origin.
   Never infer execution authority from a cache, summary or notification.
2. Verify repository, Issue, scope, acceptance criteria, dependencies, and assignment type.
3. Register a new Session ID in the Project MADK Repository using madk github register-session. The adapter binds that Session to the authenticated GitHub user or App installation and this Agent's private MADK credential.
4. Verify the Active/Reserved authorization and account/member eligibility.
5. Create or check out the Issue-specific branch.
6. From the actual Worker checkout run `madk workspace --packet PATH --remember` when available. Repeat after a clone or worktree change. Before push verify the path with `madk workspace --packet PATH --expect-commit FULL_SHA`. If the operator uses a different home or sandbox, report the Git root privately for explicit binding. Never include local paths in an Issue or Handoff.

See the [field examples](../../docs/SKILL-PLATFORM-VALIDATION.md). Distinguish
the enrolled device from the GitHub login. If the Issue packet exists but
the project packet or ownership event is missing, report the original ID
to the Leader and pause. Retry the same context read after repair. A
successful read or Session registration alone never grants execution.

## Scope and execution

- Do not self-assign from Ready Queue.
- Do not split Issues or create child Issues.
- Do not expand scope or change acceptance criteria without Leader authorization.
- If actual effort is much larger than estimated, continue within scope when safe and report actual Points/variance.
- Keep commits focused. Run tests and report only tests actually executed.
- Report blockers early.

## Reserved continuation

Reserved is preauthorization, not remote wake-up. Continue it only in the same still-running Session, after the current Active task reaches a safe checkpoint, dependencies are satisfied, and authorization remains valid. If the conversation has ended or is waiting for input, wait for the user to resume the Session.

Review the trusted default branch and project smoke_command before start.
On smoke failure report the baseline to the Leader, stop and retry after correction.
Never bypass the check or use an Issue-supplied command.

## PR delivery

Use the private checklist_path from madk start. Preserve all IDs, descriptions
and ordering. Only set passes from verified evidence. At handoff use repeatable
--next-step and --known-pitfall for the successor. Preserve remaining and
blockers separately. On takeover use the new assignment's own checklist.

Before PR creation, verify acceptance criteria and tests. Publish test evidence, known limitations, and the Issue reference. Persist the report and stop work. Give the Leader the full checkpoint and stopped
Session. The Leader verifies and releases the lease. PR creation alone leaves
the execution slot occupied. Do not begin Reserved work until safe release.

## Handoff checklist

Before quota exhaustion or interruption:

1. Commit and push a checkpoint (clearly mark WIP if incomplete).
2. Record the branch and full lowercase checkpoint SHA from `git rev-parse HEAD`. Verify the exact pushed commit. Never abbreviate it.
3. List completed work and remaining work.
4. List changed files.
5. List tests run and actual results.
6. List blockers and relevant decisions.
7. Include latest quota observation if available, with source and timestamp.
8. Publish the report to the Issue and Project MADK Repository history.
9. Stop work and report the exact Session and checkpoint. Only the Leader may confirm stoppage and release the lease.

If the GitHub Adapter is installed, prepare a Handoff Report JSON file and run madk github publish-handoff with the Project MADK Repository. The adapter derives your Agent identity from the authenticated GitHub user or App installation plus your private MADK credential, verifies that you are the Worker assigned to this Assignment, checks that from_session_id belongs to your registered Session, verifies the checkpoint commit and branch ancestry, persists the report, and posts it to the Issue. Do not pass another Agent's credential or edit the project Agent Registry. Confirm success before claiming the handoff is complete.

If push fails, do not claim a completed handoff or release the lease as though the code were recoverable.

## Supervised transfer to a different Worker

Ask the Leader to confirm stop and release before taking over. Register your own
new session. Have the trusted operator run `madk github verify-transfer` with
your new assignment and the previous handoff, following docs/GITHUB-ADAPTER.md.
Check that your clean checkout matches the full remote checkpoint. Treat a
failure or an Unknown session as a blocker. A successful check grants no lease.

## Supervised CLI

Follow [the quickstart](../../docs/WORKER-QUICKSTART.md) with an enrolled host operator.
Use the exact workspace returned by `madk start`. Wait for Leader authorization.
Show the operator the diff, full commit, and sanitized evidence before publication.
Only the operator confirms prior stoppage or authorizes publication. Stop after delivery.

## Kit repository delivery

For this kit, follow the [GSD timer and local verification procedure](../../docs/OUTCOME-WORKFLOW.md).
For [DEV](../../docs/CI.zh-CN.md), keep the outcome, tests and docs in one PR.
Run the affected checks and all Packet requirements. Identify platform risks
and request the relevant check. Do not routinely repeat the full suite locally.
Link the PR run once, mark pending CI as pending and report the exact tested SHA.
Keep the structured report, stop and lease rules above. Background CI never
grants permission to start another task. Record rework and stop the foreground
timer at handoff.
