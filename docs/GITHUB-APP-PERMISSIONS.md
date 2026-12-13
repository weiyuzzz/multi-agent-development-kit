# GitHub App Permission Matrix

- Status: Proposed minimum permission set for the current GitHub Adapter.
- Scope: Existing GitHubClient and GitHubProjectAdapter REST calls only.
- V1 field evidence: [collaborator GraphQL round trip](SUB-ISSUE-LIVE-VALIDATION.md).
- App installation validation: deferred until after V1. The REST minima remain proposed.

This document is an endpoint-derived permission contract, not a claim that a hosted GitHub App broker or production installation flow already exists.

## Which identity is acting?

| Boundary | Authority | Evidence needed |
| --- | --- | --- |
| GitHub App | The App authenticates as itself with a JWT for App operations. An installation grants access to selected repositories within approved permissions. | Administrator-confirmed installation, selected repositories and grants. A JWT alone does not exercise installation repository permissions. |
| Repository collaborator | A human account has repository access through its role and applicable policies. | Verify the signed-in user, repository access and observed operation. This run used JohnBrown-31243 on synthetic Issues only. |
| Token presented to the API | A user-bound token acts for its user within its grants. An installation token acts for its installation within its minted repository and permission limits. | Record the credential type and sanitized scope evidence. A token string is neither a MADK Agent ID nor proof of the installation that minted it. |

MADK device authentication separately binds the Worker to the project.
It does not confer GitHub App permissions. Do not substitute a successful
collaborator request for an installation test, or infer token scope from
repository role alone.

## 1. Minimum repository permissions

| Repository type | Metadata | Contents | Issues | Purpose |
|---|---|---|---|---|
| Project MADK Repository | Read (GitHub baseline) | **Read and write** | None | Read project configuration and Agent Registry; read/write Sessions, event manifest/partitions, immutable Assignment/Handoff artifacts, and snapshots. |
| Business Repositories | Read (GitHub baseline) | **Read** | **Read and write** | Read Issues/comments; publish Assignment/Handoff comments; verify checkpoint commits, assigned branch heads, and commit ancestry. |

GitHub App installations have repository-scoped permissions. Metadata read is the baseline repository permission. The matrix above is the minimum required by the current adapter's repository operations:

- Project MADK state is stored through the Contents API, so the Project MADK Repository needs Contents read/write.
- Business Issue lookup and comment publication use the Issues API, so Business Repositories need Issues read/write.
- Handoff verification reads commits, branches, and compare results, so Business Repositories need Contents read.
- The current adapter does not need Business Repository Contents write.

Do not grant repository Administration, Pull requests, Webhooks, Workflows, Actions, Members, or other permissions for the current adapter. Add a permission only when a new, reviewed endpoint requires it.

## 2. Current endpoint inventory

The following inventory was checked against the current adapter implementation and GitHub's official GitHub App permission reference.

| Adapter operation | REST endpoint | Repository | Minimum permission |
|---|---|---|---|
| Load project configuration, Agent Registry, event manifest/partitions, Sessions, Assignment/Handoff artifacts, snapshots | GET /repos/{owner}/{repo}/contents/{path} | Project MADK | Contents: read |
| Create/update the project state files listed above | PUT /repos/{owner}/{repo}/contents/{path} | Project MADK | Contents: write |
| Resolve a repository-qualified Business Issue and reject PRs | GET /repos/{owner}/{repo}/issues/{issue_number} | Business | Issues: read |
| List all pages of Issue comments and reconcile markers | GET /repos/{owner}/{repo}/issues/{issue_number}/comments | Business | Issues: read |
| Publish Assignment Packet and Handoff Report comments | POST /repos/{owner}/{repo}/issues/{issue_number}/comments | Business | Issues: write |
| Verify checkpoint commit existence | GET /repos/{owner}/{repo}/commits/{ref} | Business | Contents: read |
| Resolve the assigned branch head | GET /repos/{owner}/{repo}/branches/{branch} | Business | Contents: read |
| Verify checkpoint ancestry | GET /repos/{owner}/{repo}/compare/{basehead} | Business | Contents: read |
| Read a sub-issue's parent | GET /repos/{owner}/{repo}/issues/{issue_number}/parent | Business | Issues: read |
| List an Issue's sub-issues | GET /repos/{owner}/{repo}/issues/{issue_number}/sub_issues | Business | Issues: read |

The adapter calls GET /user to bind user-bound tokens to the authenticated numeric GitHub user ID. If that endpoint returns 403/404 for an installation token, identity is accepted only when the adapter was constructed by the trusted token broker with the matching `broker_verified_installation_id`. This metadata is supplied in-process after the broker mints that exact token; it is not a GitHub REST identity probe and is not a repository data permission.

**Installation identity boundary:** GitHub documents the authenticated-App installation lookup endpoints (including GET /app/installations/{installation_id} and GET /repos/{owner}/{repo}/installation) as JWT-only; installation access tokens cannot use them. GET /installation/repositories is available to an installation token for repository visibility, but MADK does not treat repository enumeration as proof of an installation ID. The unsupported GET /installation fallback has been removed. Manual CLI Agent-authenticated writes support user-bound tokens only; installation-token writes require the trusted broker to pass the exact installation ID in the adapter's in-process `broker_verified_installation_id` context. Read-only commands still depend on the permissions of the specific GitHub endpoint they call. Never accept this ID from CLI flags, environment variables, Agent input, or repository configuration.

## 3. Installation and token scoping

Install the GitHub App on **selected repositories**, not every repository in an organization, unless the product explicitly needs organization-wide access. The selected set should contain only:

- the relevant Project MADK Repository; and
- the Business Repositories listed in that project's allowlist.

GitHub installation access tokens can be narrowed to a repository subset and a permission subset when they are minted. If the repository list or permissions are omitted, the token inherits the installation's full repository access and granted permissions. A token cannot receive a permission that the App installation itself was not granted. Installation tokens expire after one hour.

### Current manual adapter limitation

The current CLI uses one GITHUB_TOKEN for both the Project MADK Repository and Business Repositories. A single token therefore needs the combined permissions shown in the matrix. That means the token may carry Contents write while it is also used against Business Repositories, even though the Business Repository operations only need Contents read.

### Recommended future broker design

The hosted Web/token broker should mint separate, explicitly narrowed installation tokens:

| Token | Repository selection | Token permissions |
|---|---|---|
| Project-state token | One Project MADK Repository ID | Contents: write |
| Business-operation token | Only the configured Business Repository IDs | Contents: read; Issues: write |

The App installation must be granted the superset of those permissions, but each minted token should receive only the permissions and repository IDs needed for its job. Refactor the adapter to use separate clients/tokens before claiming this narrower runtime boundary. Do not give every Worker a shared, broad installation token and assume the MADK client-side role check is a server-enforced security boundary.

The App private key and JWT signing capability belong only in the trusted Web/token broker. Agents should receive short-lived installation tokens with the smallest practical repository/permission scope, plus their unique MADK Agent credential. Never persist raw tokens or private keys in project files, Issues, PRs, logs, or Skills.

## 4. Webhook and future-feature boundaries

Receiving GitHub App webhook deliveries is configured through the GitHub App's event subscriptions and webhook URL/secret. The current adapter does not create or manage repository webhook objects through the repository Hooks REST API, so it does not need the repository Webhooks permission.

If a future component creates, reads, updates, or deletes repository webhook objects through REST, add Webhooks read/write only to that component and only on the repositories where it operates.

The following future features are outside this matrix and must have their own endpoint/permission review before implementation:

- PR review, merge, or branch-management operations;
- repository creation or repository settings changes;
- organization membership and account administration;
- repository webhook management through REST;
- Actions/Workflow inspection or dispatch;
- Global Registry synchronization and Web administration.

Do not pre-grant those scopes merely because they appear on the V1/V2 roadmap.

## 5. Disposable-installation validation checklist

Keep three decisions separate. The administrator selects repositories and
grants the App a permission ceiling. The broker narrows each installation
token to the operation and repository set. MADK independently checks the
Agent's assignment and role. A collaborator's successful GraphQL write
proves none of these installation controls. Do not expand the REST matrix
based on that result.

After V1, record positive and excluded-operation results separately for
each token profile in section 3. For GraphQL, record both HTTP status and
any response errors, then verify both ends of each relationship. Start
within one repository. Test same-owner repositories, different owners and
organizations only where each target is explicitly approved and visible.
Keep untested cases open.

This live validation requires an administrator-created test GitHub App and two disposable repositories. It has not been performed as part of the current documentation-only task.

1. Create a test Project MADK Repository and a test Business Repository. Do not use production/customer repositories.
2. Configure a test GitHub App with Metadata read, Contents read/write, and Issues read/write. Install it on only those two repositories.
3. Mint an installation token explicitly restricted to those repository IDs and permissions.
4. Verify Project MADK configuration and event/artifact Contents reads, then perform an isolated write on a temporary test branch.
5. Verify Business Issue and comment reads, then post a clearly marked test comment to a disposable Issue.
6. Verify commit, branch, and compare reads used by Handoff ancestry validation.
7. Mint a deliberately narrower token and confirm the excluded repository and write operations are denied. Do not broaden permissions just to make a failing test pass.
8. Record the exact endpoint, response status, installation repository selection, granted token permissions, and any X-Accepted-GitHub-Permissions response header. Never record the token itself.
9. For the future broker path, verify that the installation ID passed to `broker_verified_installation_id` is the same ID used when minting that exact installation token. Confirm the value comes only from trusted broker state and cannot be overridden by an Agent, CLI flag, environment variable, or repository file. Do not attempt to identify the installation through GET /installation.

## 6. Diagnosing permission failures

GitHub REST responses can include X-Accepted-GitHub-Permissions, which identifies the permission set accepted by an endpoint. When a request fails:

- inspect the endpoint and the response's accepted-permissions header;
- verify that the App installation includes the target repository;
- verify that the token was minted with the needed repository IDs and permission subset;
- distinguish missing installation access, missing token permission, branch protection, and repository policy failures;
- do not respond by granting broad Administration or organization permissions without an endpoint-specific reason.

Never log the Authorization header, raw installation token, App private key, or MADK Agent credential.

## 7. Official references

- [Permissions required for GitHub Apps](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps)
- [Endpoints available for GitHub App installation access tokens](https://docs.github.com/en/rest/authentication/endpoints-available-for-github-app-installation-access-tokens)
- [Authenticating as a GitHub App installation](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation)
- [Generating an installation access token](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app)
