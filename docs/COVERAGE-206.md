# Direct Python test gaps (#206)

Baseline main `a6763a96f1cd1037ca93523292fe70ccf471ab51`. Of 158 Python modules
under `src/`, 31 lacked an explicit test import. Six of those have literal
CLI invocations. That leaves 25 candidates for direct tests, reduced to 21
by this change. All names below omit the common `madk_core.` prefix.

## Four gaps addressed

| Module | Failure being guarded against | New test file in tests/ | Focused statement coverage |
| --- | --- | --- | --- |
| codex_session.transport | Inherited private environment, echoed server errors, mismatched replies and stuck shutdown after pipe failure | test_transport_boundaries.py | 62/65 |
| sync_host.windows | A competing host or an exited child falsely indicating readiness, abandoned child on timeout | test_sync_windows_readiness.py | 39/45 |
| heartbeat | Later observations extending a deadline, reversed timestamps and invalid numeric inputs | test_heartbeat_boundaries.py | 16/18 |
| policy | Duplicate active work by account or worker, reservation collisions and cross-project interference | test_policy_boundaries.py | 22/30 |

The 18 cases target isolation, ownership and liveness decisions. Child processes
are simulated. The Windows cases exercise the launch protocol on Linux and
leave native handle behavior to Windows integration testing. Statement counts
come from running only the four new files under coverage.py.

## Remaining candidates (21)

- Entry points (6) — `assignment_inbox.__main__`, `counter_session.__main__`,
  `intake_preflight.__main__`, `monitor_export.__main__`,
  `process_pilot.__main__`, `worker_brief.__main__`.
- Launch and recovery (4) — `counter_recovery._parent`, `local_launcher.worker`,
  `process_pilot._counter`, `session_control.recovery_demo`.
- Intake and review (4) — `delivery_review.public`, `intake_audit`,
  `issue_ref`, `worker_triage.receipts`.
- Monitoring and output (7) — `monitoring.host`, `overview.layout`,
  `progress_export`, `registry_sync.projection`, `usage_index.projection`,
  `web_read_api.dashboard`, `web_read_api.status`.

## CLI evidence (6)

The following entry points lack imports but appear as literal module targets
in test commands. Each name refers to its package's `__main__.py` file.

`execution_readiness`, `host_session`, `registry_sync`, `session_timeline`,
`usage_index`, `worker_host`.

## Reproduction

Run from the repository root on the baseline or this branch. The scan counts
explicit imports including from-package aliases and recognizes adjacent
literal module arguments in lists and tuples. Imports can be unused. Dynamic
commands, fixtures, re-exports and indirect calls can exercise candidates.
This inventory measures test references and cannot establish zero execution.

```python
import ast
from pathlib import Path

modules = {
    ".".join(p.relative_to("src").with_suffix("").parts).removesuffix(".__init__")
    for p in Path("src").rglob("*.py")
}
direct = set()
cli = set()
for path in Path("tests").rglob("test*.py"):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf8"))):
        if isinstance(node, ast.Import):
            direct.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            direct.add(node.module)
            direct.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for a, b in zip(node.elts, node.elts[1:]):
                if isinstance(a, ast.Constant) and a.value == "-m" and isinstance(b, ast.Constant):
                    cli.add(f"{b.value}.__main__")
print(len(modules), sorted((modules - direct) & cli))
print(sorted(modules - direct - cli))
```

## Runtime cross-check

On baseline main, the non-live suite passed 1,529 tests with three skipped
and three deselected. In the pytest process, coverage.py measured 61/158
statements across the four targets. Combining this with the focused run
gives 147/158. Transport rose from 15 to 62 statements and Windows launch
from 0 to 39. Heartbeat (16/18) and policy (30/30) already had indirect
coverage. Their new tests make the boundary conditions explicit.

Subprocess execution is outside this measurement. For example, the
`host_session` CLI is invoked in tests but its entry point shows zero
statements in the parent. To reproduce, run the first command on the baseline
and the remaining commands after applying the tests in the same checkout
with coverage.py installed.

```bash
COVERAGE_FILE=.coverage.base python -m coverage run --source=src/madk_core -m pytest -q -m 'not live'
COVERAGE_FILE=.coverage.focus python -m coverage run -m pytest -q \
  tests/test_transport_boundaries.py tests/test_sync_windows_readiness.py \
  tests/test_heartbeat_boundaries.py tests/test_policy_boundaries.py
python -m coverage combine --keep .coverage.base .coverage.focus
python -m coverage report --include='*/madk_core/heartbeat.py,*/madk_core/policy.py,*/codex_session/transport.py,*/sync_host/windows.py'
```
