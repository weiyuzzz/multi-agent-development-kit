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

## 3. Authentication and permissions

The adapter reads a token from an environment variable. It never writes the token into project files, event payloads, comments, or logs.

For one token to operate on both repository types, grant only the required repository permissions:

| Repository | Permission | Reason |
|---|---|---|
| Project MADK Repository | Contents: read and write | Read project config; append events; store assignment and handoff artifacts |
| Business Repositories | Issues: read and write | Read Issues/comments; publish Assignment Packets and Handoff Reports |
| Business Repositories | Contents: read | Verify the checkpoint commit and read the assigned branch head |

A fine-grained PAT can be used for the first manual test. A GitHub App with least-privilege installation permissions is the intended later production integration. Do not use a broad personal token where a narrowly scoped token is available.

Set the token in the shell rather than a committed file:

PowerShell:

~~~powershell
$env:GITHUB_TOKEN = "YOUR_TOKEN"
~~~

macOS/Linux:

~~~bash
export GITHUB_TOKEN="YOUR_TOKEN"
~~~

Never paste a real token into an Issue, PR, Skill file, or command history that is shared with other users.

The actor ID supplied through --actor-id is caller-provided audit metadata. The MVP does not cryptographically bind it to the GitHub token identity or enforce Leader/Worker roles at the API boundary. GitHub token permissions are the actual write authorization boundary. Treat the token as a trusted credential: do not distribute a shared write token to untrusted agents. Role-scoped GitHub App authentication and actor binding are future work.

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

Publish an Assignment Packet JSON file:

~~~bash
madk github publish-assignment \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --packet assignment-packet.json \
  --actor-id leader-agent
~~~

Publish a Handoff Report JSON file:

~~~bash
madk github publish-handoff \
  --project-repository owner/project-madk \
  --project-branch madk-state \
  --report handoff-report.json \
  --actor-id worker-agent
~~~

Optional connection arguments:

- **--project-branch madk-state** selects the branch containing Project MADK state. Omit to use the repository default branch.
- **--config-path .madk/project.yml** selects a non-default config path.
- **--token-env MADK_GITHUB_TOKEN** reads a different environment variable.
- **--api-url https://api.github.com** selects the GitHub REST API base URL.
- **--timeout 20** sets the HTTP timeout in seconds.

The CLI accepts JSON Assignment Packets and Handoff Reports. The project config may be YAML or JSON.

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

result = project.publish_assignment(packet, actor_id="leader-agent")
print(result)

handoff = project.publish_handoff(report, actor_id="worker-agent")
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
