# Changelog

## v1.0.0-rc.1 — supervised V1 (unreleased)

- Prepared Python `madk-core` and `madk --version` at `1.0.0rc1` and Desktop at `1.0.0-rc.1`. Core protocol `2.0-draft` and persisted formats are unchanged.
- Added `madk init --default-branch` and `--smoke-command` for a reviewed business repository health check. Existing projects can use `madk validate-project PATH --require-smoke` before dispatch. Neither command executes the check.

- Added `madk init --json` for new enrollment projects with PyYAML. Init now refuses an existing `.madk` directory to protect project state.
- Documented separate [GSD and Codex Goal automation](docs/AUTO-DELIVERY.zh-CN.md), V2 [Registry pulls](docs/registry-sync/README.md) and [V3 desktop observations](docs/v3-desktop/D02.zh-CN.md). Each has its own authorization and acceptance requirements.
- Added supervised claim, launch confirmation, delivery review and explicit lease reconciliation.
- Retired the standalone Web product, browser pairing and dedicated services. Use Desktop or the CLI. Existing project state and lease history remain authoritative.
- Added manual quota registration and synchronization with advisory pause hints.
- See [release limits](docs/RELEASE-PREP.md) and [pending device acceptance](docs/V1-DEVICE-ACCEPTANCE.md). No release or tag has been approved.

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
