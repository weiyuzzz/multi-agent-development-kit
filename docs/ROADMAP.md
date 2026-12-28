# MADK Roadmap

> Supervised V1 is under acceptance. The earlier drill covered claim through notification. [#30](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30) still requires evidence on one candidate revision, including [two-device checks](V1-DEVICE-ACCEPTANCE.md), review, release of the execution lease and owner approval.

## Original delivery order for #19 (historical)

1. Prove a supervised handoff first (#34, #35). Use ordinary Git in trusted
   checkouts. The Leader confirms the old session stopped before reassigning.
   Run the portable checks across Linux, macOS and Windows. Record real device
   evidence separately from hosted CI.
2. Finish #22 against approved disposable private repositories. Require real
   publication, recovery from partial writes, exclusive execution and a reviewed
   PR. A successful local check alone cannot close #22.
3. Keep GitHub as the source of record during this pilot. Evaluate a Linux-hosted
   coordination service and Web UI before committing to an OS-specific host
   (#26). Moving authoritative leases to a database needs a separate migration
   and recovery decision. No always-on personal computer is required for the pilot.
4. Defer unattended execution and custom OS sandboxes to separately verified
   platform adapters. Existing manual features remain usable without them.

## V0.1 — Protocol foundation (complete)

- Core identity/state models and in-memory transition engine.
- JSONL append-only event store for a local checkout.
- Project bootstrap and validation CLI.
- Versioned schemas and sample project.
- Leader and Worker Skill drafts.
- Protocol tests for multi-project usage, lease, handoff, PR, retirement, and suspension rules.

## V0.2 — GitHub Adapter MVP (implemented; live acceptance passed)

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

## Supervised V1 release scope

Use the [release gates](RELEASE-PREP.md) for the current milestone. The paired React workbench supports evidence review. Independent login, administrator writes, hosted Broker and Registry acceptance, GitHub App migration and validation on a second Agent product belong to V2.

## Original V1 plan (historical scope)

- GitHub App integration and installation permissions for authorized repositories; the current-adapter least-privilege matrix is documented, with live disposable-installation validation pending.
- Trusted token broker that mints repository-scoped, permission-narrowed installation tokens; keep the App private key/JWT capability server-side.
- Global Registry and Project MADK Repository adapters with a documented sync/reconciliation workflow.
- Optional administration host with rebuildable SQLite read cache (Windows proposal in #26, Linux deployment under evaluation).
- Tailscale + independent Web login.
- Global account lifecycle and project membership administration.
- Project/Agent/Issue/PR dashboard.
- Leader and Worker Skills tested on at least two agent platforms.
- Manual Worker wake/resume remains supported and explicit.
- Live end-to-end validation of the manual adapter against disposable Project MADK and Business repositories, including real Leader/Worker publication, handoff, and reconciliation.
- Optional hosted single-writer/GitHub App queue if strict exactly-once Issue comment serialization becomes a requirement.

## V2 — Administration and automation assistance

- Follow #235–#240 for independent authentication, role boundaries, administrative APIs and revocation evidence. Track UI outcomes in #241–#245 under #28.
- Validate GitHub App deployment (#24), Registry synchronization (#25) and a second Agent product (#29).

- GitHub webhooks and reliable synchronization.
- Idempotent quota ingestion and project-scoped snapshots.
- Status and handoff reminders.
- Performance metrics and history.
- Better conflict/reconciliation tooling.

## V3 — Intelligent scheduling

[Desktop workbench and intelligent scheduling plan (中文)](v3-desktop/README.md)
and [offline design prototype](v3-desktop/MADK-Desktop.html) ·
[#51](https://github.com/weiyuzzz/multi-agent-development-kit/issues/51) →
[#283](https://github.com/weiyuzzz/multi-agent-development-kit/issues/283) ·
[V3.0 milestone](https://github.com/weiyuzzz/multi-agent-development-kit/milestone/3).

**Planned, development on hold.** The prototype uses simulated data.
The owner must separately start development. This plan leaves the supervised V1
release criteria and existing V2 acceptance work unchanged.

| Phase | User outcome | Plan IDs |
| --- | --- | --- |
| Alpha | Install on Windows, verify account and quota windows, inspect alerts from the desktop | D01–D03 |
| Beta | Connect a private Hub, trace devices to sessions and reconcile cost per Issue | D04–D06 |
| RC | Evaluate quota risk, compare eligible Workers and verify a supervised handoff | D07–D09 |
| Release | Verify platform coverage, calibrate estimates and rehearse upgrades and recovery | D10–D12 |

Track direct dependencies and evidence on each child Issue. Keep these scheduling goals in scope.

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
