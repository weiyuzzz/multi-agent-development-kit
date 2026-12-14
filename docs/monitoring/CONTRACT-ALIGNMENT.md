# Monitoring contract alignment (#56 / #27 / #176)

One read contract, three layers. This page records how they line up so
future changes update all three together.

| Layer | Entry | Data source | Contract |
| --- | --- | --- | --- |
| Offline conversion (#56) | `madk_core.monitoring.query` | Caller-supplied snapshot dict | `schemas/monitoring/response.schema.json` |
| Loopback HTTP read API (#27) | `GET /v1/projects/{project_id}/{resource}` | Host-provided snapshot | Same monitoring response schema, no new format |
| Dashboard snapshot (#176) | `madk_core.overview` / web_read_api dashboard | Real madk-cloud-leader state, read-only GET | React reads a [combined projection](../overview/README.md) at `GET /v1/workbench` with a distinct terminal grant |

## Shared surface (pinned by tests)

- Resources: `summary`, `workers`, `assignments`, `sessions`
  (`agents` is an HTTP-layer alias for `workers`).
- Success envelope: `schema_version` ("1.0"), `project_id`, `as_of`
  (UTC ISO 8601), `resource`, `data`.
- Error envelope: `schema_version` plus `error`, one of `forbidden`,
  `invalid_request`, `not_found`, `conflict`, `invalid_snapshot`.
  The HTTP layer collapses authorization failures to 403 `forbidden`.
- ID fields: `project_id`, `agent_id`, `assignment_id`, `session_id`.
- Empty project: zero counts / empty arrays, never an error.
- Whitelist output: no credentials, tokens, real paths or raw logs.
- Missing quota is `unknown`; stale heartbeat, pause request and actual
  stop are reported separately and never imply lease release.

`tests/monitoring/test_contract_alignment.py` pins the envelope, error
codes, empty states, schema coverage and ID field names. Changing any
of them requires updating the schema, this page and the web layers in
the same PR.

## Boundaries

No HTTP service is started by the monitoring package itself; the
loopback API (#27) is a local demo adapter, and the dashboard (#176)
is a static snapshot. Production authentication, real-time sync and
write operations remain out of scope until the identity decision in
`docs/web-access/ADR-001-independent-login.md` is implemented.
