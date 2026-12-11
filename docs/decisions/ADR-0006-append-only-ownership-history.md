# ADR-0006: Append-only ownership history

- Status: Accepted
- Decision: Ownership and important state transitions are represented as append-only events; current snapshots are rebuildable projections.
- Rationale: New Leaders and replacement Workers need a recoverable, auditable history.
- Consequence: Every event requires a stable ID, idempotency key, timestamp, actor, scope, and schema version.

## Storage format v2

- Decision: The GitHub Adapter stores the append-only history in bounded JSON partitions indexed by a versioned manifest. Only the active partition is mutable; a partition is sealed with SHA compare-and-swap before the manifest advances.
- Migration: A legacy `.madk/events/events.jsonl` file is copied into source-blob-named partitions. The manifest is published only after every partition exists and the source SHA is rechecked. The legacy file remains read-only as a backup.
- Ordering: The manifest partition order plus each partition's event-array order defines the canonical total order. `first_revision` ranges must be contiguous.
- Concurrency: Every append updates the active partition with the observed blob SHA. Rollover seals that partition first, so stale writers cannot append to a prior partition after rollover.
- Snapshots: Compaction means writing immutable rebuildable projections tagged with their source revision and last event ID. It never means deleting or rewriting authoritative event partitions.
- Consequence: Full history remains replayable. The manifest is separately size-guarded; a future hierarchical manifest can be introduced without changing event IDs or payloads if partition counts become extreme.
