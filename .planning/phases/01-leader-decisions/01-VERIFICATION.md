---
phase: 01-leader-decisions
verified: 2026-12-28T12:55:57Z
status: passed
score: 3/3 must-haves verified
behavior_unverified: 0
covered_files:
  - .planning/phases/01-leader-decisions/01-01-PLAN.md
  - .planning/phases/01-leader-decisions/01-01-SUMMARY.md
  - README.md
  - docs/LEADER-OUTCOMES.zh-CN.md
  - docs/OUTCOME-WORKFLOW.md
  - examples/leader/batch.json
  - examples/leader/events.jsonl
  - examples/leader/project.json
  - examples/leader/registry.json
  - examples/leader/workers.json
  - schemas/project.schema.json
  - skills/leader/SKILL.md
  - skills/worker/SKILL.md
  - src/madk_core/cli.py
  - src/madk_core/config.py
  - src/madk_core/context.py
  - src/madk_core/control.py
  - src/madk_core/decisions.py
  - src/madk_core/engine.py
  - src/madk_core/github_adapter.py
  - src/madk_core/leader_status.py
  - src/madk_core/leader_tools.py
  - src/madk_core/overview/github.py
  - src/madk_core/quota_scheduling.py
  - src/madk_core/worker.py
  - src/madk_core/worker_host/claim.py
  - src/madk_core/worker_host/flow.py
  - tests/test_github_adapter.py
  - tests/test_leader_outcomes.py
  - tests/test_live_modes.py
  - tests/test_quota_scheduling.py
  - web/OutcomeView.tsx
  - web/Workbench.tsx
  - web/outcomes.css
  - web/workbench.spec.ts
covered_digest: "v5:sha256:a98cf060e715bebfa448adb60a075f51a149f11263a65a47ef5b8b5678f2cc45"
---

# Supervised decisions · offline verification

| Required outcome | Evidence |
| --- | --- |
| No new execution from a recommendation | tests/test_leader_outcomes.py verifies no authority, approved roles, occupancy, project-local account exclusion, concurrent history, capacity, paths and dependency gates. |
| Evidence changes recompute decisions | Replayed synthetic batches for revoked acceptance, changed candidate, wrong environment, forecast drift, repair, recovery and duplicate proposal. Pausing a bound engine refuses a reserved start. |
| GSD, Goals and Web reflect project state | CLI parsed the actual seven requirements and emitted a bounded Goal. The fixture is intentionally paused. Paired browser tests rendered progress, a stale version, dependency and drift at three widths. |

## Execution record

- Local Windows Python 3.11. The existing offline suite ran in two groups (1,718 and 50 passed, 2 skipped, 3 live tests excluded). Before rebase 331 targeted tests passed. On #276 the compatibility run passed 436 tests and failed one checklist fixture. After aligning the fixture with approved criteria and specifying priority in the heartbeat case, 259 targeted tests passed including both cases. Counts overlap.
- React production builds and all 100 Playwright cases passed. The tests mock paired service data.
- The project status and approval decision are separate. No real devices or production credentials were used to dispatch assignments. Real multi-device UAT and release sign-off are not claimed.
- Source checkpoint 22397cdf911e6cfe10fdd5d3829480a9ba47aaee. Check the current branch workflow runs for cross-platform status.
