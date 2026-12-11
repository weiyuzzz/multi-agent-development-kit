# MADK Security Baseline

## Secrets

Never commit the following to any MADK repository:

- platform passwords;
- OAuth refresh/access tokens;
- GitHub personal access tokens;
- API keys;
- browser cookies or session databases;
- private SSH keys.

Use a GitHub App for the Web service with least-privilege repository access. Workers use short-lived, repository-scoped installation tokens issued by a trusted broker when that service exists. The protocol stores account identity references, not credentials. The current manual CLI still uses one combined-scope GITHUB_TOKEN; it is not a server-enforced role boundary. See [GitHub App Permission Matrix](GITHUB-APP-PERMISSIONS.md).

## Project isolation

- Global Registry is private and Web-admin-only for writes.
- Project Leaders receive only their Project MADK Repository and project-scoped quota snapshots.
- A Leader must not receive another project's names, tasks, Session IDs, handoff reports, or ownership history.
- A project snapshot contains only accounts that are members of that project.

## Network

The first Web deployment is on Windows and is reachable remotely through the user's existing Tailscale network. Tailscale membership is not a replacement for Web authentication. Do not expose the administrative service directly to the public Internet.

## Audit

Account lifecycle, membership changes, Leader changes, assignment changes, lease release, and quota observations must be auditable. Event history is append-only. Dashboard caches may be rebuilt and must not be treated as authorization sources.

## Human confirmation

Unknown Sessions do not release leases. A replacement Worker must not write to a branch while the original Session may still be active. Leader-authored PRs require user review.


## GitHub App token boundaries

- Install the App only on the Project MADK Repository and the project's allowlisted Business Repositories.
- Current adapter minimum: Project MADK Contents read/write; Business Issues read/write and Contents read; Metadata read is the GitHub baseline.
- Keep the App private key/JWT signing capability in the trusted Web/token broker, never in Worker environments.
- Bind an installation token to its installation ID inside the trusted broker at mint time; only that broker may pass the matching ID through the adapter's in-process `broker_verified_installation_id` context. Never accept it from CLI flags, environment variables, Agent input, or repository configuration. The manual CLI supports user-bound tokens only.
- Mint installation tokens with explicit repository IDs and permission subsets. Tokens expire after one hour; refresh them server-side.
- The future broker should separate Project-state and Business-operation tokens. The current single-token CLI cannot enforce that separation yet.
- MADK Agent credentials remain distinct from GitHub installation tokens. A token's repository permissions do not replace the adapter's Leader/Worker authorization checks.
