# Open Questions by Release Scope

Use the [release checklist](RELEASE-PREP.md) for supervised V1 and the [roadmap](ROADMAP.md) for later milestones. The questions below separate current operating limits from deployment decisions.

## Supervised V1

| Topic | Current boundary | What to verify |
| --- | --- | --- |
| Unknown Session | A stale heartbeat cannot establish that a Worker stopped. | Record heartbeat timing, clock skew and reconnection behavior in the [two-device checks](V1-DEVICE-ACCEPTANCE.md). Keep the lease until the Leader verifies release. |
| Quota | Dispatch uses registered quota. Estimates are advisory. | Keep missing observations unknown. The [desktop quota view](v3-desktop/D02.zh-CN.md) has separate V3 acceptance criteria. |
| Session wake-up | V1 supports manual resume. | Keep [opt-in automation](AUTO-DELIVERY.zh-CN.md) separate. Verify platform support before claiming remote wake-up. |
| Sub-issues | The [collaborator drill](SUB-ISSUE-LIVE-VALIDATION.md) covered same-repository writes. | Document that limit for the candidate. Use explicit dependencies for scheduling, independently of the parent/child hierarchy. |

## V2 deployment and administration

| Topic | Available evidence | Open decision or validation |
| --- | --- | --- |
| GitHub App | The [broker](token-broker/README.md) has offline tests. | Verify the [permission matrix](GITHUB-APP-PERMISSIONS.md), repository narrowing and rejection of identity overrides on approved disposable repositories. Check installation-token authorization and cross-owner add, remove and reparent behavior separately. |
| Web authentication | [OIDC pilot](web-access/ADR-001-independent-login.md) behind private HTTPS | Obtain owner approval for the production issuer, MFA, recovery and deployment. Verify role isolation and revocation with real organization roles. |
| Global usage index | [Registry Sync](registry-sync/README.md) supports backfill, foreground polling and freshness checks against the highest observed revision. Project repositories own lease history. | Decide how to schedule hosted reconciliation. Verify stale-index alerts, recovery and suspension across all participating projects. |
| Windows deployment | The [local synchronization host](sync-host/README.md) can run as a local process. | Decide how to run and upgrade a hosted instance. Compare a Windows service, a scheduled task and local packaging. |

## Priority suggestions

The owner sets official priorities. Decide whether to record Leader suggestions in a comment or in separate metadata. Suggestions cannot change the official priority.
