# Install and enable MADK, end to end

One page from zero to a running Leader + Worker. Replace
`OWNER/PROJECT` (private Project MADK repository holding `.madk/`),
`OWNER/BUSINESS` (business repository), and the example Agent IDs with your
own. Never paste credential or token values into prompts, chat, or Git; only
SHA-256 digests enter the registry.

This guide targets the **unreleased v1.0.0-rc.1** source. For a candidate
check, use the exact commit recorded in [#30](https://github.com/weiyuzzz/multi-agent-development-kit/issues/30)
once frozen. Record `git rev-parse HEAD` separately from the package version.

## 0. Prerequisites

- Python 3.11+, Git, and GitHub CLI (`gh`) logged in as the intended account
  (headless hosts may use environment credentials instead, step 3).
- Two GitHub repositories: a private Project repository for MADK state and a
  business repository for Issues, branches, and PRs.

## 1. Install and self-check

```sh
git clone https://github.com/weiyuzzz/multi-agent-development-kit.git
cd multi-agent-development-kit
git rev-parse HEAD
python -m venv .venv
. .venv/bin/activate            # PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install ".[device,dev]"
madk --version
madk self-check
madk doctor
```

Expect `madk 1.0.0rc1` on the candidate. Keep this environment active when
changing repositories. A Leader that only needs device enrollment and the CLI
can use `.[device]`. The supervised Worker needs the dev extra for pytest.

`madk self-check` is offline: it verifies Python, every command this guide
uses, the project overview module, and optional extras/tools. Required failures exit
2; missing optional pieces are warnings with the fix. `madk doctor` then
checks Git/gh connectivity and proxy sources without printing secrets
(see [DOCTOR.md](DOCTOR.md)).

## 2. Leader: initialize the Project repository

In a fresh checkout of the private Project repository without a `.madk` directory,
run the following commands. In PowerShell 7.3+ put each command on one line
and omit the trailing backslash. Replace `main` with the **business** repository's
actual default branch. Replace the JSON argument array with a reviewed health
check that already passes on a clean checkout of that branch. This example
assumes the business repository has a `tests.test_health` unittest module.
Never copy a command from an Issue or include credentials. The Worker runs it
with the host user's permissions. See [startup checks](WORKER-QUICKSTART.md#start-on-device-a).

```sh
madk init . --json --project-id my-project --name "My Project" \
  --leader-agent-id leader --repository OWNER/BUSINESS --default-branch main \
  --smoke-command '["python","-B","-m","unittest","tests.test_health"]'
madk validate-project .madk/project.json --require-smoke
madk validate-events .madk/events/events.jsonl
```

Initialization and validation never run the command. `--require-smoke` checks
the local branch and argument fields for every repository, including ambiguous
names. The Worker still checks the live branch and runs the command before
development. For setup only, omit `--smoke-command` and use plain
`validate-project`. Before dispatch, add `smoke_command` as an array under
each existing `repositories` entry and repeat the strict check. For an existing
project, edit its original file and validate that path. Never reinitialize it.

Use `--json` for enrollment. Without it, init chooses YAML when PyYAML is
available and JSON otherwise. Init refuses an existing `.madk` directory.
Keep existing YAML projects on their current workflow. Never create a second
registry next to an existing one.

Fresh projects start with dispatch **paused**. Nothing is assigned until the
Leader enables outcomes and unpauses. Add one `pending` registry entry per Agent (Leader and each
Worker) in `.madk/agents.json` with its verified numeric `github_user_id`
— format and rules in [DEVICE-ENROLLMENT.md](DEVICE-ENROLLMENT.md). A pending
entry cannot authenticate or receive assignments until enrolled. Review,
commit and push the configuration and registry to the private Project
repository's default branch before enrollment.

## 3. Enroll Leader and Workers (one device each)

On each device, in a trusted terminal with the intended `gh` account active:

```sh
madk github enroll --project-repository OWNER/PROJECT --agent-id worker-a
madk github whoami --project-repository OWNER/PROJECT --device worker-a
```

Repeat with `--agent-id leader` and `--device leader` on the Leader device. Headless/cloud hosts
without a native credential store pre-provision `GITHUB_TOKEN` and a distinct
`MADK_AGENT_CREDENTIAL` from the platform secret store (generate one per
Agent with `madk github generate-agent-credential --agent-id worker-a` in a
trusted terminal), then add `--environment-credential` to `enroll` and use
`--actor-id worker-a` instead of `--device` afterwards. Details and security
trade-offs: [DEVICE-ENROLLMENT.md](DEVICE-ENROLLMENT.md).

## 4. Leader: publish an assignment

Before publication, follow the [dispatch plan](OUTCOME-WORKFLOW.md#计划检查).
Record the approved outcome under `policies.dispatch.outcomes`, check its
repository, scope and acceptance criteria against `packet.json`, and prepare
a dedicated business branch at the default branch tip. Only an authorized
Leader may resume dispatch. Review and push the updated project configuration
before publishing an Assignment Packet for the business Issue.

```sh
madk github leader-status --project-repository OWNER/PROJECT --device leader
madk github publish-assignment --project-repository OWNER/PROJECT \
  --device leader --packet packet.json
madk github poll --project-repository OWNER/PROJECT --device leader \
  --cache-dir ~/.madk/poll-cache
```

`leader-status` is the one-command bounded status view; `poll` reports new
dispatch/delivery notices without claiming anything.

## 5. Worker: enable auto-claim (dry-run first)

```sh
madk github auto-claim --project-repository OWNER/PROJECT --device worker-a --dry-run
madk github auto-claim --project-repository OWNER/PROJECT --device worker-a \
  --claim --state-dir ~/.madk/worker-a --rounds 12 --interval 300
```

Use the same private Worker Host state directory for all claim processes
for this Worker. Auto-claim claims at most one assignment and **stops before
execution**. After confirmation, start the supervised session. Commit the
changes, run all Packet tests and record verified criteria in the checklist.
Choose one preview below, handoff for unfinished work or submit for delivery.
Replace the examples with the actual work and results.

```sh
madk start s1 --project-repository OWNER/PROJECT --device worker-a \
  --issue "OWNER/BUSINESS#12" --workspace ./issue-12
madk handoff s1 --completed "…" --remaining "…" --test "pytest" "passed"
madk submit s1 --completed "…" --test "pytest" "passed"
```

Inspect the preview before repeating the chosen command with `--publish FULL_SHA`
using the preview's checkpoint. After submit, verify `delivery_persisted` and stop.
For a handoff, follow the [transfer instructions](WORKER-QUICKSTART.md)
before another Worker starts. Step 6 applies to a submitted PR.

## 6. Leader: verify, release, merge

Follow **verify → release → merge**, confirming the Worker session stopped
before attesting it:

```sh
madk github verify-delivery --project-repository OWNER/PROJECT \
  --device leader --assignment-id ASSIGNMENT
madk github release-delivery --project-repository OWNER/PROJECT \
  --device leader --assignment-id ASSIGNMENT \
  --stopped-session s1 --checkpoint FULL_SHA
```

Read back the release. Merge only after review and owner approval of the
exact PR head. Merging alone never releases the lease.

For [supervised Workers](SUPERVISED-WORKER.md), keep the dev extra in
the same environment as MADK. For a pytest assignment, a missing module stops a
new execution before the model starts. If it disappears after execution,
restore it and retry delivery using the existing receipt.

The [GSD and Codex Goal flow](GOAL-LIFECYCLE.zh-CN.md) keeps RUN and DELIVER
confirmations in supervised mode. The [same-machine automation](AUTO-DELIVERY.zh-CN.md)
extension needs separate authorization, a local manifest, `auto_delivery`
and an explicit `madk automate` invocation. Follow its own final merge
and release procedure. The commands above do not enable it.

## 7. Desktop and CLI

Check the project from an enrolled Leader with the read-only
`madk github leader-status` command described in the [Leader guide](LEADER-OUTCOMES.zh-CN.md).
For the separate Electron application, follow the [desktop setup](v3-desktop/D01.zh-CN.md).
Only select authorized instances. A visible heartbeat does not release a lease.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| `madk: command not found` | Virtualenv activated? Re-run step 1, then `madk self-check`. |
| self-check warning `optional:keyring` | Install `.[device]`, or use environment credentials (step 3). |
| enroll rejects the Agent | Entry must be `pending`, `github_user_id` must match the logged-in account, Project repo must be private. |
| Worker sees no assignment | Dispatch unpaused, outcome recorded, packet published to this Worker? Check `madk github leader-status`. |
| Worker asks for `smoke_command` | Check the business branch and argument array in the private project config, validate with `--require-smoke`, then review and push the correction. Reuse the original claim. |
| Git/gh probe fails in doctor | `gh auth status` in the same terminal; check proxy/credential helper (DOCTOR.md). |
