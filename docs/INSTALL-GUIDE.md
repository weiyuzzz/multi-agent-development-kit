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

In a checkout of the private Project repository:

```sh
madk init . --project-id my-project --name "My Project" \
  --leader-agent-id leader --repository OWNER/BUSINESS
madk validate-project .madk/project.json
```

Fresh projects start with dispatch **paused**; nothing is assigned until the
Leader enables outcomes and unpauses. Commit and push `.madk/` to the Project
repository. Add one `pending` registry entry per Agent (Leader and each
Worker) in `.madk/agents.json` with its verified numeric `github_user_id`
— format and rules in [DEVICE-ENROLLMENT.md](DEVICE-ENROLLMENT.md). A pending
entry cannot authenticate or receive assignments until enrolled.

## 3. Enroll Leader and Workers (one device each)

On each device, in a trusted terminal with the intended `gh` account active:

```sh
madk github enroll --project-repository OWNER/PROJECT --agent-id worker-a
madk github whoami --project-repository OWNER/PROJECT --device worker-a
```

Repeat with `--agent-id leader` on the Leader device. Headless/cloud hosts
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
  --claim --rounds 12 --interval 300
```

Auto-claim polls for this Worker's assignments, claims at most one (mutex),
and **stops before execution** for human confirmation. After confirmation the
Worker starts its session and delivers through the supervised flow:

```sh
madk start s1 --project-repository OWNER/PROJECT --device worker-a \
  --issue "OWNER/BUSINESS#12" --workspace ./issue-12
madk handoff s1 --completed "…" --remaining "…" --test "pytest" "passed"
madk submit s1 --completed "…" --test "pytest" "passed"
```

Full session/handoff/submit walkthrough: [WORKER-QUICKSTART.md](WORKER-QUICKSTART.md).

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

Merge the PR only after review. Merging alone never releases the lease.

## 7. Dashboard

Synthetic demo (no real data):

```sh
python -m madk_core.overview > index.html
python -m http.server 8765 --bind 127.0.0.1
```

Open <http://127.0.0.1:8765/>. For a real private project snapshot, inject
`GITHUB_TOKEN` from your secret store (never on the command line) and run:

```sh
python -m madk_core.overview --project-repository OWNER/PROJECT > index.html
```

Real snapshots contain private Issue/assignment references: keep them local,
never upload or share. Options and boundaries: [overview/README.md](overview/README.md).

## Troubleshooting

| Symptom | First check |
| --- | --- |
| `madk: command not found` | Virtualenv activated? Re-run step 1, then `madk self-check`. |
| self-check warning `optional:keyring` | Install `.[device]`, or use environment credentials (step 3). |
| enroll rejects the Agent | Entry must be `pending`, `github_user_id` must match the logged-in account, Project repo must be private. |
| Worker sees no assignment | Dispatch unpaused, outcome recorded, packet published to this Worker? Check `madk github leader-status`. |
| Git/gh probe fails in doctor | `gh auth status` in the same terminal; check proxy/credential helper (DOCTOR.md). |
