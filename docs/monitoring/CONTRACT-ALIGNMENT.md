# Monitoring contract alignment

`madk_core.monitoring.query` converts a caller-supplied snapshot.
`madk_core.read_access.ReadAPI` authorizes each in-process request against a
bounded session and project grant. `madk_core.overview.project_data` rejects
partial results. See [request](../../schemas/monitoring/request.schema.json)
and [response](../../schemas/monitoring/response.schema.json).

## Shared surface (pinned by tests)

- Resources: `summary`, `workers`, `assignments`, `sessions`
  with optional detail IDs for assignments and sessions.
- Success envelope: `schema_version` ("1.0"), `project_id`, `as_of`
  (UTC ISO 8601), `resource`, `data`.
- Error envelope: `schema_version` plus `error`, one of `forbidden`,
  `invalid_request`, `not_found`, `conflict`, `invalid_snapshot`.
  The authorization layer returns `forbidden`.
- ID fields: `project_id`, `agent_id`, `assignment_id`, `session_id`.
- Empty project: zero counts / empty arrays, never an error.
- Whitelist output: no credentials, tokens, real paths or raw logs.
- Missing quota is `unknown`; stale heartbeat, pause request and actual
  stop are reported separately and never imply lease release.

`tests/monitoring/test_contract_alignment.py` pins the envelope, error
codes, empty states, schema coverage and ID field names. Changing any
of them requires updating the schema, this page and the consumers in
the same PR.
