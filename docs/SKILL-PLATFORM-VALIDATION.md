# Leader and Worker field evidence for #29

The owner selected Mac Codex (Darwin) and cloud-codex-02 (Linux).
These are two environments of one product. Each has one recorded intake,
delivery and independent Leader acceptance. This retrospective checks the
[conformance checklist](PROTOCOL-CONFORMANCE.md) against real work. It does
not certify two products, the full protocol, or execution of today's Skill
versions on both hosts. The tasks remain extension work outside V1.

## Same checks on both environments

The [Leader plan](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7676016954)
used main `8415fc15156b6731ce2744f401d7a16ef8466726`. Both Workers reported
as JohnBrown-31243. Identify the run by the assignment, Session and commit.
The shared login proves neither account separation nor permission to overlap.

| Check | Mac · MADK-52-R23 · mac-52-8415fc | Cloud · MADK-53-R16 · cc02-53-b824fa |
| --- | --- | --- |
| Existing Issue and priority | [Leader reserved #52](https://github.com/weiyuzzz/multi-agent-development-kit/issues/52#issuecomment-7676018248) | [Leader reserved #53](https://github.com/weiyuzzz/multi-agent-development-kit/issues/53#issuecomment-7676019152) |
| Previous Active stopped before intake | [R22 stopped](https://github.com/weiyuzzz/multi-agent-development-kit/issues/52#issuecomment-7676125623) then [R23 accepted](https://github.com/weiyuzzz/multi-agent-development-kit/issues/52#issuecomment-7676132467) | [R15 stopped](https://github.com/weiyuzzz/multi-agent-development-kit/issues/53#issuecomment-7676230814) then [R16 accepted](https://github.com/weiyuzzz/multi-agent-development-kit/issues/53#issuecomment-7676233375) |
| Dedicated branch and PR to main | [#150](https://github.com/weiyuzzz/multi-agent-development-kit/pull/150) · feature/52-workspace-recovery | [#151](https://github.com/weiyuzzz/multi-agent-development-kit/pull/151) · feature/53-verify-submission |
| Pushed HEAD and stopped Worker | [Receipt](https://github.com/weiyuzzz/multi-agent-development-kit/issues/52#issuecomment-7676195099) · `3de4fca3dbb7d44493d6069330bc14fc89f0830a` | [Receipt](https://github.com/weiyuzzz/multi-agent-development-kit/issues/53#issuecomment-7676374440) · `48a4d7236a99601e219c29c0dde8439dd5ecbe85` |
| Reported suite | 1,181 passed, 2 skipped. Compared local recovery evidence twice across nine cases. | 1,188 passed, 2 skipped. Rechecked by PR number after initial drift without repeating publication. |
| Independent quality gate | Leader accepted #150 with the combined tree | Leader accepted #151 with the same gate, excluding the old R11 branch |

The [Leader review](https://github.com/weiyuzzz/multi-agent-development-kit/issues/19#issuecomment-7678266133)
explicitly accepts both PRs and reports 30 CI jobs, 1,247 Python tests and
56 Web tests. This is a batch decision, separate from GitHub review objects.
To reproduce the comparison, read the linked comments in order and run
`gh api repos/weiyuzzz/multi-agent-development-kit/pulls/150 --jq '[.head.ref,.head.sha,.base.ref,.merged_by.login]'`
and repeat for 151. Both heads matched the receipts and weiyuzzz merged both.
The counts above are historical, not reruns.

## What the records leave open

Both used manual dispatch on existing Issues. The receipts show sequencing,
but cannot prove global capacity, a priority audit, formal packet consumption,
lease release, or a persisted cross-device handoff. Neither run shows recovery
from an Unknown Session. Keep its lease held and stop takeover. Quota is
unknown. No wake-up or quota API was tested. Formal dual-device acceptance
remains tracked in [#22](https://github.com/weiyuzzz/multi-agent-development-kit/issues/22).

## Reproduced on Mac for #29

With toolkit `871dc8b`, Worker 0.2.0 and the enrolled Python 3.11 environment,
`madk github whoami` confirmed mac. The [Issue packet](https://github.com/weiyuzzz/multi-agent-development-kit/issues/29#issuecomment-7680787661)
and registered Session alone left the following read blocked with
`GitHub resource not found or inaccessible`. After the Leader restored the
packet and ownership event, the same command succeeded at `e55c3ae`.

~~~sh
madk github context --project-repository weiyuzzz/madk-cloud-leader --device mac \
  --issue 'weiyuzzz/multi-agent-development-kit#29' --assignment-id asg_42ef7aa1a4b5
~~~

Expected output includes the matching Active task and
`execution_authorized: false`. The read grants no authority. Check the
original Leader authorization separately. On a missing record, preserve the
ID and escalate to the Leader. On a changed HEAD, stop and reconcile before
retrying. These are the startup and review examples for the two Skills.

Run `python -m pytest -q tests/test_outcome_context.py tests/test_protocol_engine.py`
for offline checks of bounded context, Reserved continuation, pushed handoff
requirements and Unknown Session safety. They cannot supply missing live events.
