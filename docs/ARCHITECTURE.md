# MADK Architecture

For the current local React workbench and its data flows, see the [illustrated guide in Chinese](ARCHITECTURE.zh-CN.md). The deployment design below includes longer-term goals.

## 1. System boundaries

MADK consists of five cooperating parts:

1. **MADK Toolkit repository** — common protocol, schemas, Leader Skill, Worker Skill, reference code, and GitHub REST adapter.
2. **Global Registry repository** — private, account-level identity, lifecycle, quota observations, and audit history.
3. **Project MADK Repository** — one per project; stores project configuration, memberships, assignments, execution leases, ownership events, handoffs, and project-level quota snapshots.
4. **Business repositories** — one or more per project; continue to own native GitHub Issues, Sub-issues, branches, commits, and pull requests.
5. **Windows Web service** — future global administrator interface, read model/cache, synchronization worker, and account management UI. Remote access is through the user's Tailscale network plus a separate Web login.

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
| Dashboard cache | Future Windows SQLite cache; rebuildable and non-authoritative |

GitHub is the durable source of truth, but each class of data has one designated repository. Do not copy the full Global Registry into a project repository. The Web service may publish a **project-scoped quota snapshot** containing only accounts that are members of that project.

For project knowledge, execution plans and read-only layout checks, see the
[business repository guide](BUSINESS-REPO.zh-CN.md).

## 3. Global account usage registry

The Global Registry is the cross-project control plane for account identity, lifecycle, quota, and a **derived account-usage index**. It is not a mutex that serializes all work for one account.

- An account may belong to many projects.
- The same account may have concurrent Active execution leases in different projects.
- An account may have multiple configured Agent identities in a project (for example, Leader and Worker roles), but it may not hold two Active Assignments in that same project.
- Each Project MADK Repository remains authoritative for its own assignments and execution leases.
- The Global Registry aggregates one usage record for every held project lease so the Web administrator can see all current usage and coordinate suspension/removal.
- A project Leader sees only that project's own agents, sessions, assignments, leases, and a project-scoped quota snapshot.
- Leader-confirmed delivery or a valid handoff releases that project's execution lease. Other projects' leases are unaffected.
- Reserved is a project-local preauthorization and does not appear in active account usage until it starts.

This preserves multi-project membership and multi-session requirements while retaining global visibility and account lifecycle control. A global suspension blocks new work everywhere and waits for every project lease to be released; it does not forcibly terminate work.

## 4. Control and data flow

~~~text
Worker Session
   │ reports assignment, handoff, and quota observations
   ▼
Business Repository + Project MADK Repository
   │ GitHub Issues, comments, commits, and ownership events
   ▼
GitHub REST Adapter
   ├── validates project repository allowlist
   ├── reads Issues and comments
   ├── appends Ownership Events with blob-SHA concurrency checks
   └── publishes Assignment Packets and Handoff Reports

Future Windows MADK Web synchronizer
   ├── updates local SQLite read model
   ├── updates Global Registry quota observations
   └── publishes project-scoped quota snapshots

Leader Session
   ├── reads current project configuration and GitHub facts
   ├── plans/splits/prioritizes assignments
   ├── publishes Assignment Packets to Issue comments
   └── reviews PRs and writes ownership events
~~~

When Windows is offline, Workers can still write to GitHub. Global quota synchronization is delayed until Windows returns; project reports retain their observed_at timestamps.

## 5. GitHub concurrency

A local file lock only serializes writers in one checkout. It is not a distributed lock.

The GitHub Adapter uses versioned partitioned event storage:

- `.madk/events/manifest.json` lists the ordered partitions and active partition.
- `.madk/events/partitions/{partition_id}.json` stores bounded event batches (256 KB by default).
- Only the final partition is open. Earlier partitions are sealed and immutable.
- Each append checks global event IDs/idempotency keys, records the current global revision, and updates the active partition using its observed blob SHA.
- When the next event would exceed the partition limit, the adapter seals the active partition using SHA compare-and-swap, creates the next partition, then advances the manifest. A stale writer holding the old partition SHA cannot append after it is sealed.
- A 409/422 conflict causes a fresh read and bounded retry; no force-push or silent overwrite is used.
- `read_events()` reconstructs the complete ordered history from the manifest and validates contiguous partition revision ranges.

Existing `.madk/events/events.jsonl` histories are read as v1 until migration. The first append automatically migrates the file; operators can also run `madk github migrate-events`. Migration writes source-hash-named partitions first, verifies the legacy blob SHA has not changed, then publishes the manifest. The original JSONL file is retained read-only as a migration backup. If an older adapter changes it after migration, new writes fail closed for manual reconciliation rather than silently dropping events.

Snapshots under `.madk/events/snapshots/` are immutable rebuildable projections tagged with `through_revision` and `last_event_id`. They are not event authority, do not truncate partitions, and can be regenerated by replaying the event history. The manifest itself is guarded at 900 KB; this leaves room for many thousands of bounded partitions before a hierarchical manifest would be needed.

Assignment/Handoff publication is ordered but not a GitHub transaction:

1. Append the Ownership Event. This is the authoritative audit record for the lifecycle transition.
2. Create the immutable JSON artifact. This is the canonical complete Assignment Packet or Handoff Report payload.
3. Publish the Issue comment. This is a human-facing, repairable projection, not an authority.

A retry reuses the event idempotency key and immutable artifact path/content, then checks the stable comment marker. The adapter compares parsed JSON semantically (not raw Markdown formatting), posts only when no matching marker exists, and re-reads comments after POST. Duplicate equivalent markers are returned with a deterministic lowest-ID reference and duplicate IDs; conflicting or malformed payloads fail closed.

The read-only reconciliation method and CLI compare Ownership Events, immutable artifacts, and every matching Issue marker. The operation reports missing artifacts/comments, equivalent duplicates, and conflicting payloads without deleting or rewriting any comment. Reads of Assignment/Handoff artifacts also verify the authoritative event and reject duplicate or conflicting marker comments.

The MVP deliberately does not add a serialized publisher or GitHub App queue. GitHub's Issue-comment POST endpoint has no idempotency key or conditional-create primitive, and a local process lock cannot coordinate separate Agents/hosts. A postflight scan catches a publisher that has already raced; if another POST lands after that scan, a later read or reconciliation catches it. Exactly-once comments are therefore not guaranteed. Strict serialization would require a hosted single-writer/queue service and is deferred rather than simulated with a misleading local lock.

GitHub branch protection and PR review requirements should protect the Project MADK Repository. A future GitHub App should use least-privilege repository permissions.

## 6. Platform adapters

The core protocol must not depend on one coding-agent platform. Future platform adapters may implement:

- Session registration and status reporting;
- quota observation (only when the platform exposes trustworthy data);
- user-assisted session resume or supported session automation;
- local workspace discovery and branch operations.

If an adapter cannot read quota or wake a session, it must report that limitation. It must not fabricate a percentage or claim a session was resumed.

## 7. Current GitHub Adapter boundary

The first GitHub Adapter is a manual REST client in the MADK Toolkit. It reads Project MADK configuration and the project-scoped Agent Registry, enforces the configured Business Repository allowlist, authenticates the GitHub user or App installation plus a unique per-Agent MADK credential, registers Sessions, enforces Leader-only Assignment publication and assigned-Worker Handoff publication, and records Ownership Events.

The [permission matrix](GITHUB-APP-PERMISSIONS.md) distinguishes the manual CLI, which uses one user token with combined permissions, from the [in-process broker](token-broker/README.md). The broker narrows separate project and business tokens by repository ID and operation. The trusted server retains signing keys and installation tokens. Live installation validation and deployment remain pending.

The manual CLI uses a user-bound GitHub token and a per-Agent secret. Installation identity requires the trusted broker client and the per-Agent secret. The adapter rejects standalone installation IDs. The raw Agent secret is never stored in GitHub; only its SHA-256 digest is kept in the Web/admin-owned Agent Registry (`.madk/agents.yml`, `.madk/agents.yaml` or `.madk/agents.json`). A shared GitHub user can map to multiple Agent records because each Agent has a distinct secret. `--actor-id` is only a checked assertion, not an identity source. For user-bound tokens it binds the Agent to the immutable GitHub user ID; for installation tokens it binds to the App installation ID. The adapter does not manage token installation/rotation, webhook delivery, Web authentication, or repository provisioning. MADK role checks apply through the adapter; direct GitHub API writes by a holder of a broad write token remain outside this client-side authorization boundary. Handoff checkpoint existence and branch ancestry are verified before accepting a report.

The Agent Registry's account_id must refer to an account known to the Global Registry. The current adapter enforces the project-local Agent status; until the Web synchronizer is deployed, global account suspension must be propagated by the administrator by disabling that Agent in each affected project's registry. The adapter does not read or expose other projects' Global Registry data. The Agent Registry account_id must refer to an account known to the Global Registry. The current adapter enforces project-local Agent status. Until the Web synchronizer is deployed, an administrator must propagate global account suspension by disabling that Agent in each affected project's registry. The adapter does not read or expose other projects' private management data. The Global Registry and Web service remain separate future components. Project Leaders must never be given another project's private management data.
