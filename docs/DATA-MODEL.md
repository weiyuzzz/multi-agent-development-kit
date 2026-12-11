# MADK Data Model

## Core entities

| Entity | Stable key | Scope | Purpose |
|---|---|---|---|
| Account | `account_id` | Global | Platform account identity and lifecycle |
| Project | `project_id` | Global registry of projects | MADK project identity |
| Repository | `repository_id` / `owner/name` | Project | Business or management repository |
| ProjectAgent | `(project_id, agent_id)` | Project | Account membership and local model/capability config |
| Session | `session_id` | Project | One actual agent conversation |
| Assignment | `assignment_id` | Project | One execution attempt for one Issue |
| ExecutionLease | `lease_id` | Project | Temporary right to execute an assignment; aggregated into the Global Registry usage index |
| OwnershipEvent | `event_id` | Project/global | Append-only state transition history |
| QuotaObservation | `observation_id` | Global account | Point-in-time quota measurement/report |
| AccountUsageEntry | `(account_id, project_id, lease_id)` | Global Registry projection | Cross-project view of currently held project execution leases |
| HandoffReport | `handoff_id` | Project | Recoverable progress checkpoint |
| ReworkItem | `rework_id` | Project | PR change request awaiting execution |

## Assignment versus Issue

A GitHub Issue is the work item and remains authoritative in its Business Repository. An Assignment is a specific execution attempt. A handoff or reassignment creates a new Assignment ID for the same `issue_ref`; it does not erase the previous attempt.

## Event envelope

See `schemas/event.schema.json`. Events are append-only and carry an idempotency key and expected revision. Snapshots are rebuildable projections.

## Account usage index

The Global Registry stores a rebuildable projection of active leases across projects. Project repositories remain authoritative for their own leases. Multiple active entries for one account are valid when they belong to different projects. Within one project, the account may hold at most one Active Assignment even if multiple Agent identities or Sessions are registered.

## Quota observations

`observed_at` is the source observation time. `received_at` is the Registry ingestion time. Latest value selection uses `observed_at`; ingestion order is not a substitute.

## Project configuration

A Project MADK Repository contains `.madk/project.yml`, `.madk/agents.yml`, `.madk/events/`, `.madk/snapshots/`, `.madk/assignments/`, and `.madk/handoffs/`. The Python bootstrap currently emits JSON files to avoid making YAML a mandatory dependency; YAML support is optional.
