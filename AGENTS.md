# Repository Instructions for AI Coding Agents

Start with the [Issue workflow](docs/ISSUE-MANAGEMENT.zh-CN.md). Search before filing, link the parent, and record acceptance evidence on the child Issue.

## MADK product scope

For this kit, Electron desktop is the graphical client. CLI, Leader, Worker and
shared adapters remain supported. The standalone Web product is retired.
Do not recreate a browser dashboard, independent login, administration server,
pairing launcher, or their CI, release gates or Issues without explicit new
owner approval. This applies before planning, dispatch, rework and review.
Historical Issues, plans, tests and documentation confer no such approval.
Preserve desktop React, local IPC, authenticated integrations, project isolation,
revocation, audit, synchronization and lease checks. Keep this policy local
to MADK development. It does not limit applications built using MADK.

Use #19 for current scope, #30 and #265 for supervised V1, #25 for trusted
administration and sync, and #283 for desktop. Prefer an existing outcome.
Aim for about ten open Issues and at most three active outcomes. Never close
unreconciled work to meet a count. Track extensions separately in the roadmap.

## Repository map

- [Project goal and prerequisites](README.md) · [Architecture](docs/ARCHITECTURE.md) · [Decisions](docs/decisions/)
- [Core Protocol](docs/CORE-PROTOCOL.md) · [Leader](skills/leader/SKILL.md) · [Worker](skills/worker/SKILL.md)
- [Active plans](docs/exec-plans/active/) · [Archived plans](docs/exec-plans/completed/)
- [Known pitfalls and technical debt](docs/exec-plans/tech-debt-tracker.md) · [Knowledge ownership](docs/BUSINESS-REPO.zh-CN.md)
- Run `python init` from the root for the [offline CLI smoke check](init).
  Use Python 3.11+ with the dev extra installed. Expect `MADK smoke passed`.
  For an offline review, use only local files and skip GitHub triage and writes.

Keep complex task goals, checks, session progress and decisions in
[active plans](docs/exec-plans/active/). Small changes still need Issue or Packet criteria.

## Delivery rules

Before work, check dependencies, owner priority and assignment authority. Use an
independent branch and `Refs #number`. Test, push a checkpoint, report the full SHA,
CI, remaining acceptance and handoff on the child, then wait for required approval.
Run `python scripts/issue_project.py report --public` for read-only triage.
The repository-specific scripts do not grant execution authority.

This repository implements the Multi-Agent Development Kit itself. Before making changes:

1. Start from the relevant role Skill and current task. Load README and Core Protocol once per content version. Read changed sections and referenced evidence on demand.
2. Preserve the user's accepted Brainstorm decisions recorded in the protocol and ADRs.
3. Keep the core package platform-neutral; platform-specific integrations belong in adapters.
4. Add tests for state transitions, concurrency rules, and recovery behavior.
5. Update JSON Schemas and documentation whenever persisted data changes.
6. Do not claim GitHub integration, quota reading, or session wake-up is implemented unless working code and tests exist.
7. Never add credentials, tokens, cookies, or secrets to source files, examples, or Git history.
8. Follow [DEV and RELEASE checks](docs/CI.zh-CN.md). For ordinary delivery run
   affected checks locally, including required Packet commands and risk-specific
   tests. Let PR CI run asynchronously. No routine local full rerun by either role.
   Routine merges only verify main. Freeze the latest main once when the owner
   explicitly starts final release preparation. Run the pinned full matrix and
   release checklist then. A later change invalidates clearance. Do not refreeze
   or rerun automatically. For runner capacity failures, retry only failed jobs
   in the original run once capacity returns.
   Use `python scripts/check_delivery.py full` for requested full local checks,
   `--fresh` for uncertain inputs, and the same launcher for desktop or scales.
9. Use one branch per Issue and provide a pushed checkpoint Commit before any handoff.

Use the [roadmap](docs/ROADMAP.md) for historical scope and deferred extensions.
A user pause blocks new assignments and reservations. Never infer reactivation from quota.
Use [the outcome workflow](docs/OUTCOME-WORKFLOW.md) before dispatch or review.
Group implementation, tests and docs by user outcome. No separate assignments for internal steps.
Reuse unchanged evidence. Do not repeat identical searches or reopen settled analysis
without a missing fact, changed input or safety requirement. After three unproductive
reads, change approach or report the actual blocker. Always recheck mutable authority.
Track foreground phases in GSD as described in the outcome workflow.
Send ready PRs for review promptly, at most three per batch. Require approval
of the exact head from the user or, under an active owner delegation for this
kit, a separate reviewing agent. Follow the [review rules](docs/OUTCOME-WORKFLOW.md#工具仓的独立审批).
Never self-approve. Check the latest merge tree before each merge and verify
main after it before marking delivery complete.

The project follows: **GitHub stores facts; the Leader decides; Workers execute.**
