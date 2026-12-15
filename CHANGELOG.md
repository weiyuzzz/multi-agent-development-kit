# Changelog

## Unreleased — supervised V1

- Added supervised claim, launch confirmation, delivery review and explicit lease reconciliation.
- Replaced the HTML overview with a paired React workbench for project and Worker evidence.
- Added manual quota registration and synchronization with advisory pause hints.
- See [release limits](docs/RELEASE-PREP.md) and [pending device acceptance](docs/V1-DEVICE-ACCEPTANCE.md).

## 0.2.0 — GitHub Adapter MVP (implemented; live validation pending)

- Added an authenticated standard-library GitHub REST client and manual Project Adapter CLI.
- Added project allowlist enforcement, per-Agent credential authentication, Leader-only Assignment publication, Worker-owned Session registration, and assigned-Worker Handoffs.
- Added immutable Assignment/Handoff artifacts, append-only Ownership Events, SHA-guarded bounded event partitions, legacy JSONL migration, and rebuildable snapshots.
- Added checkpoint commit existence and branch-ancestry verification against the exact assigned branch head.
- Added duplicate/conflicting Issue marker detection, idempotent sequential retries, and read-only reconciliation.
- Added read-only native GitHub parent/Sub-issue discovery across configured Business Repositories.
- Added fake-API coverage and Ubuntu/Windows CI. Live disposable-repository and GitHub App permission validation remain pending.

## 0.1.0 — Initial protocol foundation

- Added core identity/state models and reference transition engine.
- Added global account lifecycle and usage-index rules, Active/Reserved constraints, PR lease release, handoff, rework, retirement, and suspension rules.
- Added append-only JSONL event storage with idempotency and revision checks.
- Added quota observation resolution by actual observation time.
- Added project bootstrap/validation CLI, JSON Schemas, sample project, Leader/Worker Skill drafts, and CI.
