# Manual handoff on Windows, macOS and Linux

Use Python 3.11+, Git and a trusted checkout. Start agents yourself. Run the
CLI in a trusted terminal, outside the model's environment. No daemon, VPS
or new OS user is needed. Git may invoke configured helpers. Only use trusted
Git configuration and repositories. Keep sensitive files outside the workspace.

With [device enrollment](DEVICE-ENROLLMENT.md), add `--device AGENT_ID` to
authenticated GitHub commands. Use a fresh session ID after enrollment.
A device registration grants no execution rights.

## Offline rehearsal

From the toolkit repository in an activated virtual environment, run on each OS

~~~sh
python -m pip install -e ".[dev,yaml]"
python -m pytest -q tests/test_workspace.py
~~~

The rehearsal creates two fresh clones and a temporary bare repository. It
substitutes the local remote for GitHub after testing the origin check.
It exercises clean and dirty worktrees, unpublished commits, a slash in the
branch name, a report with Chinese text, new assignment IDs and a moved tip.
It needs no credentials and does not contact GitHub.

## Transfer one Issue between two devices

Use a private Project and a separate disposable Business repository for #22.
For a public Business repository the full assignment and handoff are public.
Use only synthetic data. See [live setup](LIVE-GITHUB-ACCEPTANCE.md) for
per-device identity checks and public fixture rules. For setup, sessions, authenticated
publication and recovery see [GitHub Adapter](GITHUB-ADAPTER.md).
Use the same Project branch for all operations. Examples assume its default.
Replace the paths and IDs. Keep packet and report JSON outside the business clone.

1. The Leader publishes an Active packet for Worker A. A registers a session,
   verifies authority, commits the intended work and pushes the assigned branch
   to origin. Use a standard github.com HTTPS or SSH clone URL.
2. From that business checkout, generate a **draft** using actual results.
   Repeat flags for multiple entries. Review changed files, tests and blockers
   before publishing. Do not include credentials or sensitive logs.

~~~sh
madk checkpoint --packet ../first.json --session-id worker-a-1 --output ../handoff.json --completed "Added route" --remaining "Test route" --changed-file src/api.py --test "pytest" "3 passed"
madk github publish-handoff --project-repository owner/project-madk --report ../handoff.json
~~~

3. Verify the report, event and Issue comment. Retry uncertain publication with
   the **same file**. Never regenerate a new ID to bypass a partial write.
   The Leader must verify A stopped, reconcile ownership and confirm safe release.
   Unknown means wait. Check capacity and dependencies before publishing a new
   Active packet for B with the same project, Issue and branch and a new ID.
   Record the predecessor ID and handoff ID in the Leader's Issue note.
4. B registers a new session, verifies the assignment with the Leader, downloads
   both exact artifacts from the Project repository and checks out the existing
   pushed branch in a clean clone. Only after the Leader's stop confirmation run

~~~sh
madk resume --packet ../replacement.json --report ../handoff.json --previous-stopped
~~~

5. Require local HEAD, origin and report to agree. On drift stop and reconcile
   with the Leader. Never force push or reset to pass a check. B completes the
   remaining work, pushes, opens one PR and supplies test evidence for review.

Both local commands check Git state at one instant. They do not authenticate
the packet, switch branches, acquire or release a lease, run tests on your
behalf, or prevent a later push. The flag conveys the operator's confirmation,
not proof of process termination. Do not proceed on ambiguous ownership.

## Find the correct checkout before pushing

In the actual Worker checkout or linked worktree, run the first command once.
From a different terminal under the same user and home directory, run the
second command with the full SHA reported by the Worker. Use an absolute
packet path accessible to both terminals.

~~~sh
madk workspace --packet PATH --remember
madk workspace --packet PATH --expect-commit FULL_SHA
~~~

The second command prints the checkout root even before the push. It checks
origin, branch and the requested commit locally. It never pushes, changes
directories, searches the disk or grants execution rights. Keep stdout private.
An operator can bind a known trusted path with `--workspace PATH --remember`.

Checkpoint and resume also remember the verified root after success. An
explicit --workspace takes precedence over the saved root. The current
directory is used only when neither is supplied. Packet, report and output
paths remain relative to the invoking terminal. Supply --expect-commit on
checkpoint or resume to pin the expected HEAD. Missing or mismatched checkouts
require inspection and a new binding. Separate home directories do not share
the cache. An older client or an unregistered clone cannot be discovered.

Bindings in ~/.madk/workspaces use a SHA-256 key derived from project, Issue,
assignment and Worker IDs. They follow schemas/local-workspace.schema.json.
Removing a binding forgets the path without changing Git or the assignment.
Only use trusted checkouts and keep this local directory private.
