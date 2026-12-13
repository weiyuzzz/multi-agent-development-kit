# Monitoring v1 · offline read contract (#56)

From the repository root with Python 3.11+ and the repository dev dependencies:

~~~sh
python -m pytest -q tests/monitoring
cd src
python -m madk_core.monitoring
~~~

The [synthetic input and calls](../../src/madk_core/monitoring/__main__.py)
print five independent [JSON Schema 2020-12 responses](../../schemas/monitoring/response.schema.json)
in an array. Each element is a response. No network, credentials, clock or storage required.

## Query

~~~python
from madk_core.monitoring import query
from madk_core.monitoring.__main__ import NOW, SNAPSHOT

result = query(
    SNAPSHOT, "demo", "sessions", detail_id="session-1", as_of=NOW, authorized_projects={"demo"}
)
~~~

Proposed GET paths under `/projects/{project_id}` mirror the drill-down in
PR #50. They describe a future adapter. No HTTP routes or commands are installed.

| Suffix | resource | data |
| --- | --- | --- |
| /summary | summary | Unique counts of workers, assignments and sessions, including history |
| /agents | workers | Worker array |
| /assignments | assignments | Array of execution attempts |
| /assignments/{assignment_id} | assignments | One attempt by detail_id |
| /sessions | sessions | Session array |
| /sessions/{session_id} | sessions | One session by detail_id |

Every success includes schema_version "1.0", project_id, resource, as_of and data.
An existing project with no rows returns zero counts or empty arrays. Lists sort
by ID. The caller supplies a trusted set or frozenset of authorized project IDs
on every call. A UI filter cannot grant access. Production authentication,
scope derivation, GitHub synchronization and device integration remain future
work (#25, #26, #27, #28). Use only public synthetic identifiers in fixtures.
The allowlist discards extra columns including credentials, paths and logs.
It cannot recognize secrets deliberately substituted for well-formed IDs.

## Snapshot and fields

Input is a JSON object with projects, workers, assignments and sessions arrays.
Each project row needs only project_id. Other arrays use the output fields
below except derived freshness. Omitted arrays are empty. Only rows explicitly
tagged with the requested project_id participate. IDs start with an ASCII
alphanumeric and allow letters, digits, dots, underscores and hyphens up to
128 characters. All links are project-local and may refer to rows outside
a partial snapshot. No implicit joins or ownership changes occur.

* Workers use agent_id, membership (protocol MembershipStatus), optional current
  assignment_id (default null), availability (online, offline or unknown) and
  quota_remaining_percent (integer 0–100 from a supplied observation, omitted
  means unknown). Zero remains zero.
* Assignments use assignment_id, agent_id, issue_ref (owner/repo#number),
  optional session_id (default null), protocol AssignmentStatus as status and
  optional lease_status (held, release_requested, released or unknown by default).
  A reserved attempt grants no execution rights.
* Sessions use session_id, agent_id, optional assignment_id (default null),
  last reported SessionStatus as status and independent control_status
  (unknown by default, running, pause_requested or stopped). Only an explicit
  stop receipt supplies stopped. Neither a receipt nor silence releases a lease.
* Non-Host workers and sessions accept optional heartbeat_at. Times use UTC ISO 8601
  with seconds, optional 1–6 fractional digits and Z. At as_of, an age of
  five minutes or more yields stale, a newer observation fresh and null or
  missing heartbeat unknown. This illustrative threshold affects display only.
  Worker availability defaults to unknown and requires fresh evidence.
  Display stale session liveness as unknown while retaining its reported status.

For example the demo reports stale freshness and pause_requested for session-1,
with held on attempt-1. Its summary is

~~~json
{"schema_version":"1.0","project_id":"demo","as_of":"2026-01-01T12:00:00Z","resource":"summary","data":{"workers":1,"assignments":1,"sessions":1}}
~~~

## Errors

Errors contain only version and code, e.g. `{"schema_version":"1.0","error":"forbidden"}`.

| Code | Suggested HTTP | Meaning |
| --- | --- | --- |
| forbidden | 403 | Missing, malformed, empty or insufficient scope, checked before lookup |
| invalid_request | 400 | Invalid resource, detail selector or as_of |
| not_found | 404 | Authorized project absent or detail absent within it |
| conflict | 409 | Same project and resource ID with different projected fields in a queried table |
| invalid_snapshot | 422 | Invalid selected fields, future heartbeat or malformed table |

Identical projected duplicates count once. Conflicts fail the entire queried
table without choosing a winner. Refresh from authoritative facts before retrying.

## Local Worker Host snapshots (#61)

Attach the latest synthetic Host status object under `host` on a worker row.
Supply membership, project_id and agent_id from an independent fixture as in
[check_host_demo.py](check_host_demo.py). Host project and worker must match
project_id and agent_id exactly within the selected scope. Replace the cached
observation on refresh. Competing versions can cause a conflict.

Host timing overrides outer heartbeat and availability. Each read computes
as_of minus heartbeat_at, never time since collection. Unix seconds become
UTC ISO timestamps with microsecond precision in heartbeat_at and
host.observed_at. Age strictly greater than host.stale_after_seconds is stale.
For a ten-second deadline, age 10 is fresh and 11 is stale even when
host.online_status still reports online. Display top-level availability
for current liveness. Refreshing observed_at alone cannot revive a heartbeat.

Missing, non-finite or non-positive durations, invalid or pre-epoch timestamps
and observations outside [heartbeat_at, as_of] yield unknown freshness.
Unrepresentable values become null. Only Host schema_version 2 supplies trusted timing. Version 1, missing
versions and unrecognized versions yield unknown freshness without a fallback. Source unknown stays unknown. Explicit stopped remains
visible and maps to offline regardless of age.

* accepting controls intake. stop_requested records intent. execution_state
  describes local execution independently of both.
* current and reserved are nullable pairs of Host task_id and run_id.
  The project and task_id identify a simulated assignment. Its run_id
  is stable across restarts and can exist even for reserved work. Neither supplies
  a GitHub Issue, assignment_id, session_id, authorization or lease transition.
  Only independently supplied MADK links are displayed. Branches, workspaces,
  history, logs and credentials are omitted.

The Host, intake bridge and read model use the same [time policy](../../src/madk_core/heartbeat.py).
Both Unix timestamps are normalized to UTC microseconds before comparison.
This avoids treating a 0.1-second interval as 0.100000143 seconds at a modern
Unix epoch. Sub-microsecond differences are outside the display precision.
An observation before its heartbeat cannot establish liveness.

| Cached Host v2 sample | Query age | Worker availability | Freshness |
| --- | --- | --- | --- |
| online, default deadline | 10 s | online | fresh |
| same sample | 10.000001 s | unknown | stale |
| online, 0.1 s deadline | 0.1 s | online | fresh |
| same sample | 0.100001 s | unknown | stale |
| online, missing deadline | any | unknown | unknown |
| stopped, recent valid heartbeat | 0 s | offline | fresh |

The nested Host fields describe the last collection. A cached
`execution_state=running` can coexist with current `availability=unknown`.
A fresh poll only affects Web readers once the collector replaces their
snapshot. Host timing never changes the separate non-Host five-minute rule.

Run from the repository root with development dependencies installed.

~~~sh
python examples/worker-host/demo.py --heartbeat-samples | python docs/monitoring/check_host_demo.py
python -m pytest -q tests/test_worker_host.py tests/monitoring tests/web_read_api tests/intake_bridge
~~~

The checker validates the six #52 samples and cached ages 10, 11, 299
and 300 seconds. Tests also pass the samples through authorized ReadAPI
queries and the #56 response schema. Loopback HTTP tests supply a synthetic
Host row to both `/v1/projects/alpha/workers` and its `agents` alias. They use
a controlled clock, including a 2.5-second custom deadline. No live Worker,
collector, deployment or lease update is involved.
