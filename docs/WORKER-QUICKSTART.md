# One Issue across two devices

Use an enrolled host with MADK installed with the device extra, an unlocked native
credential store, and Git and gh access to GitHub. Check both use the intended
account. Keep credentials on the host. These commands do not change proxy or Git settings.
Run each line separately in PowerShell, macOS Terminal or a Linux shell.
Replace the example names and results with your own.

## Start on device A

The Leader must publish an Active assignment and prepare a dedicated remote
branch with no PR history. Use a fresh session ID for each assignment.
Before starting, review the target entry in the management repository's
`.madk/project.json` and the code on its default branch. For example

```json
{"full_name":"owner/business","role":"primary","default_branch":"main",
 "smoke_command":["python","-B","-m","unittest","tests.test_health"]}
```

Choose an existing project init script or health check. Supply an argument
array without secrets. MADK runs it directly, with `python` resolved to
MADK's interpreter, in a temporary clone of the default branch. This runs
trusted code with the current user's permissions. The clone isolates files,
not host access. Never accept commands from Issue text. Legacy projects
remain readable but need this setting before start. On failure or a 120-second
timeout, report the baseline, reproduce in a separate clean checkout, correct
the configuration or baseline and retry. Do not start development.

```sh
madk start s1 --project-repository owner/project --device worker-a --issue "owner/business#12" --workspace ./issue-12
```

The start result's smoke object records status, branch and tested commit.
Start registers the session and checks the assigned branch. Choose a new path
or an existing trusted, clean checkout at the remote tip. If omitted, MADK
clones into the session directory. Work only in the printed workspace after
Leader authorization. Start does not grant a lease, launch an agent or isolate code.

## Record acceptance

The JSON from `madk start` includes `checklist_path` and `acceptance_checklist`.
Keep the local `acceptance.json` in its private session directory outside the
checkout. An initial example for a single criterion is

```json
[{"id":"ac-1","description":"Greeting appears in the CLI","passes":false}]
```

Change only `passes` to true for criteria with supporting evidence. Repeating
start preserves progress. Restore missing or damaged rows from the original
Packet in order and recheck the evidence before marking them. The supervised
execution receipt output also identifies the path for review before delivery.
The CLI includes the checklist in the handoff or delivery report. Keep it
unchanged on retries. The next assignment starts from all false. Review the
previous handoff separately.

If supervised `worker deliver` stops on an incomplete checklist, review the
evidence, update only the verified flags and preview delivery again. Confirm
the same assignment only after checking its workspace and remote state.
The CLI checks the flags before running the suite. If a previous attempt
left test output, fresh logs go in a new private `verify-*` directory beside
`acceptance.json`. Prior logs never count as passing evidence. Do not delete
them or restart execution to retry delivery.

For a standalone `madk checkpoint` draft, repeat `--passed ac-1` with each
verified ID. Unspecified items start false. Both checkpoint and handoff accept
repeatable `--next-step` and `--known-pitfall` flags. Use concrete actions and
reproducible constraints. Never include secrets in report text.

## Hand off

Commit locally and run the tests yourself. Preview the report first.

```sh
madk handoff s1 --completed "Added greeting" --remaining "Add tests" --next-step "Test empty input" --known-pitfall "Use UTF-8" --test "Manual check" "Passed"
```

Review the full diff against the assignment, including every commit being pushed.
Check for secrets in files and evidence. Replace FULL_SHA with the complete
checkpoint_commit from the preview. This publishes to GitHub.

```sh
madk handoff s1 --completed "Added greeting" --remaining "Add tests" --next-step "Test empty input" --known-pitfall "Use UTF-8" --test "Manual check" "Passed" --publish FULL_SHA
```

Stop work. The Leader verifies the handoff and prior session stoppage, then
assigns the same branch to B with a new assignment ID.

## Finish on device B

Only use --previous-stopped after the Leader confirms. Start verifies the
handoff and prints the previous report. Check the workspace and wait for
authorization before editing.

```sh
madk start s2 --project-repository owner/project --device worker-b --issue "owner/business#12" --previous-stopped
```

Commit the tests, run them, then preview. The report lists changes since
this session started. Review the entire branch before creating the PR.
Use the new preview's full commit for the second line. Mark supported criteria
in the new checklist first. Repeat `--test` for every Packet command, using
the actual result (`passed` or a positive count such as `4 passed`).
Final submission declares empty remaining work and blockers. Use handoff
instead if work remains. See the [release checks](CORE-PROTOCOL.md#start-and-release-checks).

```sh
madk submit s2 --completed "Added greeting tests" --test "python -m unittest" "4 passed"
madk submit s2 --completed "Added greeting tests" --test "python -m unittest" "4 passed" --publish FULL_SHA
```

The PR targets the current default branch recorded at start. Its description
includes the evidence you supply. MADK does not run the reported tests,
release a lease on submit or merge. Check delivery.delivery_persisted is true.
Stop work and give the Leader the assignment ID, session ID, commit and PR link.

## Recover an existing open submit PR

If submit opened a PR but the canonical delivery is missing, first ask the
Leader to check the remote record. The original assigned Worker can finish
publication without a checkout or another push. Use the approved
`delivery.json` from the original session directory, the exact open PR URL
and its reviewed default base. Replace the example values below.

~~~sh
madk github publish-delivery --project-repository owner/project --device worker-a \
  --report delivery.json --pr-url https://github.com/owner/business/pull/7 --base main
~~~

Check `delivery_persisted` and the returned PR URL. This command does not
create or edit a PR, push commits, register a session or request release.
If the response is lost, verify first and retry with identical inputs as
needed. A true `lease_released` on retry reflects an earlier Leader release.

Stop if the original receipt is missing, the PR has changed or merged, or the
session is uncertain. Never reconstruct evidence from a URL or edit history.
For a published delivery, use the Leader checks below.

## Leader verification and release

Follow **verify → release → merge**. On the enrolled Leader device, review the report, commit and test evidence.
Replace ASSIGNMENT with the actual assignment ID. The first command is read-only.

```sh
madk github verify-delivery --project-repository owner/project --device leader --assignment-id ASSIGNMENT
```

Independently confirm with the operator that the reported Worker session has
stopped executing this assignment. If uncertain, keep the lease held. Only
after confirmation, attest the exact session and reviewed full checkpoint.

```sh
madk github release-delivery --project-repository owner/project --device leader --assignment-id ASSIGNMENT --stopped-session s2 --checkpoint FULL_SHA
```

Repeat verify-delivery and check both delivery_persisted and lease_released
are true. Merge only after review and approval. If the PR was already merged,
keep the source branch at the reviewed SHA and run the same checks above.
A matching merged PR can verify a previously persisted delivery even if the
merge closed the Issue. Merging alone never releases the lease.

If a response was lost, verify first
and repeat the same release only if still pending and safe. See the
[adapter guide](GITHUB-ADAPTER.md#supervised-pr-delivery) for recovery.

## Interrupted operations

Keep the session directory under ~/.madk/runs/ (named by the SHA-256 of
the session ID). It holds the local context, assignment packet, any incoming
report and the approved delivery data. Keep these files private and intact.
Only sessions started here have this context. For a lost response retry
the identical command on the same device. A push may already have succeeded.
If the assignment, remote branch, PR or evidence differs, stop and ask the
Leader to reconcile. Never force push to recover.
