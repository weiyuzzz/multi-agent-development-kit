# Contributing

Start with the [Issue workflow](docs/ISSUE-MANAGEMENT.zh-CN.md). Search before filing, link the parent, and record acceptance evidence on the child Issue.

1. Read `docs/CORE-PROTOCOL.md` before changing protocol behavior.
2. Add or update tests for every state transition and policy change.
3. Keep platform-specific behavior behind adapters; do not put Codex-specific assumptions in the core domain.
4. Update the relevant JSON Schema and protocol version when persisted structures change.
5. Do not store secrets or personal credentials in examples or tests.
6. Run `python -m pytest -q` and `python -m compileall -q src tests` before opening a PR.
7. Breaking changes require an ADR and a migration note.
