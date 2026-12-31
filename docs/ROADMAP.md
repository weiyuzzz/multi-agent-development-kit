# MADK Roadmap

The current target is **v1.0.0-rc.1 (unreleased)**. Prepare the installation
flow and [release notes](V1-RELEASE-NOTES.md) first. Record the frozen
commit in #30 only after review and merge. Keep #265 evidence on that same commit.

Use #19 for the active roadmap. Supervised V1 (#30, #265) requires a frozen candidate, [full CI](CI.zh-CN.md), manual dual-repository evidence, interruption recovery and independent sign-off. [Two-device checks](V1-DEVICE-ACCEPTANCE.md) moved to #288. V1 makes no two-device claim.

## Scope decision · 2026-12-31

The owner retired the standalone Web product. Maintain Electron, CLI, Leader, Worker and shared integrations. Do not reinstate a browser service through old plans, fixtures, reviews or release checklists. See [the decision](decisions/ADR-0011-desktop-cli.md).

- #51 is the historical extension record. Keep [opt-in automation](AUTO-DELIVERY.zh-CN.md) separate from supervised delivery. Notifications, polling, claims, launch and delivery never imply merge approval. Windows resident checks move to #265. Cloud activation remains withdrawn.
- #29 is deferred until the owner selects a second independent product. Reuse the original same-version conformance scenarios, actual commands, outcomes, reviewed Skill changes, limitations and linked report. Multiple Codex environments cannot establish second-product support.
- Desktop groups under #283 are #284 (D01–03), #288 (D04, D05, D09 and separate two-device evidence), #289 (D06–08, D11) and #295 (D10, D12). Keep #471 independent. Recheck each original dependency and criterion regardless of archival status.

## Original delivery order for #19 (historical)

1. Prove a supervised handoff first (#34, #35). Use ordinary Git in trusted
   checkouts. The Leader confirms the old session stopped before reassigning.
   Run the portable checks across Linux, macOS and Windows. Record real device
   evidence separately from hosted CI.
2. Finish #22 against approved disposable private repositories. Require real
   publication, recovery from partial writes, exclusive execution and a reviewed
   PR. A successful local check alone cannot close #22.
3. Keep GitHub as the source of record during this pilot. Evaluate a Linux-hosted
   coordination service before committing to an OS-specific host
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

Use the [release gates](RELEASE-PREP.md) for the current milestone. Preserve supervised manual confirmation, a pushed checkpoint, independent review and verifiable release. The original #20–30 plan is available in #19 for historical reference.

## V2 — Shared administration and automation assistance

- Validate trusted GitHub App installation, permission narrowing, rotation, revocation and audit from #24 under #25. Only the trusted broker may hold the signing key.
- Validate Registry reconciliation, project isolation, authorized membership and Leader changes, and role revocation without a browser service.
- GitHub webhooks and reliable synchronization.
- Idempotent quota ingestion and project-scoped snapshots.
- Status and handoff reminders.
- Performance metrics and history.
- Better conflict/reconciliation tooling.

## V3 — Desktop and scheduling

- Follow [#283](https://github.com/weiyuzzz/multi-agent-development-kit/issues/283) for D01–D12 and their individual acceptance evidence. The [local desktop](v3-desktop/D01.zh-CN.md) and [quota windows](v3-desktop/D02.zh-CN.md) require separate verification. Advice cannot resume a paused Worker.

### Longer-term scheduling goals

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
