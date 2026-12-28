# #277 · MADK repository onboarding

## Goal

Verify that a new Worker can discover and exercise this CLI project from a
clean checkout using only local knowledge. Keep templates separate. No live
GitHub operations, external management data, lease changes or deployment.

## Acceptance checklist

- [x] The root map leads to the goal, startup, current progress, acceptance and known pitfalls.
- [x] The root check reports no issues. One offline command exercises the CLI in an empty, isolated environment.
- [x] In one fresh session, verify successful and failed startup, immutable acceptance items and changes to passes, both continuation fields, rejection of incomplete release evidence and explicit Leader confirmation.
- [x] Report actual paths, commands, results and blockers separately from live acceptance.

## Reproduce locally

Use Git and Python 3.11+ in a virtual environment. Install once from the
checkout with `python -m pip install -e ".[dev]"` if dependencies are absent.
On Windows with a prepared environment, use `.venv\Scripts\python.exe` and
`.venv\Scripts\madk.exe` directly if the environment is inactive.

Run `madk check-repo .` and `python init` at the root. Each invocation creates
a temporary home and empty project state, uses no ports or external services
and removes its data on exit. Expect JSON with ok true and zero issues,
two passing tests and MADK smoke passed. See the [pitfalls](../tech-debt-tracker.md).

For isolated protocol evidence run this subset. Inspect the matching test
assertions to distinguish fixture behavior from live operations.

```sh
python -m pytest -q tests/test_supervised.py tests/test_github_adapter.py tests/test_protocol_engine.py tests/test_delivery.py -k "smoke_failure or smoke_uses_default or checklist_bound or invalid_handoff_notes or assignment_criteria_and_handoff or handoff_requires_pushed or clean_release or cli_review_release"
```

For approval and checklist drift coverage also run

```sh
python -m pytest -q tests/test_supervised.py -k "round_trip or resume_and_refuse_drift or checklist_drift_during_tests"
```

## Session progress

- 2026-12-28 · Preparation. The initial root check found both plan directories,
  the debt tracker and init missing. Added the real project entry points.
  Next step at that checkpoint was independent offline review.
- 2026-12-28 · Fresh Worker. Clean checkout of
  `e5674f02c593600bf480bec90f696fcf2c3e7205`, no remote, Python 3.11.9 on
  Windows with dev dependencies preinstalled. Only the task and checkout
  location were supplied. Found all five knowledge targets without assistance.
  Root check returned zero issues. Init passed both tests. Running
  `python -S init` exited 1 with installation guidance. Git status stayed clean.
- 2026-12-28 · Same Worker, isolated simulation. Ran the two subsets above
  with plugin autoload disabled and verbose output for the first subset.
  15 and 3 tests passed. Local Git and fake clients exercised smoke failure
  before development, false-to-true acceptance flags, tamper and drift rejection,
  next_steps and known_pitfalls round trips, eight blocked releases and separate
  execution, delivery and Leader release confirmations. No live lease changed.
- 2026-12-28 · Maintainer. Two concurrent init processes succeeded from the
  same empty directory and left it empty. Added a root regression test for CI.
  No onboarding blocker found. Owner review remains pending.

### Worker reading record

The Worker used AGENTS.md, README.md, skills/worker/SKILL.md and init. Under
docs/ it read ISSUE-MANAGEMENT.zh-CN.md, OUTCOME-WORKFLOW.md, CORE-PROTOCOL.md,
BUSINESS-REPO.zh-CN.md, SUPERVISED-WORKER.md, this plan and the debt tracker.
It inspected the assertions in all four test files named above. No management
repository, prior conversation or live credentials were needed. Real dispatch,
cross-device acceptance and a live end-to-end run remain deferred.

## Decisions

- 2026-12-28 · Use the current interpreter and checkout source for a portable
  CLI smoke test. No persistent project, ports or seeded credentials are needed.
  Reuse local Git remotes and fake clients for protocol tests. Never treat
  those results as a real dispatch or a live Windows acceptance run.
