# One Issue across two devices

Use an enrolled host with MADK installed with the device extra, an unlocked native
credential store, and Git and gh access to GitHub. Check both use the intended
account. Keep credentials on the host. These commands do not change proxy or Git settings.
Run each line separately in PowerShell, macOS Terminal or a Linux shell.
Replace the example names and results with your own.

## Start on device A

The Leader must publish an Active assignment and prepare a dedicated remote
branch with no PR history. Use a fresh session ID for each assignment.

```sh
madk start s1 --project-repository owner/project --device worker-a --issue "owner/business#12" --workspace ./issue-12
```

Start registers the session and checks the assigned branch. Choose a new path
or an existing trusted, clean checkout at the remote tip. If omitted, MADK
clones into the session directory. Work only in the printed workspace after
Leader authorization. Start does not grant a lease, launch an agent or isolate code.

## Hand off

Commit locally and run the tests yourself. Preview the report first.

```sh
madk handoff s1 --completed "Added greeting" --remaining "Add tests" --test "Manual check" "Passed"
```

Review the full diff against the assignment, including every commit being pushed.
Check for secrets in files and evidence. Replace FULL_SHA with the complete
checkpoint_commit from the preview. This publishes to GitHub.

```sh
madk handoff s1 --completed "Added greeting" --remaining "Add tests" --test "Manual check" "Passed" --publish FULL_SHA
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
Use the new preview's full commit for the second line.

```sh
madk submit s2 --completed "Added greeting tests" --test "python -m unittest" "4 passed"
madk submit s2 --completed "Added greeting tests" --test "python -m unittest" "4 passed" --publish FULL_SHA
```

The PR targets the current default branch recorded at start. Its description
includes the evidence you supply. MADK does not run the reported tests,
release a lease or merge. Stop and give the PR link to the Leader.

## Interrupted operations

Keep the session directory under ~/.madk/runs/ (named by the SHA-256 of
the session ID). It holds the local context, assignment packet, any incoming
report and the approved delivery data. Keep these files private and intact.
Only sessions started here have this context. For a lost response retry
the identical command on the same device. A push may already have succeeded.
If the assignment, remote branch, PR or evidence differs, stop and ask the
Leader to reconcile. Never force push to recover.
