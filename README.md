# Multi-Agent Development Kit (MADK)

**MADK** is a GitHub-centered collaboration protocol and reference toolkit for coordinating multiple AI coding agents across projects, accounts, models, and platforms.

> GitHub stores facts. The Leader makes project decisions. Workers execute assignments.

MADK is intentionally platform-neutral. Codex, Claude Code, Gemini CLI, and other agents can participate if they can read the project protocol and report state using the same contract.

## Current status

**V0.1 foundation — protocol-first implementation.** This repository currently contains:

- the first version of the core state model and reference transition engine;
- a cross-project account usage view that records concurrent leases without blocking other projects;
- an append-only JSONL event log for a checked-out project-management repository;
- project bootstrap and validation CLI commands;
- JSON Schemas for project configuration, events, Assignment Packets, and Handoff Reports;
- separate Leader and Worker Skill drafts;
- a reusable README Design Skill for concise, product-first GitHub documentation;
- protocol documentation and a sample \`.madk/\` project.

The Web dashboard, GitHub App integration, cross-repository synchronization, platform-specific quota readers, and automatic session wake-up are deliberately not claimed as implemented yet. They are planned after the core protocol is validated.

## Design principles

1. A task is not owned by an Agent. An Agent temporarily holds an execution lease.
2. One project has exactly one Active Leader.
3. A Worker has at most one Active assignment and one pre-authorized Reserved assignment.
4. An account's quota is global across its project memberships.
5. The Global Registry tracks every active usage lease for an account, but does not impose a cross-project concurrency lock. The same account may run work in different projects concurrently; each project remains independently governed.
6. An account may have multiple configured Agent identities in a project, but it cannot hold two Active assignments in the same project. Duplicate conversation detection is not attempted; the user manages session count.
7. Unknown Session state never releases an execution lease automatically.
8. Creating a PR releases the Worker execution lease; PR review remains a separate lifecycle.
9. Handoffs require a pushed checkpoint Commit and a structured report.
10. Project state is persisted in its Project MADK Repository; business Issues and PRs remain in their business repositories.
11. Web is an administrative dashboard and global account manager, not the task dispatcher.

## Repository layout

\`\`\`text
.
├── docs/                         # Protocols, architecture, decisions
├── examples/project/             # Example Project MADK Repository structure
├── schemas/                      # Versioned JSON Schemas
├── scripts/                      # Cross-platform Skill installers
├── skills/
│   ├── leader/                   # Leader Skill
│   ├── worker/                   # Worker Skill
│   └── readme-design/            # Reusable README Design Skill
├── src/madk_core/                # Python reference engine and CLI
├── templates/                    # Reusable project instruction snippets
└── tests/                        # Protocol and storage tests
\`\`\`

## Reusable README Design Skill

The \`readme-design\` Skill gives compatible coding agents a shared standard for creating and improving repository READMEs. It emphasizes concise product positioning, authentic screenshots, verified setup instructions, minimal diagrams, accurate badges, privacy-aware image handling, and links to detailed docs.

- [Skill instructions](skills/readme-design/SKILL.md)
- [Style reference and examples](skills/readme-design/references/README-STYLE.md)
- [Project AGENTS.md snippet](templates/README-DESIGN-AGENTS-SNIPPET.md)

### Install globally

The installers copy the canonical Skill into the standard personal Skill directories for Codex and Claude Code. Run from a MADK checkout.

**Windows PowerShell**

\`\`\`powershell
.\\scripts\\install-readme-design-skill.ps1
\`\`\`

**macOS / Linux**

\`\`\`bash
bash scripts/install-readme-design-skill.sh
\`\`\`

### Install into a project as well

Pass an existing project directory as the first argument. The installer adds the Skill under both \`.agents/skills/\` (Codex) and \`.claude/skills/\` (Claude Code), while retaining the global copies.

**Windows PowerShell**

\`\`\`powershell
.\\scripts\\install-readme-design-skill.ps1 -ProjectPath "C:\\path\\to\\project"
\`\`\`

**macOS / Linux**

\`\`\`bash
bash scripts/install-readme-design-skill.sh /path/to/project
\`\`\`

The source of truth remains \`skills/readme-design/\` in this repository. Re-run the installer after pulling MADK updates. Other agents can use the same Skill by placing this canonical folder in their documented Skill directory or by following its instructions from project-level agent guidance.

## Quick start

Python 3.11 or newer is required.

\`\`\`bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -e .[dev,yaml]

madk init ./my-project \\
  --project-id my-project \\
  --name "My Project" \\
  --leader-agent-id codex-leader \\
  --repository owner/business-repository

madk validate-project ./my-project/.madk/project.yml
madk validate-events ./my-project/.madk/events/events.jsonl
pytest
\`\`\`

PowerShell users can put the \`madk init\` arguments on one line.

## Core protocol documents

- [Architecture](docs/ARCHITECTURE.md)
- [Core Protocol](docs/CORE-PROTOCOL.md)
- [Leader Operating Protocol](docs/LEADER-OPERATING-PROTOCOL.md)
- [Worker Execution Protocol](docs/WORKER-EXECUTION-PROTOCOL.md)
- [Global Resource Protocol](docs/GLOBAL-RESOURCE-PROTOCOL.md)
- [Data Model](docs/DATA-MODEL.md)
- [Implementation Roadmap](docs/ROADMAP.md)

## Important limitations in V0.1

- The Python engine is an in-memory reference implementation, not a hosted coordinator.
- \`JsonlEventStore\` serializes writers in one working copy. GitHub remains the distributed authority; separate checkouts must use optimistic Git updates and reconcile non-fast-forward conflicts.
- The sample CLI writes a local \`.madk/\` structure (YAML when the optional YAML dependency is installed, otherwise JSON). It does not create GitHub repositories or push commits.
- The engine does not send messages into Codex/Claude/Gemini sessions. A user must manually resume a session after it has returned to waiting-for-input.
- Quota values must come from a trustworthy platform adapter or explicit user report. MADK must never invent exact percentages.

## Development

\`\`\`bash
pip install -e .[dev,yaml]
pytest -q
\`\`\`

## License

MIT. See [LICENSE](LICENSE).
