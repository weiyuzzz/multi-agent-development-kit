# MADK Roadmap

## V0.1 — Protocol foundation (current)

- Core state enums and in-memory transition engine.
- JSONL append-only event store for a local checkout.
- Project bootstrap and validation CLI.
- Versioned schemas and sample project.
- Leader and Worker Skill drafts.
- Protocol tests for multi-project usage, lease, handoff, PR, retirement, and suspension rules.

## V1 — Human-driven operational MVP

- GitHub App integration for authorized repositories.
- Global Registry and Project MADK Repository adapters.
- Windows service with SQLite read cache.
- Tailscale + independent Web login.
- Global account lifecycle and project membership administration.
- Project/Agent/Issue/PR dashboard.
- Leader and Worker Skills tested on at least two agent platforms.
- Manual Worker wake/resume remains supported and explicit.

## V2 — Automation assistance

- GitHub webhooks and reliable synchronization.
- Idempotent quota ingestion and project-scoped snapshots.
- Status and handoff reminders.
- Performance metrics and history.
- Better conflict/reconciliation tooling.

## V3 — Intelligent scheduling

- Agent capability and workload matching.
- Better effort calibration and quota exhaustion prediction.
- Suggested Issue decomposition and scheduling.
- Platform-specific session automation only where supported by documented APIs.

## Non-goals for V1

- Running AI models inside MADK.
- Guaranteed remote wake-up of arbitrary coding-agent sessions.
- Automatic quota scraping when a platform exposes no reliable interface.
- Automatic cross-project task scheduling or quota allocation; concurrent project execution is permitted, but each project is independently scheduled.
- Automatic destructive closure of duplicate Issues.
- Composite Agent leaderboard based on small samples.
