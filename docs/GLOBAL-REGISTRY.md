# Local Global Registry registration (phase one of #25)

Use this file adapter on a **trusted private admin checkout**. It reads and adds
registration records under `.madk-global/`. It performs no Git operations, remote
authentication, quota collection, project synchronization or lifecycle transitions.
Do not put credentials, hashes, cookies or private session material in any field.

## Identity and ownership

| Directory | Record identity | Purpose |
| --- | --- | --- |
| [accounts](../schemas/account.schema.json) | account_id | One stable ID per (platform, platform_account_id). Username is descriptive. Status is imported, never changed by retrying registration. |
| [devices](../schemas/device.schema.json) | device_id | A named device registration belongs to one existing account. Several devices can share an account. Use distinct registration IDs for separate accounts on one host. |
| [quota-observations](../schemas/quota-observation.schema.json) | observation_id | Append-only history for an existing account across projects and sessions. |

Project `.madk/agents.json` remains authoritative for project Agent identity,
GitHub binding, enrollment and membership. Its `account_id` references the global
account. Neither `agent_id` nor a GitHub login identifies a device registration.
Do not copy Agent records or credential digests into the Global Registry.
Registering a device grants no project access. Project histories remain authoritative
for leases. Unknown or stale quota never releases a lease. See the
[Global Resource Protocol](GLOBAL-RESOURCE-PROTOCOL.md).

## Exercise the CLI offline

From the toolkit root with the package installed, run this Bash example using
synthetic data. The temporary directory is separate from the example checkout.

```bash
demo=$(mktemp -d)
root="$demo/.madk-global"
registry() { python -m madk_core.global_registry "$root" "$@"; }
registry register account examples/global-registry/.madk-global/accounts/codex-example.json
cat > "$demo/device.json" <<'JSON'
{"schema_version":"1.0","account_id":"codex-example-001","device_id":"lab-01","display_name":"Lab"}
JSON
registry register device "$demo/device.json"
cat > "$demo/quota.json" <<'JSON'
{
  "schema_version":"1.0", "account_id":"codex-example-001",
  "observation_id":"sample-01", "project_id":"demo", "session_id":"sample-session",
  "observed_at":"2026-01-01T10:00:00Z", "received_at":"2026-01-01T10:01:00Z",
  "value":50, "unit":"percent", "confidence":"reported", "source":"manual"
}
JSON
registry register quota "$demo/quota.json"
registry register quota "$demo/quota.json"
registry list account
registry list device
registry list quota
registry latest codex-example-001
```

The repeat returns `{"created": false}`. A different payload for the same ID
fails without overwriting the first record. For observation retries the first
receipt time wins. Timestamps require an explicit offset and at most six fractional
digits. Observations normalize to UTC. Legacy `remaining_percent` maps to percent.
Use a null value for unknown quota. The latest view groups by unit and orders by
observation time. Conflicting latest readings or a future observation relative to
receipt yield `conflict`. History remains available through the admin-only list
command. Never publish this global list to a project.

## Storage and limits

New filenames use the SHA-256 of the record ID. Reads use embedded IDs so existing
example filenames work. Use a local filesystem supporting hard links. Writers
serialize via `.register.lock` and link a complete staged file without replacing
existing data. After a crash, confirm no writer is running before removing an
abandoned lock directory and retrying. This lock only coordinates local file writes.
Validation scans the local records on each operation. Cross-checkout reconciliation,
admin authorization and audit event publication remain outside this adapter.

## Record remaining quota manually

Use the private registry that already holds the platform account. Use its
`account_id` from the project Agent registry, even when multiple Workers share
a GitHub login. The project and Session identify who observed this reading.
Use a short non-sensitive source label. No platform credential is needed.

With the synthetic account above, record a historical reading in Bash.

```bash
python -m madk_core.global_registry "$root" record-quota \
  --account-id codex-example-001 --project-id demo --session-id sample-session \
  --remaining 12.5 --source operator-panel \
  --observed-at 2026-01-02T08:00:00+08:00 --reset-at 2026-01-02T12:00:00+08:00
python -m madk_core.global_registry "$root" latest codex-example-001
```

For a current reading, omit `--observed-at` and enter the actual next reset
with a timezone. The reset must follow the observation. Remaining quota is a
finite percentage from 0 through 100. Each command appends a reported observation
with a new ID and prints that ID for the handoff. To replay an existing record
idempotently, use `register quota FILE` with its original ID. Older observations
without `reset_at` remain readable. Two latest readings with different reset
times at the same observation time conflict.

Only the local registry stores this manual entry. The command never scrapes a
provider, synchronizes files or changes account state. Use the same private
directory for [Leader hints](LEADER-STATUS.md#manual-quota-hints).

## Sync quota summaries to the management repository

Export one read-only summary per account into a checkout of the management
repository, then commit `.madk/quota/` through the normal review flow:

```sh
python -m madk_core.global_registry "$root" export-quota path/to/project/.madk/quota
```

Each `quota/<account_id>.json` follows
[quota-summary.schema.json](../schemas/quota-summary.schema.json). Export
refuses to overwrite a summary with a newer observation, identical content is
a no-op, and same-time disagreement is recorded as `conflict`. Summaries carry
no source free text or Session IDs. This is a manual sync step; nothing is
pushed automatically.
