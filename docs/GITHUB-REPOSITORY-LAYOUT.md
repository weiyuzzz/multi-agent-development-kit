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

## Global Registry repository (private)

```text
madk-global-registry/
└── .madk-global/
    ├── accounts/
    ├── quota-observations/
    ├── events/
    ├── usage/
    └── snapshots/
```

Only Web-admin workflows may mutate global account lifecycle and membership mappings. Quota observations can be ingested from project reports through an authenticated synchronization process. The usage directory is a rebuildable projection of active leases from Project MADK Repositories; it is not an independent lease authority.

## Project MADK Repository (one per project)

```text
<project>-madk/
└── .madk/
    ├── project.yml
    ├── agents.yml
    ├── quota-snapshot.json
    ├── events/events.jsonl
    ├── snapshots/current.json
    ├── assignments/
    └── handoffs/
```

## Business repositories

Business repositories keep their own Issues, Sub-issues, branches, PRs, commits, CI, and labels. Issue references in MADK data must always be repository-qualified (`owner/repository#number`).
