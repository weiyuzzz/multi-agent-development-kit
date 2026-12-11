# ADR-0007: Global account usage index, not a cross-project lock

- Status: Accepted for V0.1/V1 foundation.
- Decision: The Global Registry maintains a derived index of all held execution leases for each account. The same account may hold Active leases in different projects concurrently.
- Project authority: Each Project MADK Repository remains authoritative for its own Assignment and ExecutionLease state. The Global Registry usage index is rebuildable and must be reconciled against project repositories.
- Project boundary: An account may have multiple configured Agent identities in a project (for example, Leader and Worker roles), but may hold at most one Active Assignment in that project. Each Worker retains the one-Active/one-Reserved rule within that project.
- Rationale: Preserves the user's explicit multi-session, multi-project allowance while giving the Web administrator global visibility for account suspension and removal.
- Consequence: Global suspension blocks new work across projects and waits for every active project lease to be released; it never force-releases a lease.
