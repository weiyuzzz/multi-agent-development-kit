# MADK Roadmap

## V0.1 — Protocol foundation (complete)

- Core identity/state models and in-memory transition engine.
- JSONL append-only event store for a local checkout.
- Project bootstrap and validation CLI.
- Versioned schemas and sample project.
- Leader and Worker Skill drafts.
- Protocol tests for multi-project usage, lease, handoff, PR, retirement, and suspension rules.

## V0.2 — GitHub Adapter MVP (implemented; live acceptance pending)

- Standard-library authenticated GitHub REST client.
- Project configuration loading from a Project MADK Repository.
- Business Issue allowlist validation and Pull Request/Issue distinction.
- Read-only native parent/sub-issue hierarchy discovery across configured Business Repositories, including cross-repository and cross-organization references.
- Assignment Packet publication to Issue conversations.
- Ownership Event append with SHA-based optimistic concurrency and idempotent retry.
- Versioned bounded event partitions, automatic legacy JSONL migration, full-history reconstruction, and immutable rebuildable snapshots.
- Immutable Assignment Packet and Handoff Report storage.
- Handoff comment publication and checkpoint commit existence plus assigned-branch ancestry verification.
- Deterministic duplicate/conflict marker detection, postflight race scans, and read-only Issue comment reconciliation.
- CLI commands and fake-API tests.

## V1 — Human-driven operational MVP

- GitHub App integration and installation permissions for authorized repositories; the current-adapter least-privilege matrix is documented, with live disposable-installation validation pending.
- Trusted token broker that mints repository-scoped, permission-narrowed installation tokens; keep the App private key/JWT capability server-side.
- Global Registry and Project MADK Repository adapters with a documented sync/reconciliation workflow.
- Windows service with SQLite read cache.
- Tailscale + independent Web login.
- Global account lifecycle and project membership administration.
- Project/Agent/Issue/PR dashboard.
- Leader and Worker Skills tested on at least two agent platforms.
- Manual Worker wake/resume remains supported and explicit.
- Live end-to-end validation of the manual adapter against disposable Project MADK and Business repositories, including real Leader/Worker publication, handoff, and reconciliation.
- Optional hosted single-writer/GitHub App queue if strict exactly-once Issue comment serialization becomes a requirement.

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
