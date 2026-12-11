# Open Questions Before V1 Freeze

These items are intentionally not guessed in the first protocol foundation.

| Item | Why it remains open | Required decision/validation |
|---|---|---|
| Unknown Session timeout | Different platforms report status at different cadences | Define per-platform heartbeat expectations and per-project override bounds |
| GitHub App permissions | The current-adapter matrix and endpoint inventory are documented in [GITHUB-APP-PERMISSIONS.md](GITHUB-APP-PERMISSIONS.md); the live disposable-installation test and installation identity probe remain unverified | Validate the documented matrix on disposable repositories and resolve the current GET /installation identity-probe compatibility question |
| Cross-repository Sub-issues | GitHub UI/API capabilities may differ by relationship type | Verify supported GraphQL/REST operations; fall back to native links plus MADK dependency records |
| Quota adapters | Not every coding-agent platform exposes a reliable quota API | Implement only documented/readable sources; otherwise record reported/estimated/unknown |
| Session wake-up | Generic cross-session messaging is not guaranteed | Keep manual resume in V1; add platform-specific adapters only with supported APIs |
| Web authentication | Tailscale plus independent login is selected, but identity provider is not | Choose local account/password or OIDC after threat-model review |
| Windows deployment | Service runner and upgrade mechanism are not selected | Compare Windows Service, scheduled task, and local process packaging |
| Event file partitioning | One JSONL file is simplest but grows over time | Start simple; add partitioning only when measured size/checkout performance requires it |
| Global usage index reconciliation | Project repositories own lease truth; Global Registry is a projection | Define stale-index repair and webhook/reconciliation cadence during adapter implementation |
| Priority suggestion workflow | User owns official priority; Leader may suggest missing priorities | Define whether suggested priority is only a comment or a dedicated metadata field |

None of these open questions blocks testing the V0.1 state engine and Skills. They must be resolved before claiming a complete production V1.
