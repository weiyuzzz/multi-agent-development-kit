# Open Questions Before V1 Freeze

These items are intentionally not guessed in the first protocol foundation.

| Item | Why it remains open | Required decision/validation |
|---|---|---|
| Unknown Session timeout | Different platforms report status at different cadences | Define per-platform heartbeat expectations and per-project override bounds |
| GitHub App permissions | The [server broker](token-broker/README.md) has offline tests. Live installation and permission checks remain open. | Verify the [permission matrix](GITHUB-APP-PERMISSIONS.md) on disposable repositories, including repository narrowing, token scope and rejection of identity overrides. |
| Cross-repository Sub-issues | Read-only native parent/child discovery is implemented; cross-owner write behavior and GraphQL installation-token authorization are not live-verified | Validate GraphQL add/remove/reparent on disposable repositories; use explicit MADK relationship/dependency records only as a documented fallback, and never infer blocked-by from parent-child hierarchy |
| Quota adapters | Not every coding-agent platform exposes a reliable quota API | Implement only documented/readable sources; otherwise record reported/estimated/unknown |
| Session wake-up | Generic cross-session messaging is not guaranteed | Keep manual resume in V1; add platform-specific adapters only with supported APIs |
| Web authentication | [OIDC pilot](web-access/ADR-001-independent-login.md) behind private HTTPS | Owner to approve production issuer, MFA, recovery and deployment |
| Windows deployment | Service runner and upgrade mechanism are not selected | Compare Windows Service, scheduled task, and local process packaging |
| Global usage index reconciliation | Project repositories own lease truth; Global Registry is a projection | Define stale-index repair and webhook/reconciliation cadence during adapter implementation |
| Priority suggestion workflow | User owns official priority; Leader may suggest missing priorities | Define whether suggested priority is only a comment or a dedicated metadata field |

None of these open questions blocks testing the V0.1 state engine and Skills. They must be resolved before claiming a complete production V1.
