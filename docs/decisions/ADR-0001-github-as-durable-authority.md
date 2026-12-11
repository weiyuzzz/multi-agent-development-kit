# ADR-0001: GitHub as durable authority

- Status: Accepted
- Decision: GitHub repositories store durable project/global facts; Windows SQLite is a rebuildable read cache.
- Rationale: Portable across devices and agent platforms, inspectable, auditable, and naturally integrated with Issues/PRs.
- Consequence: Remote writes require optimistic concurrency, idempotency, and conflict reconciliation. A local lock is not a distributed lock.
