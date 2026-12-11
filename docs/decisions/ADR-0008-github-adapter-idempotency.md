# ADR-0008: GitHub Adapter writes use idempotent events and SHA concurrency

- Status: Accepted
- Date: 2026-12-11

## Context

The protocol foundation previously had only an in-memory state engine and a local JSONL event store. A real multi-agent workflow needs to read Business Issues, publish Assignment Packets, and preserve Ownership Events/Handoff Reports in GitHub. Multiple Leader/Worker sessions or checkouts may attempt writes concurrently.

The GitHub Contents API requires the current blob SHA when replacing a file. A stale SHA returns a conflict, so an adapter must not overwrite another writer's update or force-push a stale snapshot.

## Decision

1. The Project MADK Repository remains authoritative for project Ownership Events.
2. Business Repositories remain authoritative for Issue state, comments, and Git commit objects.
3. Every assignment/handoff publication has a stable operation idempotency key.
4. The adapter reads the current JSONL blob and SHA, checks for an existing idempotency key, appends with an expected revision, and writes with the observed SHA.
5. A 409/422 content conflict causes a fresh read and bounded retry. The adapter never force-pushes.
6. Assignment Packet and Handoff Report files are immutable snapshots named by their stable IDs.
7. Issue comments carry stable HTML markers and a complete JSON payload so a Worker can reconstruct the exact packet/report from the Issue thread.
8. The Ownership Event is written before the immutable artifact and Issue comment. A later failure can be repaired by retrying the same operation.
9. The adapter uses only the Python standard library for HTTP and JSON. YAML configuration support remains optional through the existing PyYAML extra.

## Consequences

### Positive

- The first Leader/Worker exchange can run through GitHub without a hosted Web service.
- Repeated sequential calls do not duplicate ledger events or marker comments.
- A stale checkout cannot silently replace a newer event log revision.
- The core remains platform-neutral and the adapter can be tested with a fake transport.

### Trade-offs and known limitations

- GitHub does not provide a transaction spanning the event log, artifact file, and Issue comment. The write sequence is recoverable but not atomic.
- Two simultaneous publishers can race between checking for a marker comment and creating it; the event log remains authoritative and duplicate comments can be reconciled.
- The Contents API event file is capped conservatively at 900 KB until partitioning is implemented.
- Handoff validation confirms the commit object exists in the Business Repository but does not yet prove branch ancestry.
- The current client uses a fine-grained token supplied by the caller. GitHub App installation/OAuth and webhook delivery are future work.
