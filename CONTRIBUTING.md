# Contributing

Start with the [Issue workflow](docs/ISSUE-MANAGEMENT.zh-CN.md). Search before filing, link the parent, and record acceptance evidence on the child Issue.

Before work, check dependencies, owner priority and assignment authority. Use an
independent branch and `Refs #number`. Test, push a checkpoint, report the full SHA,
CI, remaining acceptance and handoff on the child, then wait for required approval.
Run `python scripts/issue_project.py report --public` for read-only triage.
The repository-specific scripts do not grant execution authority.

1. Read `docs/CORE-PROTOCOL.md` before changing protocol behavior.
2. Add or update tests for every state transition and policy change.
3. Keep platform-specific behavior behind adapters; do not put Codex-specific assumptions in the core domain.
4. Update the relevant JSON Schema and protocol version when persisted structures change.
5. Do not store secrets or personal credentials in examples or tests.
6. Run checks for the affected outcome and required Packet commands before opening a PR. Follow [DEV and RELEASE checks](docs/CI.zh-CN.md) for PR CI, platform risks and release validation.
7. Breaking changes require an ADR and a migration note.
