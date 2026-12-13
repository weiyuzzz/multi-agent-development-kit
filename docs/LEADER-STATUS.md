# Leader status

Use this from a trusted Leader terminal with the current toolkit installed.
The [GitHub adapter](GITHUB-ADAPTER.md) needs its usual user-bound GitHub
identity and private Agent credential. With both already injected, run

```sh
madk github leader-status --project-repository OWNER/PROJECT --limit 5
```

Replace OWNER/PROJECT with the private Project MADK repository. On an enrolled
device append `--device LEADER_ID` to use gh and the native credential store.
Do not supply credential values on the command line. Keep the result private
because it includes project identifiers and Issue references.

The command reads the default project branch and standard config and registry
paths. It checks the enabled Leader identity at the pinned HEAD and checks
again against the current project before printing. It uses only GET requests,
writes no cursor or cache and never grants authority to dispatch, merge or
release. Project reads require metadata and contents access. Business reads
need pull request, check run and commit status visibility. No change to App
permissions is made.

## Reading the single JSON line

- `project` and `revision` identify the project snapshot. Business PRs are
  sampled afterwards, in repository configuration order.
- `workers.items` lists registered Workers, including idle registrations,
  and any unresolved assignment owners. Rows with evidence sort first, then
  by Worker ID. `registration` is distinct from `counts`, which groups unresolved
  assignments by active, reserved, delivered and handed_off. `latest` shows the
  newest active dispatch if present, otherwise the newest unresolved one.
  Empty counts mean no outstanding assignment was found in this history.
  They cannot prove the Worker stopped or has available quota.
- `open_prs.items` contains repository-qualified PR numbers, full head SHAs and
  CI. For each SHA the command combines latest check runs with the combined
  commit status. Failure takes precedence over pending. Neutral and skipped
  checks alone do not prove success. Missing evidence, unavailable results
  or a truncated check-run page yield unknown. This does not check branch rules.
- `awaiting_review.items` shows the newest delivery and handoff events first,
  including Issue, assignment, Worker, Session and checkpoint. A PR alone
  leaves the assignment active. A matching Leader release removes the delivery.
  Handoff entries are review candidates and may include historical reports
  when a decision exists only in a comment. No comment scanning or artifact
  verification is performed. Use `madk github verify-delivery` for a formal check.
- `recent_events.items` lists newest entries first by log order, with IDs,
  type, actor and recording time. Free-form payloads, PR bodies and logs
  are excluded.

## Bounds and failures

`--limit` accepts 1 through 10, default 5, per section. The JSON line including
newline is capped at 32 KiB. Project history is replayed in full for correct
occupancy. `omitted` counts undisplayed rows. Up to ten configured business
repositories are queried, newest updates first within each. Once the global
PR limit is filled, later repositories are skipped. Check `truncated`,
`unscanned` and `unavailable` before interpreting an empty or partial list.
The command reads at most 100 latest check runs per displayed PR.

Exit 0 includes partial business results with explicit indicators. Invalid
limits, missing authorization or inconsistent project evidence fail with exit
2 and no JSON. Treat missing or stale evidence as a reason to verify the
authoritative project history before acting.

Run the offline regression suite with
`python -m pytest -q tests/test_leader_status.py tests/test_github_cli.py tests/test_delivery.py`.
