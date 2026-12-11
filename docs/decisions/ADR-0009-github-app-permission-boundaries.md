# ADR-0009: Least-privilege GitHub App permission boundaries

- Status: Accepted as the current-adapter baseline; live installation validation pending
- Date: 2026-12-11

## Context

The manual GitHub Adapter CLI uses user-bound tokens. A future trusted service integration may use GitHub App installation tokens with broker-verified identity metadata. The exact GitHub App permission set must be derived from concrete REST endpoints. Production V1 must not request broad organization or repository permissions by default.

## Decision

For the current adapter, use this minimum repository permission matrix:

- Project MADK Repository: Metadata read (GitHub baseline), Contents read/write.
- Business Repositories: Metadata read (GitHub baseline), Issues read/write, Contents read.

The endpoint inventory and rationale are maintained in docs/GITHUB-APP-PERMISSIONS.md.

Do not request repository Administration, Pull requests, Webhooks, Workflows, Actions, Members, or other permissions unless a newly implemented endpoint requires them. Receiving GitHub App webhook deliveries is configured through the App's event subscriptions; repository Webhooks permission is only needed if MADK later manages repository webhook objects through REST.

## Token scoping

The current manual CLI uses one GITHUB_TOKEN for both repository classes and therefore needs the combined permission set. The future trusted broker should mint separate tokens:
- Project-state token: only the Project MADK Repository ID, Contents write.
- Business-operation token: only configured Business Repository IDs, Contents read and Issues write.

Mint tokens with explicit repository IDs and permission subsets. Do not rely on defaults that inherit all installation repositories and permissions. Keep the App private key and JWT signing capability in the trusted Web service; Workers receive only short-lived scoped installation tokens plus their own MADK Agent credential.

## Identity compatibility

GitHub's authenticated-App installation lookup endpoints (including GET /app/installations/{installation_id} and GET /repos/{owner}/{repo}/installation) require an App JWT and cannot be called with an installation access token. GET /installation/repositories is available to installation tokens for repository visibility, but repository enumeration is not treated as proof of the token's installation identity.

Therefore:

- The adapter never calls GET /installation.
- User-bound tokens are identified through GET /user.
- Installation tokens are accepted by the Python adapter only when the trusted token broker supplies `broker_verified_installation_id` in-process after minting that exact token for the same installation.
- This value must never come from a CLI flag, environment variable, Agent input, or repository-controlled configuration.
- The manual CLI supports user-bound tokens only and fails closed when GET /user is unavailable.

The adapter cannot independently cryptographically verify the broker's assertion; the trust boundary is the in-process service that both mints the token and constructs the adapter. The future broker must preserve that binding and must not forward an installation ID supplied by the Worker.

## Consequences and validation

- The permission baseline is documented, not yet live-proven.
- A disposable GitHub App installation and disposable Project/Business repositories are required to verify actual endpoint permissions, token repository/permission narrowing, and the broker-to-adapter identity binding.
- The current one-token CLI is not able to enforce the future two-token boundary; that requires separate GitHubClient instances or an equivalent broker integration.
- Future endpoint additions require updating the permission matrix and the live smoke-test plan before requesting additional scopes.
