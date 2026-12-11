# ADR-0006: Append-only ownership history

- Status: Accepted
- Decision: Ownership and important state transitions are represented as append-only events; current snapshots are rebuildable projections.
- Rationale: New Leaders and replacement Workers need a recoverable, auditable history.
- Consequence: Every event requires a stable ID, idempotency key, timestamp, actor, scope, and schema version.
