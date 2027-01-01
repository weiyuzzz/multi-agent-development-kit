# MADK Core Protocol v2.0 Draft

## 1. Normative language

- **MUST**: required for protocol conformance.
- **MUST NOT**: prohibited.
- **SHOULD**: recommended unless a documented reason exists.
- **MAY**: optional.

## 2. Identity model

MADK MUST distinguish these identifiers:

- `account_id`: stable identity of a platform account;
- `project_id`: stable identity of a MADK project;
- `agent_id`: that account's configured member identity inside one project;
- `session_id`: one running or resumable agent conversation;
- `assignment_id`: one grant/attempt to execute a task;
- `issue_ref`: repository-qualified GitHub Issue reference, e.g. `owner/backend#105`;
- `lease_id`: one temporary execution right for an assignment.

Usernames, model labels, display names, Issue titles, and branch names MUST NOT be used as primary identifiers.

## 3. Five independent state machines

### 3.1 Global Account

`active → suspending → suspended → removed`

- `active`: eligible for new work, subject to membership and project execution rules.
- `suspending`: no new Active or Reserved work; existing Active work may finish or be handed off.
- `suspended`: all project execution leases have been released.
- `removed`: removed from the active global account registry; historical references remain resolvable.

The authorized administrator initiates account lifecycle changes. Project Leaders release work in their own project. Administrators MUST NOT forcibly release a project's lease.

### 3.2 Project Membership

`enabled | disabled → retiring → removed`

- `enabled`: eligible for assignment.
- `disabled`: no new work until re-enabled by an authorized actor.
- `retiring`: no new Active or Reserved work; Reserved authorizations are revoked; current Active work must finish or hand off.
- `removed`: membership relationship is ended; historical records remain.

The authorized administrator exclusively adds/removes project membership. A Leader may manage project-local operational state and request/mark retirement according to configured permissions, but cannot create or delete the membership relationship.

### 3.3 Session

`created → active ↔ waiting_input → ended`

A Session may be marked `unknown` when its heartbeat/report becomes stale. `unknown` is an observation state, not proof of termination.

- Unknown MUST NOT release an execution lease.
- An ended Session MUST NOT be reactivated; a new Session ID is registered.
- MADK V1 does not remotely wake a Session. If the conversation has ended or is waiting for user input, the user must resume it.
- Duplicate Session detection/enforcement is intentionally out of scope; the user manages that risk.

### 3.4 Assignment

Assignment is one execution attempt for a repository-qualified Issue. GitHub Issue state remains authoritative for the Issue itself.

Typical flow:

`ready → reserved → active → in_review → completed`

Other paths:

- `ready → active` when directly assigned;
- `active → handed_off` after a valid handoff;
- `active → blocked` when a documented dependency prevents progress;
- `in_review → rework_queued → active` for review changes;
- `reserved → cancelled` when the authorization is revoked by retirement/suspension;
- any safely unstarted attempt may be cancelled with an audit event.

A handoff to a different Worker creates a new Assignment ID for the same Issue and links it to the previous attempt. The previous attempt remains in history as `handed_off`.

### 3.5 Execution Lease

`held → released`

A lease is acquired when an assignment becomes Active. It is released only after:

- the Leader confirms the stopped Session and verified pushed checkpoint of a valid handoff; or
- the Leader verifies persisted PR delivery, confirms the exact stopped Session and checkpoint, and explicitly releases; or
- an explicitly authorized cancellation after safe cleanup.

Unknown Session state, inactivity, or a timeout MUST NOT release a lease.

For [legacy owner cancellation](HISTORICAL-CANCELLATION.zh-CN.md), an
authenticated personal owner may retire a superseded, stopped handoff after
explicit cleanup confirmation. A single `lease.released` with reason
`owner_cancelled` terminates the assignment without accepting it or allowing
takeover. The original issuer, Session and handoff remain immutable.

## 4. Worker capacity and account usage

- One Worker has at most one Active Assignment and one Reserved Assignment per project.
- A platform account may have concurrent Active execution leases in different projects.
- A platform account MUST NOT hold two Active Assignments in the same project, even if it has multiple registered Project Agent identities there (for example, a Leader identity and a Worker identity).
- The system does not detect duplicate conversations for a Project Agent; the user manages the number of running Sessions. Per-Worker and per-account-in-project Active limits still apply across those Sessions.
- The Global Registry maintains a derived usage index of held leases across projects. Project repositories remain authoritative for their own lease records.
- Reserved does not acquire an execution lease and does not appear in active usage until it starts.
- The same account's quota is shared across all project memberships.

## 5. Reserved authorization

Reserved means the Leader has pre-authorized the next task. It does not mean the system can wake a Session.

A Worker MAY automatically continue Reserved work only when all conditions hold:

1. the same Session is still actively executing;
2. the current Active task has reached a safe completion/handoff checkpoint;
3. dependencies are satisfied;
4. the Reserved authorization remains valid;
5. the account and project membership are still eligible;
6. the Worker has no other Active Assignment in the same project.

An Active lease held by the same account in a different project does not block this transition.

Only the current Leader may create or reserve an assignment. Only the current
Leader or the assigned Worker may start it. A Reserved task may start while
the Leader is reviewing a PR because it was already authorized. All other
conditions still apply. A project may prohibit this continuation by setting
`policies.outcome_control.allow_reserved_during_review` to `false`.
The Leader MUST NOT issue a new delegation during its serial PR-review phase.

If the Session has ended or is waiting for user input, user action is required to resume it.

## 6. PR lifecycle

- Worker prepares the delivery evidence and runs required tests before creating a PR.
- Creating a PR records its URL. The Assignment remains Active pending verified release. Only confirmed delivery and release move it to `in_review`. See [migration](OUTCOME-WORKFLOW.md#protocol-migration).
- PR creation does not mean the Issue is complete.
- Leader reviews the PR. Merging requires quality gates and the applicable user approvals. MADK requires approval of the exact target version.
- If changes are requested, the work enters a separate Rework Queue.
- Original Worker is preferred, but if it has another Active task, rework waits or is reassigned; it MUST NOT automatically preempt the current Active task.
- A Leader-authored PR requires the user's manual review/approval.

## 7. Handoff requirements

A valid handoff MUST include:

- pushed checkpoint Commit SHA;
- completed work;
- remaining work;
- changed files;
- tests actually run and their results;
- known blockers;
- current branch and repository-qualified Issue reference;
- last known quota observation when available.

A Worker MUST NOT release its lease until the checkpoint is pushed and the report is persisted to the Issue thread and Project MADK Repository history. If pushing is impossible, the Worker reports the blocker and retains the lease until a safe handoff is completed by an authorized recovery process.

### Assignment acceptance and continuation notes

The original Packet remains immutable. Publication derives the
[acceptance checklist](../schemas/acceptance-checklist.schema.json) in
`acceptance_criteria` order, with assignment-local IDs `ac-1`, `ac-2`, …,
verbatim descriptions and every `passes` set to false. Identical descriptions
keep distinct IDs. Workers MAY change only the boolean `passes`. The adapter
MUST compare every supplied checklist with the original Packet at publication
and verified readback. Schema validation alone cannot check that binding.
A new assignment always gets fresh flags, including after a transfer.

Version 1.0 handoff and delivery reports MAY include `acceptance_checklist`.
Handoffs also accept optional `next_steps` and `known_pitfalls` arrays of
nonblank strings alongside `completed`, `remaining` and `blockers`. Old Packets,
reports and retry receipts remain readable. Missing evidence means unknown.
A check mark records a Worker assertion only. Reviewers still verify evidence.
### Start and release checks

After claim and execution approval, before development, the Worker MUST run
the trusted project repository entry's `smoke_command` against a clean copy
of the target default branch. Missing configuration, drift, timeout or failure
blocks start. Report the failed baseline and retry after correction. See
[setup and trust requirements](WORKER-QUICKSTART.md#start-on-device-a).

Before releasing a delivered assignment, the Leader MUST confirm the stopped
Session and reviewed commit. Check all four conditions again at the write.

1. Every reported test passed and the Packet's required commands are covered.
2. The remote branch tip equals the reviewed PR checkpoint.
3. The persisted final report contains the handoff summary, including explicit
   empty `remaining` and `blockers`. A separate transfer is unnecessary.
4. The checklist matches the Packet and all flags are true. Tests and changed
   files are shared evidence for the checklist. Review each claim against the
   diff and test output. The gate cannot prove semantic correctness.

Read-only verification still accepts historical reports. Missing evidence
blocks a new release. Preserve the original receipt and request Leader
reconciliation. Never edit history or infer a pass. In the reference engine,
`handoff` records partial work and retains the lease. `confirm_handoff`
requires Leader confirmation of stoppage and independently verified push.
Unchecked transfer items require explicit remaining work. Reassignment
preserves the original criteria and resets the flags.

## 8. Event envelope

Every state-changing event MUST include:

- `schema_version`;
- stable `event_id`;
- `event_type`;
- `project_id` (or `_global` for global events);
- `aggregate_type` and `aggregate_id`;
- `actor_id`;
- `occurred_at` and `recorded_at`;
- `idempotency_key`;
- `expected_revision` when the write is revision-guarded;
- structured `payload`.

Events are append-only. Current-state snapshots are rebuildable projections, not the event authority.

## 9. Concurrency and external changes

- GitHub changes made by a human are current facts and MUST be observed.
- Leader MUST NOT silently overwrite a human's change.
- Conflicting state changes require re-evaluation; high-risk ownership conflicts pause affected dispatch until reconciled.
- Writes use optimistic concurrency and idempotency keys.
- A non-fast-forward or stale blob SHA is a conflict, not permission to force-push.

## 10. Versioning

All persisted documents and events carry a schema/protocol version. Breaking state-machine or identity changes require a protocol major version and an explicit migration plan.

## Assignment context (optional v1.0 fields)

The Leader MAY include an ordered, duplicate-free list of repository-relative
file paths in `read_first` and a positive integer token ceiling in `context_budget`.
Omission preserves existing packets. Neither field grants write scope.
Before a new publication, the GitHub adapter MUST verify files against one
default-branch commit of the allowed delivery repository. Correct missing files
or permissions before retrying. Recovery of an already recorded publication
uses the original packet. See [Worker startup](WORKER-EXECUTION-PROTOCOL.md).
