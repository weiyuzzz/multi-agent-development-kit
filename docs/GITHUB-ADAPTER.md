# GitHub Adapter MVP

The GitHub Adapter is the first real I/O layer for MADK. It connects a Leader/Worker workflow to a Project MADK Repository and the project's configured Business Repositories without introducing a mandatory third-party runtime dependency.

## 1. Responsibilities and boundaries

The adapter currently supports:

- loading and validating Project MADK configuration from a GitHub repository;
- validating repository-qualified Issue references against the configured Business Repository allowlist;
- reading Business Issues and paginated Issue comments;
- publishing Assignment Packets as machine-readable Issue comments;
- appending Ownership Events to the Project MADK Repository event log;
- persisting immutable Assignment Packet and Handoff Report JSON artifacts;
- verifying that a reported handoff checkpoint commit exists in its Business Repository and is equal to or an ancestor of the Assignment Packet's branch head;
- publishing Handoff Reports to the corresponding Issue conversation.

It does not implement a GitHub App installation flow, OAuth, webhooks, a Web dashboard, global account synchronization, quota collection, PR review/merge decisions, or remote Session wake-up.

## 2. Repository setup

The Project MADK Repository must contain one of:

- **.madk/project.yml** (requires the optional PyYAML dependency);
- **.madk/project.yaml** (requires the optional PyYAML dependency);
- **.madk/project.json** (Python standard library only).

The configuration's repositories array is the allowlist of Business Repositories. The adapter refuses Issue references outside this list and refuses to treat a Pull Request as a Business Issue.

A typical project configuration is already available at **examples/project/.madk/project.yml**.

## 3. Authentication, Agent Registry, and permissions

Write operations require two independent credentials:

1. **GitHub token** in `GITHUB_TOKEN`. The adapter first tries `GET /user` and binds a user-bound token to the immutable numeric GitHub user ID. If that endpoint is unavailable for an installation token, it tries `GET /installation` and binds the token to the numeric GitHub App installation ID. Supported token types are fine-grained PATs, OAuth/user-to-server tokens, and GitHub App installation tokens with the required repository permissions.
2. **Per-Agent MADK credential** in `MADK_AGENT_CREDENTIAL`. This random secret distinguishes MADK Agents even when multiple Codex/other platform accounts use the same GitHub user. Only its SHA-256 digest is stored in the project registry.

The project-scoped membership/identity registry lives at `.madk/agents.yml` (or `.yaml` / `.json`). It is Web/admin-owned membership state; Leaders and Workers must not edit membership or credential digests themselves.

Example structure (use real values supplied by your administrator):

~~~yaml
schema_version: "1.0"
agents:
  - agent_id: codex-leader
    account_id: codex-main-account
    github_installation_id: 12345678
    credential_sha256: "REPLACE_WITH_64_CHARACTER_SHA256"
    status: enabled
  - agent_id: codex-worker-a
    account_id: codex-worker-a-account
    github_installation_id: 12345678
    credential_sha256: "REPLACE_WITH_ANOTHER_UNIQUE_SHA256"
    status: enabled
~~~

Each Agent Registry entry must set exactly one of `github_user_id` or `github_installation_id`. Multiple Agents may share the same GitHub user ID or App installation ID because their unique per-Agent secrets distinguish them. Each Agent must have a unique credential digest. `account_id` may repeat when one platform account has more than one project Agent identity. Disabled Agents are rejected immediately.

Generate a one-time Agent secret:

~~~bash
madk github generate-agent-credential --agent-id codex-worker-a
~~~

The command prints `credential` and `credential_sha256`. Give the raw `credential` only to that Agent through its local secret/environment manager. Give the digest to the Web administrator to put in `.madk/agents.yml`. Never commit, comment, log, or share the raw credential. If it is exposed, rotate it by generating a new secret and replacing the digest.

Set credentials in the Agent's private environment (PowerShell):

~~~powershell
$env:GITHUB_TOKEN = "YOUR_USER_BOUND_GITHUB_TOKEN"
$env:MADK_AGENT_CREDENTIAL = "THE_RAW_SECRET_FOR_THIS_AGENT"
~~~

macOS/Linux:

~~~bash
export GITHUB_TOKEN="YOUR_USER_BOUND_GITHUB_TOKEN"
export MADK_AGENT_CREDENTIAL="THE_RAW_SECRET_FOR_THIS_AGENT"
~~~

GitHub token permissions should be limited to the repositories this project needs:

| Repository | Permission | Reason |
|---|---|---|
| Project MADK Repository | Contents: read and write | Read project config/registry; append events; store Session, Assignment, and Handoff artifacts |
| Business Repositories | Issues: read and write | Read Issues/comments; publish Assignment Packets and Handoff Reports |
| Business Repositories | Contents: read | Verify checkpoint commits and assigned branch heads |

Never paste a real token or Agent credential into an Issue, PR, Skill file, or shared command history. Do not distribute one Agent's MADK credential to another Agent.

**Security boundary:** the adapter derives Agent identity from the authenticated GitHub user or App installation ID plus the per-Agent secret; `--actor-id` is now only an optional assertion and must match the derived Agent. This prevents an adapter caller from impersonating another registered Agent by changing a command argument. GitHub itself does not enforce these MADK roles: anyone holding a repository write token can still bypass the adapter and call GitHub APIs directly. Do not give untrusted processes a shared write token. Strong server-enforced role separation requires a trusted broker/GitHub App service and is a later deployment step.

## 4. Project state branch

The current MVP writes the event log and immutable artifacts directly to the configured Project MADK branch through the GitHub Contents API. That branch must permit the token to write Contents.

If the default branch is protected by required PR reviews, do not weaken the repository's protection just to make this MVP work. Create a dedicated state branch (for example, madk-state) with narrowly restricted write access and pass it with --project-branch madk-state. A PR-based state writer that works with protected branches is future work.

## 5. CLI

Install the package with optional YAML support:

~~~bash
pip install -e ".[dev,yaml]"
~~~

Verify that a Business Issue belongs to the project:

~~~bash
madk github validate-issue \
  --project-repository owner/project-madk \
  --issue owner/business-repository#123
~~~

Register the current Agent Session before beginning work:

~~~bash
madk github register-session \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --session-id session-worker-a
~~~

Publish an Assignment Packet JSON file (the authenticated Agent must be the configured Leader):

~~~bash
madk github publish-assignment \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --packet assignment-packet.json
~~~

The Assignment Packet must set `created_by_leader` to the authenticated Leader and `preferred_worker_agent_id` to an enabled Agent in this project. That field is the authorization binding for the Worker that may later submit a Handoff. A Leader may be selected as Worker only when `leader.mode` explicitly enables Leader-as-Worker.

Publish a Handoff Report JSON file:

~~~bash
madk github publish-handoff \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --report handoff-report.json
~~~

A Handoff is accepted only from the assigned Worker Agent, using a registered Session owned by that Agent. The `from_session_id` in the report must match the Session registration. `--actor-id` is optional and, when supplied, is checked against the authenticated identity; it never selects the identity.

Optional connection arguments:

- **--project-branch madk-state** selects the branch containing Project MADK state. Omit to use the repository default branch.
- **--config-path .madk/project.yml** selects a non-default config path.
- **--agents-path .madk/agents.yml** selects a non-default project Agent Registry.
- **--agent-credential-env MADK_AGENT_CREDENTIAL** selects the environment variable holding the current Agent's private MADK credential.
- **--token-env MADK_GITHUB_TOKEN** reads a different environment variable.
- **--api-url https://api.github.com** selects the GitHub REST API base URL.
- **--timeout 20** sets the HTTP timeout in seconds.

The CLI accepts JSON Assignment Packets and Handoff Reports. The project config and Agent Registry may be YAML or JSON. `generate-agent-credential` does not require a GitHub token; all write commands require both credentials.

## 6. Python API

~~~python
import os

from madk_core import GitHubClient, GitHubProjectAdapter

client = GitHubClient(os.environ["GITHUB_TOKEN"])
project = GitHubProjectAdapter(
    client,
    "owner/project-madk",
    project_branch="madk-state",
)

issue = project.get_issue("owner/business-repository#123")
print(issue["title"])

result = project.publish_assignment(
    packet,
    actor_credential=os.environ["MADK_AGENT_CREDENTIAL"],
)
print(result)

session = project.register_session(
    "session-worker-a",
    actor_credential=os.environ["MADK_AGENT_CREDENTIAL"],
)
print(session)

handoff = project.publish_handoff(
    report,
    actor_credential=os.environ["MADK_AGENT_CREDENTIAL"],
)
print(handoff)
~~~

## 7. Assignment Packet comments

The adapter posts an Issue comment with a stable HTML marker and a JSON payload. The outer four-tilde fence below is only for showing the nested comment example:

~~~~markdown
<!-- madk:assignment:asg_... -->
## MADK Assignment Packet

~~~json
{ ... complete Assignment Packet ... }
~~~
~~~~

Workers can retrieve a specific packet by calling get_assignment_packet(issue_ref, assignment_id). The marker is stable across retries, so sequential retries find the existing comment instead of posting another one.

## 8. Ownership Event writes and concurrency

The event log remains append-only. The adapter:

1. reads the current event file and its Git blob SHA;
2. checks for an existing idempotency key or duplicate event ID;
3. appends the new event with the observed revision;
4. writes the new file using the SHA it just read;
5. if GitHub reports a 409/422 SHA conflict, re-reads the latest file and retries.

A retry never force-pushes. It preserves events written by another checkout and re-evaluates the current revision.

The GitHub Contents API is not a distributed transaction across multiple files and an Issue comment. Publication therefore writes in this order: Ownership Event, immutable JSON artifact, Issue comment. If a later step fails, rerunning the same operation repairs the missing artifact/comment without adding another event.

Sequential retries are idempotent. Two truly simultaneous publishers can still race between checking and posting an Issue comment because GitHub's Issue-comment endpoint does not provide an idempotency-key parameter. The Ownership Event remains the authoritative record; duplicate marker comments can be reconciled.

The current JSONL implementation has a conservative 900 KB limit because it reads and updates the event log through the GitHub Contents API. Partitioning/compaction must be implemented before a project approaches that limit.

## 9. Handoff verification

A Handoff Report is rejected unless:

- checkpoint_pushed is exactly true;
- the checkpoint value looks like a Git commit SHA;
- GitHub can retrieve that commit from the Business Repository (this remains the early validation step);
- the referenced Assignment Packet exists in the Project MADK Repository;
- the Assignment Packet project, Issue, and branch match the Handoff Report;
- GitHub can retrieve the exact assigned branch and its head commit;
- the checkpoint is equal to or an ancestor of that branch head;
- the report contains completed or remaining work, changed files, test evidence, and an ISO-8601 timestamp.

The adapter verifies ancestry with two bounded REST reads after the existing commit-existence check:

1. Read `GET /repos/{owner}/{repo}/branches/{branch}` to resolve the assigned branch head.
2. Compare `branch_head...checkpoint_commit` with GitHub's compare endpoint.

Only `identical` (same commit) and `behind` (checkpoint is an ancestor of the branch head) are accepted. `ahead` and `diverged` are rejected because the checkpoint is not contained in the assigned branch. A missing/inaccessible branch, malformed response, oversized comparison, unknown status, or GitHub API error fails closed; none is treated as successful verification.

The comparison is intentionally oriented with the assigned branch head as the base and the checkpoint as the head. Reversing those arguments would invert the meaning of `ahead` and `behind`.

## 10. Safe test strategy

All adapter tests use a fake in-memory GitHub API. They do not require a token and do not mutate any real repository. CI runs on Ubuntu and Windows with Python 3.11 and 3.12.

Before connecting a real project, use a disposable Project MADK Repository and a disposable Business Repository. Do not test write operations against a production/customer repository until repository permissions and branch protection have been reviewed.
