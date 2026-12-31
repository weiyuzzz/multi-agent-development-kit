# GitHub Repository Layout

## Toolkit repository

```text
multi-agent-development-kit/
├── docs/
├── schemas/
├── skills/leader/SKILL.md
├── skills/worker/SKILL.md
├── src/madk_core/
├── tests/
└── examples/project/.madk/
```

The Toolkit contains protocol definitions, schemas, Skills, reference code, the manual GitHub Adapter, and fake-API tests. It is not a Project MADK Repository and does not own any project's runtime assignments or event history.

## Global Registry repository (private)

```text
madk-global-registry/
└── .madk-global/
    ├── accounts/
    ├── devices/
    ├── quota-observations/
    ├── events/
    ├── usage/
    └── snapshots/
```

See the [local registration guide](GLOBAL-REGISTRY.md) for the phase-one file adapter.

Only administrator workflows may mutate global account lifecycle and membership mappings. Quota observations can be ingested from project reports through an authenticated synchronization process. The usage directory is a rebuildable projection of active leases from Project MADK Repositories; it is not an independent lease authority.

## Project MADK Repository (one per project)

```text
<project>-madk/
└── .madk/
    ├── project.yml
    ├── agents.yml
    ├── quota-snapshot.json
    ├── events/
    │   ├── manifest.json
    │   ├── partitions/
    │   │   └── {partition_id}.json
    │   ├── snapshots/
    │   │   └── {snapshot_id}.json
    │   └── events.jsonl              # optional legacy migration backup; read-only after v2 migration
    ├── sessions/
    │   └── {session_id}.json
    ├── assignments/
    │   └── {assignment_id}.json
    ├── handoffs/
    │   └── {handoff_id}.json
    └── snapshots/
        └── current.json              # optional rebuildable project-state projection
```

The active GitHub Adapter event format is v2: `manifest.json` indexes ordered, bounded partitions. Only the final partition is open for appends; earlier partitions are sealed. Snapshots are immutable and rebuildable projections, not substitutes for the append-only event history. The legacy `events.jsonl` path is retained only when migrating an older project and must not be edited by an older adapter after migration.

Assignment and Handoff JSON files are immutable canonical payloads. Their matching Issue comments are human-readable projections that can be reconciled. Session records are immutable identity bindings created by the adapter. A dedicated Project MADK state branch may be used when the repository default branch is protected; do not weaken production branch protection to accommodate the manual MVP.

## Business repositories

Business repositories keep their own Issues, Sub-issues, branches, PRs, commits, CI, and labels. Issue references in MADK data must always be repository-qualified (`owner/repository#number`). The Project MADK Repository stores management state only; it does not mirror business source code or become the authority for business Issue/PR state.
