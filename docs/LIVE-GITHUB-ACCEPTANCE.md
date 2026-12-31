# Live GitHub Integration Acceptance

This runbook describes an opt-in end-to-end test of the current manual GitHub Adapter against **a private Project repository and a separate private or explicitly approved public Business repository**. The normal test suite remains offline and secret-free.

The live test creates one disposable Business Issue with comments, plus MADK artifacts in the private Project repository. It does not create repositories, change Business source files, push branches, change branch protection, or run against the Toolkit repository. It closes the test Issue and removes only the temporary duplicate/conflicting comments it injected. The canonical Assignment/Handoff comments and append-only Project MADK events/artifacts are intentionally retained as audit evidence.

## 1. Create two disposable repositories

Create these manually in GitHub (the runner does not request repository-creation or administration permissions):

- OWNER/madk-live-project — Project MADK Repository.
- OWNER/madk-live-business — Business Repository.

Keep Project private. Business defaults to private. For a public Business fixture,
use synthetic project and agent IDs and only data you can publish. The Issue,
usernames, full packet, report, file names, session ID and checkpoint remain
visible even after closure. Never put the private repository name or confidential
work details in a public fixture. Public read access alone cannot publish changes.
Invite each participating GitHub user to both fixtures and accept the invitations.
Grant access only to trusted operators. Project Contents write access permits
direct changes outside MADK. Keep production accounts and customer work separate.
Do not point the runner at a production/customer repository. The two repository names must be different.

Each role needs the following permissions for this test.

| Repository | Permission | Access |
|---|---|---|
| Project MADK | Contents | Read and write |
| Business | Issues | Read and write |
| Business | Contents | Read |

The token must be user-bound because the manual adapter authenticates through GET /user. Do not use a GitHub App installation token with the manual CLI test. Do not put the token or Agent credentials in GitHub Actions, source files, repository files, Issues, or PRs.

If the Project MADK default branch is protected, create a dedicated madk-state branch with appropriately restricted write access, put the .madk files below on that branch, and set MADK_LIVE_PROJECT_BRANCH=madk-state. Do not weaken the repository's default-branch protection.

## 2. Prepare the Project MADK repository

Use the examples in examples/live-github-fixture/project/.madk/ as templates. Replace all placeholder repository names, Agent IDs, and user IDs before committing.

The Project MADK repository must contain:

- .madk/project.yml — project identity, configured Leader, Business Repository allowlist, and the protocol's required concurrency policies.
- .madk/agents.yml — one enabled Leader, one enabled Worker, and one disabled Worker identity. Set github_user_id to the GitHub user for that Agent. IDs may repeat. Each Agent requires a distinct credential_sha256. The disabled entry needs no token.
- .madk/live-test-fixture.json — explicit opt-in marker naming the exact Project and Business repositories and setting allow_mutations to true.

The disposable [project template](../examples/live-github-fixture/project/.madk/project.yml) starts paused.
For an approved run, configure one dispatch outcome for the exact new Issue in the isolated
Business fixture. Replace the example repository and number in the outcome key too.
Use a dedicated fixture with no concurrent Issue or PR creation. Keep the goal, scope
and criteria from the template. Only an authorized operator can unpause the fixture.
The runner checks the plan before creating the Issue and checks the returned number before
registering a Session. On a mismatch it stops and closes only its own new disposable Issue.
Reconcile and approve a fresh outcome before another run. Never change the Project plan
during a run or reuse an existing Issue as the target.

Generate two enabled Agent secrets locally:

~~~bash
madk github generate-agent-credential --agent-id live-leader
madk github generate-agent-credential --agent-id live-worker
~~~

For the disabled fixture identity, generate a third secret and retain only its SHA-256 digest in agents.yml; discard the raw secret. The test never authenticates as the disabled Agent. Keep the Leader and Worker raw credentials only in your local secret manager or shell environment. Never commit them.

For each device, use an authenticated GET /user with its own token to obtain
the numeric GitHub user ID. Configure each Worker separately, including additional
devices such as live-worker-mac and live-worker-windows. Keep the same account_id
for Agents sharing a model account. GitHub user ID and model account are independent.

### Recommended for separate devices

On each trusted device, set its own GITHUB_TOKEN and MADK_AGENT_CREDENTIAL
privately. Confirm the expected identity before registering a session. For example

~~~sh
madk github whoami --project-repository OWNER/madk-live-project --actor-id live-worker-mac
~~~

Use the correct --project-branch where applicable. This reads the private
registry and displays only project ID, Agent ID, GitHub user ID and Leader status.
It does not verify write permission. Follow [Manual handoff](MANUAL-HANDOFF.md)
for real device transfers. Do not copy other operators' secrets between machines.

The automated test below runs in one trusted process with synthetic test
identities. It covers one Leader and one selected Worker per run. It cannot
demonstrate two physical devices taking turns or the full PR lifecycle.

## 3. Prepare the Business repository checkpoint branches

The live test does not need Business Contents write permission. Pre-create the following two branches and commits manually in the disposable Business repository:

1. madk-live/checkpoint: create a first test-only commit and record its full 40-character SHA as checkpoint_commit; then add a second test-only commit on the same branch. The recorded checkpoint must be an ancestor of the branch head, so GitHub's compare API returns behind when comparing branch_head...checkpoint_commit.
2. madk-live/diverged: branch from the Business default branch and create a separate test-only commit. Record its full SHA as diverged_checkpoint_commit. This commit must not be reachable from madk-live/checkpoint; GitHub's compare API should return diverged when comparing madk-live/checkpoint's head to this SHA.

Create .madk-live-test-fixture.json in the Business repository's default branch using examples/live-github-fixture/business/.madk-live-test-fixture.json as a template. Fill in business_repository, handoff_branch, checkpoint_commit, and diverged_checkpoint_commit.
For private Business include project_repository. For public Business omit that
key entirely before committing. The private Project marker must still name both
repositories and allow mutations.

These branches and commits are fixture inputs. The test runner only reads them and never pushes to or deletes them.

## 4. Configure local environment variables

Choose exactly one authentication mode before running the automated fixture.

- Shared GitHub user. Set MADK_LIVE_GITHUB_TOKEN only.
- Per-role GitHub users. Unset MADK_LIVE_GITHUB_TOKEN. Set both
  MADK_LIVE_LEADER_GITHUB_TOKEN and MADK_LIVE_WORKER_GITHUB_TOKEN from a trusted
  test secret store. Each token must match its Agent's registered GitHub ID.
  Both modes require distinct MADK credentials.

For a public Business fixture also set MADK_LIVE_PUBLIC_BUSINESS to the exact
OWNER/name of that fixture. This additional opt-in applies to the automated
test. Normal CLI publication posts the complete document to the target Issue.

Shared configuration for either mode

| Variable | Purpose |
|---|---|
| MADK_LIVE_PROJECT_REPOSITORY | Exact OWNER/madk-live-project name |
| MADK_LIVE_BUSINESS_REPOSITORY | Exact OWNER/madk-live-business name |
| MADK_LIVE_APPROVED_REPOSITORIES | Comma-separated list containing exactly those two repository names |
| MADK_LIVE_CONFIRM | Exact value I_APPROVE_DISPOSABLE_REPOSITORY_MUTATIONS |
| MADK_LIVE_LEADER_CREDENTIAL | Raw Leader MADK credential, local environment only |
| MADK_LIVE_WORKER_CREDENTIAL | Raw Worker MADK credential, local environment only |

Optional Agent/branch variables:

- MADK_LIVE_LEADER_AGENT_ID (default live-leader)
- MADK_LIVE_WORKER_AGENT_ID (default live-worker)
- MADK_LIVE_DISABLED_AGENT_ID (default live-disabled-worker)
- MADK_LIVE_PROJECT_BRANCH (omit to use the Project MADK default branch)

Shared-user PowerShell example

~~~powershell
$env:MADK_LIVE_GITHUB_TOKEN = $env:GITHUB_TOKEN
$env:MADK_LIVE_PROJECT_REPOSITORY = "OWNER/madk-live-project"
$env:MADK_LIVE_BUSINESS_REPOSITORY = "OWNER/madk-live-business"
$env:MADK_LIVE_APPROVED_REPOSITORIES = "OWNER/madk-live-project,OWNER/madk-live-business"
$env:MADK_LIVE_CONFIRM = "I_APPROVE_DISPOSABLE_REPOSITORY_MUTATIONS"
$env:MADK_LIVE_LEADER_CREDENTIAL = "SET_FROM_YOUR_LOCAL_SECRET_STORE"
$env:MADK_LIVE_WORKER_CREDENTIAL = "SET_FROM_YOUR_LOCAL_SECRET_STORE"
$env:MADK_LIVE_PROJECT_BRANCH = "madk-state" # only if using a dedicated state branch
~~~

Shared-user macOS/Linux example

~~~bash
export MADK_LIVE_GITHUB_TOKEN="$GITHUB_TOKEN"
export MADK_LIVE_PROJECT_REPOSITORY="OWNER/madk-live-project"
export MADK_LIVE_BUSINESS_REPOSITORY="OWNER/madk-live-business"
export MADK_LIVE_APPROVED_REPOSITORIES="OWNER/madk-live-project,OWNER/madk-live-business"
export MADK_LIVE_CONFIRM="I_APPROVE_DISPOSABLE_REPOSITORY_MUTATIONS"
export MADK_LIVE_LEADER_CREDENTIAL="SET_FROM_YOUR_LOCAL_SECRET_STORE"
export MADK_LIVE_WORKER_CREDENTIAL="SET_FROM_YOUR_LOCAL_SECRET_STORE"
# Set only when using a dedicated Project MADK state branch:
export MADK_LIVE_PROJECT_BRANCH="madk-state"
~~~

Do not type real credentials into a command line that is recorded in shared shell history. Prefer your OS secret manager or a private local environment file excluded from version control.

## 5. Run the opt-in test

From the repository root:

~~~bash
python -m pip install -e ".[dev,yaml]"
python -m pytest -q -m live tests/integration/test_github_live.py
~~~

The runner fails closed unless:

- the repositories are distinct, Project is private and public Business has explicit approval;
- the exact two repository names are explicitly approved;
- the confirmation value matches exactly;
- both repositories contain their expected fixture marker files;
- the Project config allowlists the Business repository;
- each enabled role matches its own GitHub user and the disabled identity is present;
- the Leader and Worker secrets match their stored SHA-256 digests;
- the checkpoint branch/commit and diverged commit have the expected ancestry relationship.

The test exercises real GitHub REST calls for authenticated Session registration, Business Issue allowlist validation, Assignment publication, idempotent retry, immutable artifacts, Ownership Events, Handoff publication, branch-ancestry validation, and read-only comment reconciliation. It also checks wrong credentials, wrong role, wrong project ID, a disabled Worker, a non-ancestor checkpoint, and duplicate/conflicting marker comments.

## 6. Cleanup and retained evidence

The runner automatically:

- closes the disposable Business Issue;
- deletes only the temporary duplicate/conflict marker comments it created;
- leaves the canonical Assignment/Handoff comments in the closed Issue;
- leaves append-only Project MADK Ownership Events, Session records, and immutable Assignment/Handoff artifacts intact.

Retaining the canonical audit records is intentional. Repeated runs use unique IDs and create a new Issue. For a completely clean fixture, archive/delete both disposable repositories and create a fresh pair manually. Revoke the test tokens and rotate or discard local Agent credentials when finished.

The runner never deletes repositories, branches, commits, or Project MADK event history.

## 7. Normal CI behavior

[CI](CI.zh-CN.md) selects checks by changed paths and impact. Platform-sensitive PRs add Intel macOS on Python 3.12. The full matrix runs on milestone closure, candidate PRs, matching tags and manual full checks. It includes Ubuntu, Windows and ARM macOS on Python 3.11 and 3.12, Web browser tests and a Windows desktop build.

CI uses no live fixture credentials. The GitHub test is marked `live` and skips without the required environment variables. For offline runs in a shell that already has live credentials, use `python -m pytest -q -m "not live"`.
