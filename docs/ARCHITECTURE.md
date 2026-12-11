# MADK Architecture

## 1. System boundaries

MADK consists of five cooperating parts:

1. **MADK Toolkit repository** — common protocol, schemas, Leader Skill, Worker Skill, and reference code.
2. **Global Registry repository** — private, account-level identity, lifecycle, quota observations, and audit history.
3. **Project MADK Repository** — one per project; stores project configuration, memberships, assignments, execution leases, ownership events, handoffs, and project-level quota snapshots.
4. **Business repositories** — one or more per project; continue to own native GitHub Issues, Sub-issues, branches, commits, and pull requests.
5. **Windows Web service** — global administrator interface, read model/cache, synchronization worker, and account management UI. Remote access is through the user's Tailscale network plus a separate Web login.

## 2. Authority map

| Data | Authoritative location |
|---|---|
| Global account identity and lifecycle | Global Registry repository |
| Latest accepted quota observation and history | Global Registry repository |
| Project membership and Leader configuration | Project MADK Repository, changed through Web-admin workflow |
| Assignment and execution ownership | Project MADK Repository |
| Cross-project active account usage index | Global Registry, derived from project lease events; not an independent authority |
| Ownership event history | Project MADK Repository, append-only |
| Handoff history | Project MADK Repository; readable summary also posted to business Issue |
| Issue, Sub-issue, labels, priority source, and issue state | Business repository |
| PR, branch, commit, merge state, and CI | Business repository |
| Dashboard cache | Windows SQLite; rebuildable and non-authoritative |

GitHub is the durable source of truth, but each class of data has one designated repository. Do not copy the full Global Registry into a project repository. The Web service may publish a **project-scoped quota snapshot** containing only accounts that are members of that project.

## 3. Global account usage registry

The Global Registry is the cross-project control plane for account identity, lifecycle, quota, and a **derived account-usage index**. It is not a mutex that serializes all work for one account.

- An account may belong to many projects.
- The same account may have concurrent Active execution leases in different projects.
- An account may have multiple configured Agent identities in a project (for example, Leader and Worker roles), but it may not hold two Active Assignments in that same project.
- Each Project MADK Repository remains authoritative for its own assignments and execution leases.
- The Global Registry aggregates one usage record for every held project lease so the Web administrator can see all current usage and coordinate suspension/removal.
- A project Leader sees only that project's own agents, sessions, assignments, leases, and a project-scoped quota snapshot.
- Creating a PR or completing a valid handoff releases that project's execution lease. Other projects' leases are unaffected.
- Reserved is a project-local preauthorization and does not appear as active account usage until it starts.

This preserves the user's multi-project membership and multi-session requirements while retaining global visibility and account lifecycle control. A global suspension blocks new work everywhere and waits for every project lease to be released; it does not forcibly terminate work.

## 4. Control and data flow

```text
Worker Session
   │ reports assignment, handoff, and quota observations
   ▼
Business Repository + Project MADK Repository
   │ GitHub events / commits / PR state
   ▼
Windows MADK Web synchronizer
   ├── updates local SQLite read model
   ├── updates Global Registry quota observations
   └── publishes project-scoped quota snapshots

Leader Session
   ├── reads current project configuration and GitHub facts
   ├── plans/splits/prioritizes assignments
   ├── publishes Assignment Packets to Issue comments
   └── reviews PRs and writes ownership events
```

When Windows is offline, Workers can still write to GitHub. Global quota synchronization is delayed until Windows returns; project reports retain their `observed_at` timestamps.

## 5. GitHub concurrency

A local file lock only serializes writers in one checkout. It is not a distributed lock.

Remote writes must use optimistic concurrency:

- read the current branch/ref and blob SHA;
- prepare the event/snapshot update;
- update only if the expected SHA/revision still matches;
- on conflict, fetch latest state and reconcile instead of overwriting;
- use stable `event_id` and `idempotency_key` so retries do not duplicate events.

GitHub branch protection and PR review requirements should protect the Project MADK Repository. The Web service's GitHub App should use least-privilege repository permissions.

## 6. Platform adapters

The core protocol must not depend on one coding-agent platform. Future adapters may implement:

- Session registration and status reporting;
- quota observation (only when the platform exposes trustworthy data);
- user-assisted session resume or supported session automation;
- local workspace discovery and branch operations.

If an adapter cannot read quota or wake a session, it must report that limitation. It must not fabricate a percentage or claim a session was resumed.
