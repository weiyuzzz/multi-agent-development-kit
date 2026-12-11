# Project Ownership Event Storage

The GitHub Adapter uses storage format v2:

- `manifest.json` lists the ordered partitions and identifies the active partition.
- `partitions/{partition_id}.json` stores a bounded, ordered batch of immutable event history.
- Sealed partitions are never modified. Only the final open partition accepts appends.
- `snapshots/{snapshot_id}.json` stores a rebuildable projection through a specific event revision.

The legacy `events.jsonl` path is retained as a read-only migration backup after v2 initialization. The adapter automatically migrates it on the first event write; operators can also run:

```bash
madk github migrate-events --project-repository owner/project-madk
```

Do not delete or rewrite partitions after migration. Snapshots are not authoritative and never replace the event history. They may be regenerated from events at any time.

Create a projection snapshot from a JSON state file:

```bash
madk github snapshot-events --project-repository owner/project-madk --state projection.json
```
