# GitHub Adapter MVP

The GitHub Adapter is the first real I/O layer for MADK. It connects a Leader/Worker workflow to a Project MADK Repository and the project's configured Business Repositories without introducing a mandatory third-party runtime dependency.

## 1. Responsibilities and boundaries

The adapter currently supports:

- loading and validating Project MADK configuration from a GitHub repository;
- validating repository-qualified Issue references against the configured Business Repository allowlist;
- reading Business Issues and paginated Issue comments;
- reading native parent/Sub-issue relationships across configured Business Repositories, with repository-qualified references and allowlist validation;
- publishing Assignment Packets as machine-readable Issue comments;
- appending Ownership Events to the Project MADK Repository event log;
- [reading a bounded Leader status summary](LEADER-STATUS.md) without modifying project state;
- [polling for personal assignments or Leader delivery notices](DISPATCH-WATCH.md) without claiming work;
- persisting immutable Assignment Packet and Handoff Report JSON artifacts;
- verifying that a reported handoff checkpoint commit exists in the assigned delivery repository and is equal to or an ancestor of the Assignment Packet's branch head;
- publishing Handoff Reports to the corresponding Issue conversation.

It does not implement native Sub-issue relationship writes, a hosted GitHub App installation flow or token broker, OAuth, webhooks, a Web dashboard, global account synchronization, quota collection, PR review/merge decisions, or remote Session wake-up. Live disposable-repository validation of the current permission matrix and multi-Agent workflow is still pending.

## 2. Repository setup

The Project MADK Repository must contain one of:

- **.madk/project.yml** (requires the optional PyYAML dependency);
- **.madk/project.yaml** (requires the optional PyYAML dependency);
- **.madk/project.json** (Python standard library only).

The configuration's repositories array is the allowlist of Business Repositories. The adapter refuses Issue references outside this list and refuses to treat a Pull Request as a Business Issue.

A typical project configuration is already available at **examples/project/.madk/project.yml**.

## 3. Authentication, Agent Registry, and permissions

Write operations require two independent credentials:

1. **GitHub token** in `GITHUB_TOKEN`. The manual CLI calls `GET /user` and binds a user-bound token to the immutable numeric GitHub user ID. The manual CLI supports user-bound tokens (for example, fine-grained PATs and OAuth/user-to-server tokens). It does not try `GET /installation`: GitHub's authenticated-App installation lookup endpoints require an App JWT and cannot identify an installation from an installation access token.
2. **Per-Agent MADK credential** in `MADK_AGENT_CREDENTIAL`. This random secret distinguishes MADK Agents even when multiple Codex/other platform accounts use the same GitHub user. Only its SHA-256 digest is stored in the project registry.

The project-scoped membership/identity registry lives at `.madk/agents.yml` (or `.yaml` / `.json`). It is Web/admin-owned membership state; Leaders and Workers must not edit membership or credential digests themselves.

Example structure (use real values supplied by your administrator):

~~~yaml
schema_version: "1.0"
agents:
  - agent_id: codex-leader
    account_id: codex-main-account
    github_user_id: 12345678
    credential_sha256: "REPLACE_WITH_64_CHARACTER_SHA256"
    status: enabled
  - agent_id: codex-worker-a
    account_id: codex-worker-a-account
    github_user_id: 12345678
    credential_sha256: "REPLACE_WITH_ANOTHER_UNIQUE_SHA256"
    status: enabled
~~~

Each Agent Registry entry must set exactly one of `github_user_id` or `github_installation_id`. The manual CLI path uses `github_user_id`. The `github_installation_id` field is reserved for a trusted service integration that constructs the adapter with the matching broker client; do not pass an installation ID through CLI flags, environment variables, Agent input, or repository-controlled data. Multiple Agents may share the same identity because their unique per-Agent secrets distinguish them. Each Agent must have a unique credential digest. `account_id` may repeat when one platform account has more than one project Agent identity. Disabled Agents are rejected immediately.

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

The minimum repository permission matrix is:

- Project MADK Repository: Metadata read (GitHub baseline), Contents read/write.
- Business Repositories: Metadata read (GitHub baseline), Issues read/write, Contents read.

The exact endpoint inventory, token narrowing strategy, future-scope exclusions, disposable-repository test plan, and trusted installation-identity boundary are documented in [GitHub App Permission Matrix](GITHUB-APP-PERMISSIONS.md). Do not grant repository Administration, Pull requests, Webhooks, Workflows, Actions, or Members permissions to the current adapter.

The manual CLI uses one user-bound GITHUB_TOKEN with combined permissions. The [server broker](token-broker/README.md) routes project and business operations through separately scoped installation tokens. The trusted host must return only filtered operation results to Workers. Live validation is pending.

Never paste a real token or Agent credential into an Issue, PR, Skill file, or shared command history. Do not distribute one Agent's MADK credential to another Agent.

**Security boundary:** the adapter derives Agent identity from the authenticated GitHub user or trusted broker-verified App installation ID plus the per-Agent secret; `--actor-id` is only an optional assertion and must match the derived Agent. The adapter rejects standalone installation IDs. Use the [trusted server router](token-broker/README.md) in process. Without that broker context, an installation token fails closed before MADK state is written. GitHub itself does not enforce these MADK roles: anyone holding a repository write token can still bypass the adapter and call GitHub APIs directly. Do not give untrusted processes a shared write token. Strong server-enforced role separation requires a trusted broker/GitHub App service and is a later deployment step.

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

### Delivery in a different repository

The Leader can add an optional `delivery_repository` to the Assignment Packet.
For example, include these fields in the full packet for an Issue in a
business repository and a change in the Project MADK repository:

~~~json
{
  "issue_ref": "owner/business#160",
  "delivery_repository": "owner/project-madk",
  "branch": "ops/160-workflows"
}
~~~

Keep the Issue in a configured business repository. Assignment and handoff
comments stay there. The delivery target must be a configured business
repository or the Project MADK repository itself. Use its GitHub `owner/name`
and grant the operator appropriate access separately. Only use names suitable
for publication on the Issue.

The assignment.created event records an explicit target. Use the same target
on replacement assignments. Workspace origin checks, checkpoint lookup, branch
ancestry, transfer and supervised PR checks use the assigned repository.
The Worker must not supply an override in the Handoff Report. A missing commit,
wrong branch or failed compare blocks publication without trying other repositories.

Omission preserves the Issue repository default. Upgrade participating clients
before dispatching across repositories. Old clients may still look up the SHA
in the Issue repository and receive HTTP 422. Do not edit a historical packet
or replay its handoff to change the target.

### Handoff publication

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
- **--api-url https://api.github.com** selects the trusted HTTPS GitHub REST API base URL. Use the canonical endpoint without embedded credentials, query or fragment. The default REST transport rejects redirects.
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

The immutable artifact in the Project MADK Repository is the canonical packet payload. The get_assignment_packet(issue_ref, assignment_id) method reads that artifact, verifies the corresponding assignment.created Ownership Event, and checks the Issue marker projection. A missing comment does not hide a successfully recorded artifact after a partial publication failure. Duplicate or conflicting marker comments cause reads to fail closed and direct the caller to reconciliation.

The same rule applies to Handoff Reports: get_handoff_report(handoff_id) reads the immutable artifact, verifies the corresponding assignment.handed_off event, and checks the marker comments on the referenced Issue.

## 8. Issue comment publication and reconciliation

### Authority and write order

Assignment/Handoff publication writes three resources in this order:

1. **Ownership Event** — authoritative audit record that the lifecycle transition occurred.
2. **Immutable JSON artifact** — canonical complete payload, keyed by Assignment or Handoff ID in the Project MADK Repository.
3. **Issue comment** — human-facing projection with a stable marker and JSON body. It is not an authority and can be recreated from the artifact.

This ordering supports safe retry after partial failure. If event append succeeds but artifact creation fails, the retry reuses the event idempotency key. If the artifact succeeds but comment publication fails or the POST response is lost, the retry reuses the same immutable artifact and scans for the stable marker before posting. Reusing an ID with a different event or artifact payload fails with a conflict.

### Duplicate and conflicting markers

Before creating a comment, the adapter scans all pages of Issue comments for the exact marker and parses its JSON payload. JSON objects are compared canonically, so whitespace or Markdown heading differences do not create a false conflict.

After POST, the adapter scans again. This postflight check detects the common race where two publishers both observed no marker before either POST completed. Publish results include comment_status and comment_duplicate_ids. Equivalent duplicate comments are reported deterministically: the lowest numeric comment ID is the reference and later IDs are listed as duplicates. If any marker payload differs from the canonical immutable artifact, or cannot be parsed, publication fails with ConflictError; it never reports an idempotent success for conflicting content.

Reads via get_assignment_packet() and get_handoff_report() use the immutable artifact as the payload source, verify its Ownership Event, and fail closed when duplicate or conflicting marker comments are present. A missing comment does not invalidate an otherwise recorded artifact; the reconciliation command reports it as incomplete.

### Read-only reconciliation

Run:

~~~bash
madk github reconcile-comments \
  --project-repository owner/project-madk \
  --issue owner/business#123
~~~

The report groups each marker and shows its event status, artifact status, comment IDs, equivalent IDs, deterministic reference ID, duplicate IDs, and conflicting IDs. Overall statuses are clean, duplicates, conflicts, or incomplete.

Reconciliation is intentionally read-only. It never deletes, edits, hides, or rewrites comments, including human-authored content. It only inspects comments containing MADK Assignment/Handoff markers. Operators can review reported IDs and decide any manual cleanup; conflicting payloads require investigation rather than automatic selection.

### Concurrency decision and limitation

The MVP keeps direct GitHub REST publication and does **not** add a serialized publisher or GitHub App queue. GitHub's Issue-comment POST endpoint has no idempotency key or conditional-create primitive. A process-local lock cannot coordinate separate Agents or hosts, while a real queue requires a hosted single-writer service, durable delivery, and additional credentials/operations.

The postflight scan detects a concurrent POST that has already landed. A second publisher may still complete after that scan; a subsequent read or reconcile-comments detects the duplicate. Therefore the MVP offers deterministic detection and safe recovery, not exactly-once comments. A hosted queue can be added later if strict serialization becomes an operational requirement.

## 9. Ownership Event writes and concurrency

### Storage format v2

The GitHub Adapter stores the authoritative event history in three paths:

- `.madk/events/manifest.json` — versioned index of ordered partition IDs, the active partition, and the configured partition-size limit.
- `.madk/events/partitions/{partition_id}.json` — bounded event batches. The default limit is 256 KB; Python callers may configure 512–512,000 bytes when creating a new log. Existing manifests remain authoritative for their configured limit.
- `.madk/events/snapshots/{snapshot_id}.json` — immutable, rebuildable projections.

The final partition is the only open partition. Earlier partitions are sealed and never modified. Each append reads the manifest and partitions, checks global idempotency keys and event IDs, assigns `expected_revision`, then updates the active partition with the Git blob SHA it observed. If the next event would exceed the limit, the adapter first seals the active partition with SHA compare-and-swap, creates the next empty partition, and advances the manifest. A writer holding a stale SHA for the old partition cannot write after it has been sealed. A 409/422 conflict causes a fresh read and bounded retry.

`read_events()` reconstructs the full ordered history by following the manifest's partition list. It validates project identity, partition size, contiguous `first_revision` ranges, and that every non-final partition is sealed. It does not expose only the latest partition.

### Legacy migration

If no manifest exists, `read_events()` continues to read the legacy `.madk/events/events.jsonl` file. The first event write automatically migrates it, or an administrator can run:

~~~bash
madk github migrate-events --project-repository owner/project-madk
~~~

A local event log can end immediately after its last complete object. The next
`JsonlEventStore.append` checks the last byte under the writer lock and adds a
missing line feed without changing any previous byte. A truncated object stops
the append. Local validation, GitHub legacy reads and receipt review use the same
record boundaries (LF, CRLF or CR). Unicode characters such as U+2028 inside a
JSON string belong to that string.

Event records, the manifest and all partitions must have unique JSON field names
at every level, including after escape decoding. NaN, Infinity and numbers that
overflow to infinity are rejected. Before migration, run `madk validate-events`
on the checked-out legacy file. This checks basic shape and parsing only.
If reading fails, stop writers, retain the original bytes and revision, and
compare with the last verified Git history. Escalate differences to the Leader
for reconciliation. Do not discard a line, choose a duplicate value, rewrite
history or infer a release from a partial read.

Migration preserves each event ID, idempotency key, payload, and original order. It creates bounded partitions named using the source blob SHA, verifies the legacy file SHA has not changed, and publishes the manifest only after all partitions exist. The original `events.jsonl` is retained as a read-only backup. Once migrated, a write detects if an older adapter modifies that backup and fails closed with a reconciliation error. Upgrade/stop all old writers before migration; do not delete the legacy file or partition files.

### Snapshots and safe compaction

Snapshots are rebuildable projections, not a replacement for the append-only event history. Supply a JSON object containing the projection state:

~~~bash
madk github snapshot-events \
  --project-repository owner/project-madk \
  --state projection.json
~~~

The adapter writes an immutable snapshot tagged with `through_revision`, `event_count`, and `last_event_id`. The snapshot ID includes the revision and a digest of the projection state, so identical snapshots are idempotent and different projections at the same revision do not overwrite each other. A snapshot may accelerate a future read model, but consumers must replay subsequent events and may always rebuild from revision 1. No authoritative event partition is truncated, rewritten, or deleted.

The manifest has a separate 900 KB guard. At 256 KB per partition, it can index many thousands of partitions before a hierarchical manifest layout is needed.

The GitHub Contents API is not a distributed transaction across multiple files and an Issue comment. Publication therefore writes in this order: Ownership Event, immutable JSON artifact, Issue comment. If a later step fails, rerunning the same operation repairs the missing artifact/comment without adding another event.

Sequential retries are idempotent. Two truly simultaneous publishers can still race between checking and posting an Issue comment because GitHub's Issue-comment endpoint does not provide an idempotency-key parameter. The Ownership Event remains the authoritative record; duplicate marker comments can be reconciled.

## 10. Handoff verification

A Handoff Report is rejected unless:

- checkpoint_pushed is exactly true;
- the checkpoint is a full lowercase Git commit ID (40 or 64 hexadecimal characters);
- the commit returned by the delivery repository matches the report exactly;
- the referenced Assignment Packet exists in the Project MADK Repository;
- the Assignment Packet project, Issue, and branch match the Handoff Report;
- GitHub can retrieve the exact assigned branch and its head commit;
- the checkpoint is equal to or an ancestor of that branch head;
- the report contains completed or remaining work, changed files, test evidence, and an ISO-8601 timestamp.

The adapter verifies ancestry with two bounded REST reads after the existing commit-existence check:

1. Read `GET /repos/{owner}/{repo}/branches/{branch}` to resolve the assigned branch head.
2. Compare `branch_head...checkpoint_commit` with GitHub's compare endpoint.

Only `identical` (same commit) and `behind` (checkpoint is an ancestor of the branch head) are accepted. `ahead` and `diverged` are rejected because the checkpoint is not contained in the assigned branch. A missing/inaccessible branch, malformed response, oversized comparison, unknown status, or GitHub API error fails closed; none is treated as successful verification.

Use `git rev-parse HEAD` in the verified checkout and confirm that exact
commit was pushed. An abbreviation can resolve on GitHub but cannot serve as
the immutable value for explicit release. If the new checkpoint check fails
before any publication, correct the input and retry with the same handoff ID.
If a previous attempt might have written anything, reconcile the project
event, report and Issue comment first. Older 1.0 reports with abbreviations
remain readable. Keep the lease held and escalate for Leader review. Never
rewrite a stored report or substitute a new grant to bypass a failed release.

The comparison is intentionally oriented with the assigned branch head as the base and the checkpoint as the head. Reversing those arguments would invert the meaning of `ahead` and `behind`.

## 11. Native Issue hierarchy discovery

A [direct collaborator GraphQL check](SUB-ISSUE-LIVE-VALIDATION.md) verified
same-repository add, reparent and remove outside the adapter. App installation
permissions remain unverified.

The adapter provides read-only access to GitHub's native parent/sub-issue hierarchy:

- `get_parent_issue(issue_ref)` calls `GET /repos/{owner}/{repo}/issues/{number}/parent`.
- `list_sub_issues(issue_ref)` calls `GET /repos/{owner}/{repo}/issues/{number}/sub_issues` with a page size of 100.
- Both methods require the requested Issue and every returned parent/child Issue to belong to a Business Repository in the project's configured allowlist.
- Every returned item includes an `issue_ref` in canonical `owner/repository#number` form. Do not collapse cross-repository references to a bare Issue number.
- Pull Requests and malformed repository metadata are rejected.

GitHub supports native Sub-issues across repositories, including cross-organization relationships. It allows up to 100 sub-issues per parent and up to eight nested levels. The parent lookup endpoint returns 404 when no parent is available; because GitHub can also hide inaccessible resources behind 404, the adapter returns `null` and cannot distinguish "no parent" from "parent not visible to this token".

Parent/child hierarchy is a decomposition relationship, **not** an execution dependency. A child does not automatically become blocked by its parent or sibling. MADK dispatch ordering must use explicit dependency/blocking records and acceptance criteria, not infer execution order from the hierarchy.

### Relationship writes are not implemented yet

The REST Add Sub-issue endpoint requires the child Issue to belong to the same repository owner as the parent. GitHub's GraphQL `AddSubIssueInput` exposes `subIssueUrl`, and GitHub's product supports cross-organization Sub-issues; however, the cross-owner GraphQL write path and its installation-token permissions still require validation on disposable repositories. MADK does not claim to create, remove, or reparent cross-organization relationships yet.

Official references:
- [REST API endpoints for Sub-issues](https://docs.github.com/en/rest/issues/sub-issues)
- [GitHub changelog: cross-organization Sub-issues](https://github.blog/changelog/2025-09-11-a-rest-api-for-github-projects-sub-issues-improvements-and-more/)
- [Adding Sub-issues, including existing issues from other repositories](https://docs.github.com/en/enterprise-cloud@latest/issues/tracking-your-work-with-issues/using-issues/adding-sub-issues)
- [GraphQL Issues reference](https://docs.github.com/en/graphql/reference/issues)

Use:

~~~bash
madk github get-parent-issue --project-repository owner/project-madk --issue owner/business#123
madk github list-sub-issues --project-repository owner/project-madk --issue owner/business#123
~~~

These commands are read-only and do not require a MADK Agent write credential.

## 12. Safe test strategy

All adapter tests use a fake in-memory GitHub API. They do not require a token and do not mutate any real repository. The [CI matrix](../src/madk_core/review_inbox/matrix.py) selects jobs by change scope. The full Python matrix covers Ubuntu, Windows and macOS with Python 3.11 and 3.12.

Before connecting a real project, use a disposable Project MADK Repository and disposable Business Repositories. Do not test write operations against a production/customer repository until repository permissions and branch protection have been reviewed.

## Verify a manual Worker transfer

Use a trusted terminal with the replacement Worker's existing GitHub and MADK
credentials. Never paste credentials into prompts. The Leader checks that the old
session has stopped, confirms release and capacity, and publishes a **new**
Active packet for a different Worker on the same Issue and branch. The new
Worker registers a fresh session. Replace the example IDs and use the same
Project branch throughout.

~~~sh
madk github verify-transfer --project-repository owner/project-madk --issue "owner/business#12" --assignment-id asg_next --handoff-id handoff_123456789abc --session-id session-worker-b --output-dir ../transfer
~~~

This command only reads GitHub. Omit the output directory to print JSON.
Choose a new directory outside the business checkout. Use its packet.json
and report.json only on exit code 0. Discard incomplete exports after I/O errors.
Use the exact remote branch tip in a clean clone. With the portable workspace
commands installed, run the following from the business checkout after stop
confirmation.

~~~sh
madk resume --packet ../transfer/packet.json --report ../transfer/report.json --previous-stopped
~~~

The supported case is a direct handoff between two Active packets under one
Leader. The latest three assignment events for the Issue must be creation,
handoff and replacement creation. Each requires a matching actor, artifact
and single matching comment. Older events with missing actors, intervening
assignments, partial writes, closed Issues, abbreviated SHAs and drift require
Leader review. Do not rewrite history or issue another grant to bypass a failure.

The result is a point-in-time consistency check. It cannot confirm termination,
enforce exclusive access, change a lease or authorize an automatic takeover.
Repeat checks if facts change. Unknown sessions remain blocked.

### Explicit handoff release

For a managed transfer, publish the handoff first. The previous account remains
occupied. The current Leader must independently confirm that the original
Session has stopped and review the full remote branch tip before recording that
decision. Only then may the Leader run the following command.

```sh
madk github release-handoff --project-repository owner/project-madk --handoff-id "$HANDOFF_ID" --stopped-session "$SESSION_ID" --checkpoint "$FULL_SHA"
```

The adapter checks the current identity, registered Session, Active packet,
matching handoff and Issue comments, test evidence, acceptance checklist and
branch tip again before appending a single `lease.released` event. The event
binds the assignment, issue, branch, handoff, stopped Session and checkpoint.
An identical retry during this transition is idempotent. Missing historical
evidence, conflicting reports or a changed tip require manual reconciliation.
This command records the Leader's attestation. It cannot stop a process, grant
a replacement assignment, or merge a PR. After release, authorize and verify
the replacement separately.

## Supervised PR delivery

Follow the [Worker and Leader commands](WORKER-QUICKSTART.md#leader-verification-and-release).
The supervised adapter implements the delivery prerequisite of ADR-0003 in
two authenticated operations. The in-memory reference engine is unchanged.

1. Preview performs no publication. With explicit publish approval, submit
   pushes the reviewed checkpoint and creates or reuses the matching open PR.
   The assigned Worker publishes the immutable
   `.madk/deliveries/<assignment_id>.json` (see
   [schema](../schemas/delivery-report.schema.json)) and then records
   `assignment.delivered`. The event binds the SHA-256 of the compact,
   key-sorted UTF-8 JSON report, PR URL, Issue, branch, Session and checkpoint.
   The PR body displays the evidence. No new Issue marker is required.
2. The current Leader uses `verify-delivery` for read-only reconciliation.
   Both publication and verification check Active ownership, Agent and Session
   registration, Issue projections, open same-repository PR and default base,
   title and evidence, and an identical comparison between the assigned
   branch tip and full PR checkpoint. Even a fast-forward beyond it blocks release.
   After a transfer, publication, verification and release also read the preceding
   handoff report and check its full checkpoint against the final commit.
   An unrelated replacement history fails even when the PR and branch agree.
3. `release-delivery` repeats validation and records the Leader's explicit
   stop attestation for that Session and SHA in one `lease.released` event
   with reason `pr_created`. The supervised adapter has no lease acquisition
   API. Its release aggregate ID is `delivery-<assignment_id>`, scoped to
   the single supervised attempt. It does not grant a lease, end a remote
   process, update another service, merge the PR or close the Issue.
   The Leader must obtain positive operator confirmation. Registration, a URL,
   silence and Unknown state cannot establish stoppage.

The event keys are `assignment.delivered:<assignment_id>` and
`lease.released:<assignment_id>`. Retry the identical submit after an
interruption between PR, report and event. A report alone cannot authorize
release. A delivery blocks a competing handoff or replacement even after
release. The supervised workflow supports a new Active attempt on the same
Issue only after a handoff to a different Worker on the same branch. A
released PR remains in review. Direct redispatch on a fresh branch is
unsupported until a separate rework transition exists. Identical retries
of an existing publication remain safe.
After an uncertain release, use verify-delivery before retrying. If evidence
is missing or changed, stop and reconcile the project history, Issue and PR
with the Leader. Never overwrite the report or invent another assignment ID
to bypass a conflict.

### Completing an interrupted PR submission

The [Worker recovery command](WORKER-QUICKSTART.md#recover-an-existing-open-submit-pr)
calls the same authenticated publication path as submit. The Worker supplies
the original submit receipt and explicitly confirms the PR URL and base. A
complete delivery document is also accepted if both target fields match.
The command returns a summary without echoing the receipt. It requires the
original registered session, assigned Worker and matching open submit PR.
It cannot import arbitrary PR descriptions, merged PRs or unregistered work.

| Remote evidence | Safe next action |
| --- | --- |
| Matching open PR only | Original Worker publishes the immutable report and delivery event. |
| Matching report, no event | Retry the same publication. Reuse the identical file and append the missing event. |
| Report and event | Verify both. An identical retry writes nothing. |
| Event but missing or altered report | Stop. Publication cannot recreate the missing historical artifact. Release fails. |
| Verified release already recorded | A matching Leader retry revalidates evidence and performs no writes. |

After appending an event, the adapter reads back the history and the report
before confirming success. The files are separate writes. A failed readback
does not roll back a remote write. Reconcile with verify-delivery before retrying.

The event partition uses optimistic SHA checks. Each conflict retry checks
ownership and remote evidence again. GitHub cannot atomically lock the
business branch, PR, registry and Project event file together. Keep the branch
stable during release and verify again afterwards. If drift is detected after
the write, pause dispatch and inspect the recorded event before proceeding.
