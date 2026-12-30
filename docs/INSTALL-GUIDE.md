# Install and enable MADK, end to end

One page from zero to a running Leader + Worker + Dashboard. Replace
`OWNER/PROJECT` (private Project MADK repository holding `.madk/`),
`OWNER/BUSINESS` (business repository), and the example Agent IDs with your
own. Never paste credential or token values into prompts, chat, or Git; only
SHA-256 digests enter the registry.

## 0. Prerequisites

- Python 3.11+, Git, and GitHub CLI (`gh`) logged in as the intended account
  (headless hosts may use environment credentials instead, step 3).
- Two GitHub repositories: a private Project repository for MADK state and a
  business repository for Issues, branches, and PRs.

## 1. Install and self-check

```sh
git clone https://github.com/weiyuzzz/multi-agent-development-kit.git
cd multi-agent-development-kit
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
python -m pip install ".[device,yaml]"
madk self-check
madk doctor
```

`madk self-check` is offline: it verifies Python, every command this guide
uses, the Dashboard module, and optional extras/tools. Required failures exit
2; missing optional pieces are warnings with the fix. `madk doctor` then
checks Git/gh connectivity and proxy sources without printing secrets
(see [DOCTOR.md](DOCTOR.md)).

## 2. Leader: initialize the Project repository

In a fresh checkout of the private Project repository without a `.madk` directory,
run the following commands. PowerShell users can put each command on one line
and omit the trailing backslash.

```sh
madk init . --json --project-id my-project --name "My Project" \
  --leader-agent-id leader --repository OWNER/BUSINESS
madk validate-project .madk/project.json
madk validate-events .madk/events/events.jsonl
```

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

The Leader records an outcome, unpauses dispatch, and publishes an Assignment
Packet for a business Issue:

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

For [supervised Workers](SUPERVISED-WORKER.md), install the dev extra in
the same environment as MADK. The basic device installation above does
not include pytest. For a pytest assignment, a missing module stops a
new execution before the model starts. If it disappears after execution,
restore it and retry delivery using the existing receipt.

The [GSD and Codex Goal flow](GOAL-LIFECYCLE.zh-CN.md) keeps RUN and DELIVER
confirmations in supervised mode. The [same-machine automation](AUTO-DELIVERY.zh-CN.md)
extension needs separate authorization, a local manifest, `auto_delivery`
and an explicit `madk automate` invocation. Follow its own final merge
and release procedure. The commands above do not enable it.

## 7. Dashboard

Return to the toolkit root. Use Node.js 22.12+ for the React build. For
private project reads, inject a read-only `GITHUB_TOKEN` through the host's
secret manager. An existing `MADK_LEADER_PAT` takes precedence. Verify its
project scope. The launcher requires one of these even with gh logged in.

```sh
(cd web && npm ci && npm run build)
python -m madk_core.local_launcher --state-dir ~/.madk-state --project-repository OWNER/PROJECT --open
```

Check the repository in the private terminal and enter `pair`. Request pairing
in the browser, then enter `confirm-workbench` and the displayed code in the
terminal within 60 seconds. Read the project and check its identity. Use
`revoke` to disconnect and `quit` to stop the server. See
[workbench pairing and permissions](overview/README.md).

## Troubleshooting

| Symptom | First check |
| --- | --- |
| `madk: command not found` | Virtualenv activated? Re-run step 1, then `madk self-check`. |
| self-check warning `optional:keyring` | Install `.[device]`, or use environment credentials (step 3). |
| enroll rejects the Agent | Entry must be `pending`, `github_user_id` must match the logged-in account, Project repo must be private. |
| Worker sees no assignment | Dispatch unpaused, outcome recorded, packet published to this Worker? Check `madk github leader-status`. |
| Git/gh probe fails in doctor | `gh auth status` in the same terminal; check proxy/credential helper (DOCTOR.md). |
