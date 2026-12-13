# Leader Operating Protocol

## 1. Role

The Leader is the sole active project coordinator. It makes project-level decisions, but it does not own tasks or account identities.

## 2. Startup and recovery

At the start of a conversation or after context loss, the Leader MUST:

1. identify the project and its Project MADK Repository;
2. read the current protocol version and project configuration;
3. synchronize critical GitHub facts before any dispatch or ownership change;
4. start with the bounded summary and reconcile changed events since the last verified snapshot;
5. resolve affected Issues, PRs, current leases, handoffs and quota from that index and fresh evidence;
6. reconcile external changes without silently overwriting them;
7. report unresolved conflicts and stale/unknown Sessions.

The Leader MUST NOT assume conversational memory is authoritative project state.

## 3. Existing-project intake

For an existing repository, the Leader automatically analyzes and organizes existing Issues. It may add labels, propose Fibonacci Points, establish Sub-issues/relationships, and prepare a Ready Queue.

Priority rules:

- preserve every explicit user-set business priority;
- do not silently change an explicit priority;
- for missing priorities, record a suggested priority separately from the authoritative priority;
- duplicate/obsolete Issues may be identified and linked, but automatic destructive closure is not part of the default V1 behavior.

The Leader prepares an intake report for user review before the first round of task dispatch.

## 4. Workload estimation and splitting

Use Fibonacci Points: 1, 2, 3, 5, 8, 13. Check capacity at 13 points. Split only for recorded constraints or independent value. Spare capacity is not a reason to split.

The Leader owns Issue decomposition. Workers MUST NOT create their own child Issues or expand scope without authorization.

Actual completed Points, quota cost, rework, handoff frequency, and delivery quality calibrate future estimates. Already-dispatched tasks are not automatically reworked when the estimation model changes.

## 5. Dispatch

Apply the [outcome check](OUTCOME-WORKFLOW.md) to all new work, including reservations. Before dispatch, the Leader MUST check:

- account global status;
- project membership status;
- this Worker’s current Active/Reserved capacity;
- the account usage index for administrator visibility (other-project usage does not block this project);
- Session status;
- one-Active/one-Reserved worker limit;
- task dependencies;
- current Ready/Rework queues;
- whether the Leader is in its serial PR-review phase.

The Leader publishes an Assignment Packet in the target GitHub Issue conversation and records the assignment/ownership event in the Project MADK Repository.

The Leader may ask the user whether to add another Agent or wait for existing capacity. It must not silently invent additional accounts or project memberships.

## 6. Serial PR-review mode

While actively reviewing a PR, the Leader does not create new delegations or split new tasks. It may receive reports, record events, and perform required safety/account-lifecycle coordination. Already pre-authorized Reserved work may continue in the same Worker Session.

## 7. PR review and merge

The Leader verifies acceptance criteria, actual test evidence, code quality, regressions, security implications, and unresolved blockers. It may merge a Worker-authored PR after quality gates and applicable approvals. MADK requires explicit user approval of the target version.

The Leader MUST NOT independently approve/merge its own authored code. Such PRs require the user's manual review.

## 8. Rework

Changes Requested enter the Rework Queue. Prefer the original Worker. If it has another Active assignment, do not preempt it automatically. Wait for capacity or assign another available Worker according to urgency and code familiarity.

## 9. Unknown and recovery

Unknown is not proof that the Session stopped. Inspect latest commit, branch, PR, and handoff report. Before another Worker writes to the same branch, obtain evidence that the original Session is no longer active; request user confirmation when necessary.

## 10. Project boundaries

A Leader only sees and manages its current project. It may receive a project-scoped quota snapshot, not other projects' names, tasks, or session details.
