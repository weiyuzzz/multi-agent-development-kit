# Multi-Agent Development Kit (MADK)

[通用 Worker 执行、交付与 Leader 监听（实验性）](docs/SUPERVISED-WORKER.md)

[参与开发与 Issue 管理](docs/ISSUE-MANAGEMENT.zh-CN.md) · [任务总览](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19)

用 `python scripts/issue_project.py report --public` 只读查看开放任务、分类与视图预期。请从[六类表单](https://github.com/weiyuzzz/multi-agent-development-kit/issues/new/choose)提交独立成果，按[交付流程](docs/OUTCOME-WORKFLOW.md)核对授权与验收。

[中文架构图解](docs/ARCHITECTURE.zh-CN.md) · [桌面端与 CLI 安装](docs/INSTALL-GUIDE.md)

[V3 本机工作台](docs/v3-desktop/D01.zh-CN.md) · [多实例额度核对](docs/v3-desktop/D02.zh-CN.md)
· [小窗、贴边与提醒](docs/v3-desktop/D03.zh-CN.md)
· [只读连接私有 Token Monitor Hub](docs/v3-desktop/D04.zh-CN.md)
· [工作台会话追溯](docs/v3-desktop/D05.zh-CN.md)
· [按任务核对增量用量](docs/v3-desktop/D06.zh-CN.md)
· [观测覆盖与离线风险回测](docs/v3-desktop/D07.zh-CN.md)
· [Leader 只读候选比较](docs/v3-desktop/D08.zh-CN.md)
· [核对停工和跨设备接手](docs/v3-desktop/D09.zh-CN.md)
· [无界面采集与平台支持](docs/v3-desktop/D10.zh-CN.md)
· [按验收成果复盘投入](docs/v3-desktop/D11.zh-CN.md)
· [桌面恢复与候选版本核对](docs/v3-desktop/D12.zh-CN.md)

**MADK** is a GitHub-centered collaboration protocol and reference toolkit for coordinating multiple AI coding agents across projects, accounts, models, and platforms.

> GitHub stores facts. The Leader makes project decisions. Workers execute assignments.

MADK is intentionally platform-neutral. Codex, Claude Code, Gemini CLI, and other agents can participate if they can read the project protocol and report state using the same contract.

For development of MADK itself, follow the [outcome and context workflow](docs/OUTCOME-WORKFLOW.md).
Fresh `madk init` projects start with dispatch paused. Existing projects need a reviewed dispatch plan before new assignments or starts.
The reference engine now holds execution until confirmed delivery. See the
[migration notes](docs/OUTCOME-WORKFLOW.md#protocol-migration) before upgrading.

## Current status

**v1.0.0-rc.1 is in preparation and has not been released.** The Python package
and `madk --version` use `1.0.0rc1`, Desktop uses `1.0.0-rc.1`, and the core
protocol remains `2.0-draft`. [Release review](docs/RELEASE-PREP.md) requires
a frozen commit and independent approval. The graphical client is
[MADK Desktop](docs/v3-desktop/D01.zh-CN.md). CLI and Worker workflows run independently.
[Two-device acceptance](docs/V1-DEVICE-ACCEPTANCE.md) is tracked separately under #288.
Supervised Workers confirm execution and delivery. The separately authorized
[#51 extension](docs/AUTO-DELIVERY.zh-CN.md) supports GSD dispatch, Codex Goal
execution, delivery and rework on one machine. Final merge requires approval
of the exact PR head and confirmation that the Worker stopped.
A [Windows drill](https://github.com/weiyuzzz/multi-agent-development-kit/issues/265#issuecomment-8197769253)
covered two private repositories, handoff and recovery on one machine.

V1 uses registered quota and local estimates for advice. The
[V3 desktop](docs/v3-desktop/D02.zh-CN.md) can read visible windows for
explicitly selected instances. A reading never grants dispatch authority.

The repository currently contains the following components.

- the core state model and reference transition engine;
- cross-project account usage rules and append-only ownership event model;
- local JSONL event storage with idempotency and revision checks;
- versioned GitHub Ownership Event partitions, legacy JSONL migration, and immutable rebuildable snapshots;
- a standard-library GitHub REST client;
- a GitHub Project Adapter that reads project config and Business Issues, discovers native parent/sub-issue hierarchy across configured Business Repositories, publishes Assignment Packets, records Ownership Events, persists/publishes Handoff Reports, verifies checkpoint ancestry against the assigned branch head, and detects/reconciles duplicate Issue markers;
- CLI commands for validating Issues, registering authenticated Sessions, publishing Assignment/Handoff artifacts, migrating event history, writing snapshots, and reconciling Issue comments;
- JSON Schemas, example project data, Leader and Worker Skills, and [scoped PR checks](docs/CI.zh-CN.md) with the full Ubuntu/Windows/macOS and Python 3.11/3.12 matrix for explicitly selected release candidates.

V2 tracks live acceptance of GitHub App installation tokens, hosted services
and authorization boundaries. A second Agent product is deferred. The [Registry](docs/registry-sync/README.md)
supports local replay and authorized one-time pulls.

## Design principles

1. A task is not owned by an Agent. An Agent temporarily holds an execution lease.
2. One project has exactly one Active Leader.
3. A Worker has at most one Active assignment and one pre-authorized Reserved assignment.
4. An account's quota is global across its project memberships.
5. The Global Registry tracks every active usage lease for an account, but does not impose a cross-project concurrency lock. The same account may run work in different projects concurrently; each project remains independently governed.
6. An account may have multiple configured Agent identities in a project, but it cannot hold two Active assignments in the same project. Duplicate conversation detection is not attempted; the user manages session count.
7. Unknown Session state never releases an execution lease automatically.
8. PR delivery requires a report. In the supervised adapter the Leader confirms stoppage and releases execution separately from PR review.
9. Handoffs require a pushed checkpoint Commit and a structured report.
10. Project state is persisted in its Project MADK Repository; business Issues and PRs remain in their business repositories.
11. Desktop observations and CLI reports are evidence. Only the Leader authorizes assignments.

## Repository layout

~~~text
.
├── desktop/              # Electron client, local monitoring and host integration
├── docs/                 # Protocols, architecture, adapter guide, decisions
├── examples/project/     # Example Project MADK Repository structure
├── schemas/              # Versioned JSON Schemas
├── skills/
│   ├── leader/           # Leader Skill
│   ├── worker/           # Worker Skill
├── src/madk_core/        # Python reference engine, GitHub adapter, and CLI
├── templates/            # Assignment and handoff templates
└── tests/                # Protocol, storage, and adapter tests
~~~

## Quick start

For the opt-in [GSD and Codex Goal lifecycle](docs/GOAL-LIFECYCLE.zh-CN.md),
start with a paused proposal. Use an authorized Leader to preview dispatch,
then review and record evidence separately. Goal completion never releases a lease.

For supervised outcome planning, start with the [Leader guide](docs/LEADER-OUTCOMES.zh-CN.md)
and the paused [example](examples/leader/project.json). Use madk leader status, plan, gsd,
goal or record. These commands produce reports or local proposals only. A missing
dispatch plan blocks new assignments and Worker starts.

New here? Follow the one-page [install and enable guide](docs/INSTALL-GUIDE.md)
(install → Leader init → Worker enroll → auto-claim → CLI status), and run
`madk self-check` after installing. Use [madk doctor](docs/DOCTOR.md) to
diagnose Git, proxy and device setup.

For a supervised switch between devices, see [Manual handoff](docs/MANUAL-HANDOFF.md). Use the same CLI on Windows, macOS and Linux.

Python 3.11 or newer is required. For the example below, replace the branch
and JSON argument array with a trusted health check from your business
repository. The example assumes that repository contains `tests.test_health`.

~~~bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[device,dev]"
madk --version

madk init ./my-project --json \
  --project-id my-project \
  --name "My Project" \
  --leader-agent-id codex-leader \
  --repository owner/business-repository --default-branch main \
  --smoke-command '["python","-B","-m","unittest","tests.test_health"]'

madk validate-project ./my-project/.madk/project.json --require-smoke
madk validate-events ./my-project/.madk/events/events.jsonl
pytest -q
~~~

Use a fresh directory without `.madk`. The `--json` flag selects the registry
format required for device enrollment. In PowerShell 7.3+ put the init
arguments on one line and omit the backslashes. The offline check validates
configuration only. The Worker runs the smoke command at startup. See the
[installation guide](docs/INSTALL-GUIDE.md) for existing projects.

## GitHub Adapter

[Enroll a pre-approved device](docs/DEVICE-ENROLLMENT.md) from a trusted
terminal with GitHub CLI and the optional device dependencies, or enroll a
headless cloud worker with `enroll --environment-credential` using
pre-provisioned `GITHUB_TOKEN` and `MADK_AGENT_CREDENTIAL` secrets. Pending
entries cannot authenticate. Existing environment-based workflows still work.

Keep the Project repository private. Business repositories may be private or
public. Issue comments contain complete assignment and handoff documents.
For [multi-account setup](docs/LIVE-GITHUB-ACCEPTANCE.md), check each device
with `madk github whoami --project-repository owner/project-madk --actor-id worker-a`.

Manual CLI authenticated writes use a user-bound GitHub token plus a unique per-Agent MADK credential. A future trusted service integration may use an installation token with broker-verified identity metadata. The project Agent Registry stores only credential SHA-256 digests; raw credentials stay in each Agent's private environment.

Generate a one-time credential and register its digest with the authorized administrator:

~~~bash
madk github generate-agent-credential --agent-id codex-worker-a
~~~

Set the raw secret only in that Agent's environment:

~~~powershell
$env:GITHUB_TOKEN = "YOUR_USER_BOUND_GITHUB_TOKEN"
$env:MADK_AGENT_CREDENTIAL = "THE_RAW_AGENT_SECRET"
~~~

Before execution, register the Session:

~~~bash
madk github register-session --project-repository owner/project-madk --session-id session-worker-a
~~~

Verify a repository-qualified Issue against the project's configured Business Repository allowlist:

~~~bash
madk github validate-issue \
  --project-repository owner/project-madk \
  --issue owner/business-repository#123
~~~

Publish an Assignment Packet or Handoff Report from a JSON file. The authenticated caller must be the configured Leader for assignments or the Worker assigned in the packet for handoffs. Use a dedicated writable state branch if the Project MADK default branch is protected:

~~~bash
madk github publish-assignment \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --packet assignment-packet.json

madk github publish-handoff \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --report handoff-report.json
~~~

Initialize/migrate event storage and create a rebuildable snapshot with a JSON projection file:

~~~bash
madk github migrate-events --project-repository owner/project-madk
madk github snapshot-events --project-repository owner/project-madk --state projection.json
~~~

Read a Business Issue's native parent or list its sub-issues:

~~~bash
madk github get-parent-issue --project-repository owner/project-madk --issue owner/business#123
madk github list-sub-issues --project-repository owner/project-madk --issue owner/business#123
~~~

See [GitHub Adapter Guide](docs/GITHUB-ADAPTER.md) for permissions, full usage, retry behavior, and current limitations.

## Core protocol documents

- [Architecture](docs/ARCHITECTURE.md)
- [Core Protocol](docs/CORE-PROTOCOL.md)
- [Leader Operating Protocol](docs/LEADER-OPERATING-PROTOCOL.md)
- [Worker Execution Protocol](docs/WORKER-EXECUTION-PROTOCOL.md)
- [Global Resource Protocol](docs/GLOBAL-RESOURCE-PROTOCOL.md)
- [Data Model](docs/DATA-MODEL.md)
- [GitHub Adapter Guide](docs/GITHUB-ADAPTER.md)
- [GitHub App Permission Matrix](docs/GITHUB-APP-PERMISSIONS.md)
- [Implementation Roadmap](docs/ROADMAP.md)
- [Protocol Conformance Checklist](docs/PROTOCOL-CONFORMANCE.md)
- [GitHub Repository Layout](docs/GITHUB-REPOSITORY-LAYOUT.md)
- [Open Questions by Release Scope](docs/OPEN-QUESTIONS.md)
- [Changelog](CHANGELOG.md)

## Important limitations

- The Python state engine is an in-memory reference implementation, not a hosted coordinator.
- The GitHub Adapter is a manual REST client, not a GitHub App or webhook-driven service.
- The adapter writes directly to the configured Project MADK branch. Do not weaken required PR protection on a production default branch; use a restricted state branch until a PR-based writer exists.
- GitHub Ownership Events use bounded v2 partitions (256 KB by default) with SHA-based optimistic concurrency. The legacy `events.jsonl` is retained as a read-only migration backup; immutable snapshots are rebuildable projections and never replace or delete authoritative event history. The small manifest has a separate 900 KB guard.
- Publishing an Ownership Event, immutable artifact, and Issue comment is not one distributed transaction. Events are the lifecycle audit record, immutable JSON artifacts are the canonical payloads, and Issue comments are repairable projections. Preflight/postflight scans and read-only reconciliation detect duplicate or conflicting markers, but the GitHub comment API has no idempotency key, so the MVP does not guarantee exactly-once comments under simultaneous publishers. Run madk github reconcile-comments to inspect the state; no comment is automatically deleted or rewritten.
- Handoff validation verifies that the checkpoint commit exists and is equal to or an ancestor of the assigned branch head; missing branches and GitHub API errors fail closed.
- Manual CLI authenticated writes require a project Agent Registry, a user-bound GitHub token, and a unique per-Agent MADK credential. GitHub App installation tokens are accepted only by a trusted in-process service integration that supplies broker-verified installation metadata; the manual CLI does not accept an installation ID. The adapter enforces Leader/Worker roles and Session ownership; `--actor-id` is only an optional assertion. A holder of a broad GitHub write token can still bypass this client-side adapter with direct API calls.
- The adapter does not create GitHub repositories, manage memberships, perform PR reviews/merges, or wake coding-agent Sessions.
- The sample CLI bootstrap writes local .madk files. It does not create or push GitHub repositories.
- Quota values must come from a trustworthy platform adapter or explicit user report. MADK must never invent exact percentages.

See the [supervised Worker quickstart](docs/WORKER-QUICKSTART.md) for start, handoff, PR submission and authenticated Leader verification and release.

The [local Worker Host pilot](docs/WORKER-HOST-PILOT.md) includes a runnable demo
for heartbeats, intake controls and recovery with simulated assignments.

## Development

~~~bash
pip install -e ".[dev,yaml]"
python init
~~~

Run the tests relevant to your change locally. [PR checks](docs/CI.zh-CN.md)
run in parallel where applicable. Use `python scripts/check_delivery.py full`
for an explicitly requested local regression on a clean checkpoint.

## License

MIT. See [LICENSE](LICENSE).
