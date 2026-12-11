# ADR-0009: Least-privilege GitHub App permission boundaries

- Status: Accepted as the current-adapter baseline; live installation validation pending
- Date: 2026-12-11

## Context

The GitHub Adapter now supports authenticated user tokens and GitHub App installation tokens, but the exact GitHub App permission set had not been derived from its concrete REST endpoints. Production V1 must not request broad organization or repository permissions by default.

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

The current adapter's installation identity fallback calls GET /installation. The documented installation-token endpoint list does not include this path, while the similarly named GET /app/installations/{installation_id} endpoint is JWT-only. This path must be tested with a disposable real installation token. If unsupported, the trusted broker must supply verified installation metadata; the adapter must not trust an arbitrary caller-supplied installation ID.

## Consequences and validation

- The permission baseline is documented, not yet live-proven.
- A disposable GitHub App installation and disposable Project/Business repositories are required to verify actual access and the installation identity probe.
- The current one-token CLI is not yet able to enforce the future two-token boundary; that requires separate GitHubClient instances or an equivalent broker integration.
- Future endpoint additions require updating the permission matrix and the live smoke-test plan before requesting additional scopes.
