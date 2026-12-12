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

result = query(SNAPSHOT, "demo", "sessions", detail_id="session-1",
               as_of=NOW, authorized_projects={"demo"})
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
* Workers and sessions accept optional heartbeat_at. Times use UTC ISO 8601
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
