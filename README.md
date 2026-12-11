# Multi-Agent Development Kit (MADK)

**MADK** is a GitHub-centered collaboration protocol and reference toolkit for coordinating multiple AI coding agents across projects, accounts, models, and platforms.

> GitHub stores facts. The Leader makes project decisions. Workers execute assignments.

MADK is intentionally platform-neutral. Codex, Claude Code, Gemini CLI, and other agents can participate if they can read the project protocol and report state using the same contract.

## Current status

**V0.1 protocol foundation + GitHub Adapter MVP.** The repository currently contains:

- the core state model and reference transition engine;
- cross-project account usage rules and append-only ownership event model;
- local JSONL event storage with idempotency and revision checks;
- a standard-library GitHub REST client;
- a GitHub Project Adapter that reads project config and Business Issues, publishes Assignment Packets, records Ownership Events, and persists/publishes Handoff Reports;
- CLI commands for validating Issues, registering authenticated Sessions, and publishing Assignment/Handoff artifacts;
- JSON Schemas, example project data, Leader and Worker Skills, the reusable README Design Skill, and CI across Ubuntu/Windows with Python 3.11/3.12.

The GitHub Adapter is an early manual integration layer. It is not a hosted coordinator or a GitHub App integration. The Web dashboard, GitHub App installation/OAuth flow, webhooks, Global Registry synchronization, platform-specific quota readers, and automatic session wake-up are not implemented.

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

~~~text
.
├── docs/                 # Protocols, architecture, adapter guide, decisions
├── examples/project/     # Example Project MADK Repository structure
├── schemas/              # Versioned JSON Schemas
├── scripts/              # Cross-platform Skill installers
├── skills/
│   ├── leader/           # Leader Skill
│   ├── worker/           # Worker Skill
│   └── readme-design/    # Reusable README Design Skill
├── src/madk_core/        # Python reference engine, GitHub adapter, and CLI
├── templates/            # Reusable project instruction snippets
└── tests/                # Protocol, storage, and adapter tests
~~~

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

~~~bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev,yaml]"

madk init ./my-project \
  --project-id my-project \
  --name "My Project" \
  --leader-agent-id codex-leader \
  --repository owner/business-repository

madk validate-project ./my-project/.madk/project.yml
madk validate-events ./my-project/.madk/events/events.jsonl
pytest -q
~~~

PowerShell users can put the madk init arguments on one line.

## GitHub Adapter

Authenticated writes use a user-bound GitHub token or GitHub App installation token plus a unique per-Agent MADK credential. The project Agent Registry stores only credential SHA-256 digests; raw credentials stay in each Agent's private environment.

Generate a one-time credential and register its digest with the Web administrator:

~~~bash
madk github generate-agent-credential --agent-id codex-worker-a
~~~

Set the raw secret only in that Agent's environment:

~~~powershell
$env:GITHUB_TOKEN = "YOUR_USER_BOUND_GITHUB_TOKEN"
$env:MADK_AGENT_CREDENTIAL = "THE_RAW_AGENT_SECRET"
~~~

Before execution, register the Session:

~~~bash
madk github register-session --project-repository owner/project-madk --session-id session-worker-a
~~~

Verify a repository-qualified Issue against the project's configured Business Repository allowlist:

~~~bash
madk github validate-issue \
  --project-repository owner/project-madk \
  --issue owner/business-repository#123
~~~

Publish an Assignment Packet or Handoff Report from a JSON file. The authenticated caller must be the configured Leader for assignments or the Worker assigned in the packet for handoffs. Use a dedicated writable state branch if the Project MADK default branch is protected:

~~~bash
madk github publish-assignment \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --packet assignment-packet.json

madk github publish-handoff \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --report handoff-report.json
~~~

See [GitHub Adapter Guide](docs/GITHUB-ADAPTER.md) for permissions, full usage, retry behavior, and current limitations.

## Core protocol documents

- [Architecture](docs/ARCHITECTURE.md)
- [Core Protocol](docs/CORE-PROTOCOL.md)
- [Leader Operating Protocol](docs/LEADER-OPERATING-PROTOCOL.md)
- [Worker Execution Protocol](docs/WORKER-EXECUTION-PROTOCOL.md)
- [Global Resource Protocol](docs/GLOBAL-RESOURCE-PROTOCOL.md)
- [Data Model](docs/DATA-MODEL.md)
- [GitHub Adapter Guide](docs/GITHUB-ADAPTER.md)
- [Implementation Roadmap](docs/ROADMAP.md)

## Important limitations

- The Python state engine is an in-memory reference implementation, not a hosted coordinator.
- The GitHub Adapter is a manual REST client, not a GitHub App or webhook-driven service.
- The adapter writes directly to the configured Project MADK branch. Do not weaken required PR protection on a production default branch; use a restricted state branch until a PR-based writer exists.
- Project event writes use the GitHub Contents API with SHA-based optimistic concurrency. The event JSONL file is conservatively limited to 900 KB; partitioning/compaction is not implemented yet.
- Publishing an event, immutable artifact, and Issue comment is not one distributed transaction. Sequential retries repair partial publication; simultaneous comment publishers can still create duplicate marker comments.
- Handoff validation verifies that the checkpoint commit exists and is equal to or an ancestor of the assigned branch head; missing branches and GitHub API errors fail closed.
- Authenticated writes require a project Agent Registry, a user-bound GitHub token or GitHub App installation token, and a unique per-Agent MADK credential. The adapter enforces Leader/Worker roles and Session ownership; `--actor-id` is only an optional assertion. A holder of a broad GitHub write token can still bypass this client-side adapter with direct API calls.
- The adapter does not create GitHub repositories, manage memberships, perform PR reviews/merges, or wake coding-agent Sessions.
- The sample CLI bootstrap writes local .madk files. It does not create or push GitHub repositories.
- Quota values must come from a trustworthy platform adapter or explicit user report. MADK must never invent exact percentages.

## Development

~~~bash
pip install -e ".[dev,yaml]"
python -m pytest -q
python -m compileall -q src tests
~~~

## License

MIT. See [LICENSE](LICENSE).
