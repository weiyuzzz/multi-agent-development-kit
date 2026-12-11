# ADR-0005: One Active Leader per project

- Status: Accepted
- Decision: Each project has exactly one Active Leader. Leader replacement is Web-admin-only. A Leader may act as Worker only with explicit user authorization; Leader-authored PRs require user review.
- Rationale: Prevents concurrent schedulers and ambiguous decision ownership.
