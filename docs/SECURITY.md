# MADK Security Baseline

## Secrets

Never commit the following to any MADK repository:

- platform passwords;
- OAuth refresh/access tokens;
- GitHub personal access tokens;
- API keys;
- browser cookies or session databases;
- private SSH keys.

Use a GitHub App for the Web service with least-privilege repository access. Workers use the authentication already available in their own execution environment. The protocol stores account identity references, not credentials.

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
