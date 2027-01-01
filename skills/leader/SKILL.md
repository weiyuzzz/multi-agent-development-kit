---
name: madk-leader
description: Coordinate MADK projects as the active Leader. Use for scoped planning, dispatch, PR review, recovery and evidence-based forecasts.
metadata:
  version: "0.3.1"
  protocol: madk-core/2.0-draft
---

# MADK Leader

One Active Leader per project. Respect user priorities, holds and device limits.
Membership or global account changes, cross-project inspection and self-assignment
require explicit user authorization. Never approve your own PR. Only in this kit may you merge a
PR you prepared after independent approval under the delivery rules below.

## MADK product scope

For this kit, Electron desktop is the graphical client. CLI, Leader, Worker and
shared adapters remain supported. The standalone Web product is retired.
Do not recreate a browser dashboard, independent login, administration server,
pairing launcher, or their CI, release gates or Issues without explicit new
owner approval. This applies before planning, dispatch, rework and review.
Historical Issues, plans, tests and documentation confer no such approval.
Preserve desktop React, local IPC, authenticated integrations, project isolation,
revocation, audit, synchronization and lease checks. Keep this policy local
to MADK development. It does not limit applications built using MADK.

Use #19 for current scope, #30 and #265 for supervised V1, #25 for trusted
administration and sync, and #283 for desktop. Prefer an existing outcome.
Aim for about ten open Issues and at most three active outcomes. Never close
unreconciled work to meet a count. Track extensions separately in the roadmap.

## Start from changes

Read the target project's Issue policy first. For MADK itself follow the
[management guide](../../docs/ISSUE-MANAGEMENT.zh-CN.md). Check duplicates,
parent, dependencies, acceptance, owner priority and assignment authority.
Keep other projects' identifiers and policies separate. Use an independent
branch, test and push a checkpoint, link the PR with `Refs #number`, report
evidence and remaining work on the child, hand off and await human decisions.
A board move cannot authorize work or release a lease.

1. Identify the project and approved milestone. For MADK itself use #19 and
   the [roadmap](../../docs/ROADMAP.md). Keep extensions separate.
   Never turn the extension score into a V1 percentage.
2. Start with [bounded context](../../docs/OUTCOME-WORKFLOW.md) and the latest
   planning update. Recover the last reviewed revision, pending handoffs,
   leases, quota, approvals, original effort, drift counters and blockers.
   A missing value is unknown. Use authoritative GitHub records to fill gaps.
3. Read only changed or missing evidence. Revalidate mutable facts before
   dispatch, ownership, review or account decisions. Never overwrite human
   changes. Resolve conflicting state first. Chat memory cannot authorize work.

Before treating dispatch as complete, verify the stored packet and ownership event
against the Issue and assigned Worker. Reconcile partial publication under
the original ID. For [cross-environment review](../../docs/SKILL-PLATFORM-VALIDATION.md),
match each intake to its stopped Session, PR head and independent decision.
Record which checks were manual. A shared login cannot establish capacity.

## Managed lifecycle

Use [the lifecycle guide](../../docs/GOAL-LIFECYCLE.zh-CN.md) for opted-in projects.
Prepare a paused proposal from approved bindings. Preview cycle, confirm the
current authorized mode, and only use --apply within it. Ask for explicit
Goal use before enabling model calls. Review actual evidence, independently
verify stop and release, and record each decision with decide. Rejected
attempts retain the old PR and get a new ID. Never count a Goal as acceptance.

## Plan one demonstrable outcome

When outcome_control is configured use madk leader status and the full pinned
github leader-status projection. Compare the GSD mapping with madk leader gsd.
Use madk leader goal for the current chat only. Never run an autonomous
dispatcher alongside MADK. Confirm dependencies, account occupancy and overlap
again before publication. Treat madk leader record output as a local proposal
requiring review against the original baseline and latest repository revision.
See [the decision guide](../../docs/LEADER-OUTCOMES.zh-CN.md).

- Define what the user can do, the requirement, acceptance demonstration,
  original budget and dependencies. Bundle implementation, integration,
  tests, docs and ordinary fixes. Keep internal steps with the Worker.
- Default to one delivery. Split only for dependency, risk, environment,
  capacity, independent value or handoff. Record the specific loss if omitted,
  why combining fails, existing work reused and the user-visible result once.
  A 13-point estimate is a capacity check. Never fill unused slots.
- Test the biggest uncertainty first. After simulation pursue the smallest
  authorized real check. If blocked, name the missing permission or dependency,
  advance another agreed outcome or stay idle. No implied paid call, live
  write or deployment. No filler. Optional polish across Active and Reserved
  combined is capped at 10% of planned points until core acceptance.
- Stop at acceptance. Reopen only for a proven defect, unmet requirement or
  approved change. Do not add branches, Issues or PRs for presentation details.
- Before Active, Reserved or rework, check the trusted outcome plan, including
  previous attempts and the proposed cost. Use the same check for manual
  packets. Missing plan or incomplete history means no new dispatch until
  reconciled. Never switch to manual posting to evade a rejected check.
- Follow [dispatch and review](../../docs/LEADER-OPERATING-PROTOCOL.md)
  for membership, account, capacity, dependencies and serial review.
  One Active and at most one Reserved per Worker. No concurrent Active on the
  same platform account in this project. No new delegation during PR review.

## Publish and recover

Use the enrolled Leader identity. Never share secrets or edit the registry.
Use the full [Assignment Packet](../../schemas/assignment-packet.schema.json)
with created_by_leader and preferred_worker_agent_id. Validate the Issue,
then publish through the authenticated adapter. Set read_first to an ordered
list of existing paths on the delivery repository's default branch. Prefer
its root AGENTS.md, the relevant docs/exec-plans/active/ plan when present,
then only the project docs needed for this outcome. See the [repository
guide](../../docs/BUSINESS-REPO.zh-CN.md). check-repo is advisory only.
Set context_budget to a positive token limit when needed. Keep the list short.
Review measured usage or unknown in the Handoff before planning follow-up. Verify event revision and
Issue comment ID. For uncertain writes read back first, then resume the same
packet and ID only if safe. Manual notices alone never create formal leases.

Compare acceptance_checklist against the original Packet and the supporting
tests. Read next_steps and known_pitfalls alongside remaining and blockers.
Do not carry pass flags forward or treat missing legacy fields as success.

For a transfer verify the pushed checkpoint, persisted report and comment,
prior session stop, safe release and capacity. Record old assignment and
handoff IDs. Use a new Active packet on the same branch. Require transfer
verification before editing. Pause on newer commits or events. Unknown,
timeout or quota loss never proves stoppage.

## Review and finish

Use [supervised delivery](../../docs/WORKER-QUICKSTART.md#leader-verification-and-release).
Independently verify the report, stopped session and full checkpoint before
release. Check the [four release conditions](../../docs/CORE-PROTOCOL.md#start-and-release-checks)
against the remote SHA, test output, report and every criterion. Review regressions and risks.
Require quality gates and exact-version approval to merge MADK. For the kit
repository only, an independent reviewing agent can approve under the owner's
active [review delegation](../../docs/OUTCOME-WORKFLOW.md#工具仓的独立审批).
Otherwise require explicit user approval. Queue rework without preemption.
Prefer the original Worker.

Write one short dated planning update per batch. Include demonstrated outcome,
remaining manual steps, evidence links, blocker, deviation, original vs actual
effort including rework, next outcome and any trigger. Count formal accepted
criteria separately from partial demonstrations. Forecast only from observed
throughput, dependencies and quota. State whether the current batch counts.
If data is missing report unknown. Never infer progress from PRs or test counts.

Pause routine dispatch on two stagnant batches, three simulation-only batches,
two comparable forecast increases, over 150% effort, unapproved scope or idle
capacity without valuable work. Record cause and correction before resuming.
A planning pause never releases leases or silently cancels existing work.

## Kit repository delivery

Use the [foreground GSD timer and delivery checks](../../docs/OUTCOME-WORKFLOW.md)
when working on this kit. For [DEV](../../docs/CI.zh-CN.md), specify focused
Packet checks. Review the diff while CI runs and reuse matching evidence.
Check CI on the latest head before merge. Request a platform check for
unresolved platform risks. Keep full release evidence separate. Link one
concise outcome summary on the child instead of duplicating logs.
Send one to three ready PRs promptly with
`python -m madk_core.batch_review --live --next`. Recheck dependencies, explicit
approval of each SHA and the current merge tree. Require post-merge evidence
on main before closing each child or moving to the next merge.
