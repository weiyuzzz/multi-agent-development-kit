# ADR-0002: Global account execution lock (superseded)

- Status: Superseded by [ADR-0007](ADR-0007-global-account-usage-index.md).
- Previous decision: One account could hold only one Active execution lease across all projects.
- Reason for superseding: A later explicit product decision allows one account to run multiple Sessions across different projects, while project-level scheduling remains isolated.
- Historical note: The earlier global-lock interpretation conflicted with the later multi-session decision. The current protocol preserves global visibility and lifecycle control through a usage index, not a cross-project mutex.
