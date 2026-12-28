# #277 · MADK repository onboarding

## Goal

Verify that a new Worker can discover and exercise this CLI project from a
clean checkout using only local knowledge. Keep templates separate. No live
GitHub operations, external management data, lease changes or deployment.

## Acceptance checklist

- [ ] The root map leads to the goal, startup, current progress, acceptance and known pitfalls.
- [ ] The root check reports no issues. One offline command exercises the CLI in an empty, isolated environment.
- [ ] In one fresh session, verify successful and failed startup, immutable acceptance items and changes to passes, both continuation fields, rejection of incomplete release evidence and explicit Leader confirmation.
- [ ] Report actual paths, commands, results and blockers separately from live acceptance.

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

## Session progress

- 2026-12-28 · Preparation. The initial root check found both plan directories,
  the debt tracker and init missing. Added the real project entry points.
  Independent offline review remains pending. Record its findings before review.

## Decisions

- 2026-12-28 · Use the current interpreter and checkout source for a portable
  CLI smoke test. No persistent project, ports or seeded credentials are needed.
  Reuse local Git remotes and fake clients for protocol tests. Never treat
  those results as a real dispatch or a live Windows acceptance run.
