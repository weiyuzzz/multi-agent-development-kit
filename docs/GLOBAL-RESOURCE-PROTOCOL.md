# Global Resource Protocol

## 1. Global Registry

The private Global Registry repository is the authority for:

- stable account identity;
- platform and platform account identifier;
- global account lifecycle state;
- quota observations and history;
- global account audit events.

Credentials, passwords, API keys, OAuth refresh tokens, and browser cookies MUST NOT be stored in the Registry or project `.madk/` files.

## 2. Shared quota

Quota belongs to the platform account, not to a project or Session. All projects see the same latest accepted account-level observation, scoped to their own member list.

Every observation includes:

- `account_id`;
- `project_id` and `session_id` that observed it;
- `observed_at` (when the value was actually read);
- `received_at` (when the registry accepted it);
- value and unit;
- source/adapter;
- confidence (`measured`, `reported`, `estimated`, `unknown`).

The latest observation is selected by `observed_at`, not arrival order. Keep all history. If source timestamps are missing or clocks conflict, surface the conflict rather than silently pretending precision.

## 3. Offline synchronization

Workers write quota reports to the Project MADK Repository. When Windows is offline, the reports remain queued in GitHub. When Windows returns, it imports observations idempotently into the Global Registry and refreshes project-scoped snapshots.

The monitoring client must show the last observation time and last successful synchronization time separately.

## 4. Account suspension

The authorized administrator sets the account to `suspending`, which blocks new Active/Reserved work globally and revokes unstarted Reserved authorizations. Each project Leader independently finishes or hands off its Active task. An administrator cannot force-release project execution leases. The account becomes `suspended` only after all project leases are released.

The reference `ProtocolEngine` returns lease snapshots from `start_assignment`,
`get_active_leases_for_account` and `get_leases_for_account`. Query again to
observe a Leader's release. Editing a returned snapshot cannot release a lease
or unblock suspension. The engine trusts its own process and internal state.
Adapters must still verify each authoritative project history before finalizing
suspension. A local `review_required` result grants no authority.

## 5. Global account usage index

The Global Registry maintains a derived index of current account usage across all projects. It is an observation and administrative coordination mechanism, not a cross-project concurrency lock.

Each active usage record SHOULD include:

- `account_id`;
- `project_id`;
- `assignment_id`;
- `lease_id`;
- `agent_id` and `session_id`;
- `acquired_at`;
- `last_project_event_id` or project revision;
- `last_synced_at`.

Rules:

- The same account MAY hold multiple Active leases in different projects.
- A project repository is authoritative for its own lease lifecycle; the Global Registry entry is a rebuildable projection.
- The authorized administrator can inspect all account usage and coordinate account suspension/removal.
- A project Leader cannot inspect other projects' usage details.
- A global suspension blocks new work in every project and remains `suspending` until every project confirms that its leases are released.
- A stale or missing Global Registry projection MUST NOT be treated as proof that a project lease was released. Reconcile against the relevant Project MADK Repository.
