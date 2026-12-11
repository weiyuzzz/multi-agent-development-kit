# Live GitHub Integration Acceptance

This runbook describes an opt-in end-to-end test of the current manual GitHub Adapter against **two private, disposable repositories**. The normal test suite remains offline and secret-free.

The live test creates one disposable Business Issue and MADK artifacts/comments in the Project MADK Repository. It does not create repositories, change Business source files, push branches, change branch protection, or run against the Toolkit repository. It closes the test Issue and removes only the temporary duplicate/conflicting comments it injected. The canonical Assignment/Handoff comments and append-only Project MADK events/artifacts are intentionally retained as audit evidence.

## 1. Create two disposable private repositories

Create these manually in GitHub (the runner does not request repository-creation or administration permissions):

- OWNER/madk-live-project — Project MADK Repository.
- OWNER/madk-live-business — Business Repository.

Keep them private. Do not point the runner at a production/customer repository. The two repository names must be different.

The minimum token permissions are:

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
- .madk/agents.yml — one enabled Leader, one enabled Worker, and one disabled Worker identity. All three entries bind to the numeric GitHub user ID returned by the same user-bound test token; each has a distinct credential_sha256.
- .madk/live-test-fixture.json — explicit opt-in marker naming the exact Project and Business repositories and setting allow_mutations to true.

Generate two enabled Agent secrets locally:

~~~bash
madk github generate-agent-credential --agent-id live-leader
madk github generate-agent-credential --agent-id live-worker
~~~

For the disabled fixture identity, generate a third secret and retain only its SHA-256 digest in agents.yml; discard the raw secret. The test never authenticates as the disabled Agent. Keep the Leader and Worker raw credentials only in your local secret manager or shell environment. Never commit them.

Get the numeric GitHub user ID for the token identity with an authenticated GET /user call (for example, gh api user --jq .id after logging into the same GitHub user). Use that integer for github_user_id in all three fixture Agent entries.

## 3. Prepare the Business repository checkpoint branches

The live test does not need Business Contents write permission. Pre-create the following two branches and commits manually in the disposable Business repository:

1. madk-live/checkpoint: create a first test-only commit and record its full 40-character SHA as checkpoint_commit; then add a second test-only commit on the same branch. The recorded checkpoint must be an ancestor of the branch head, so GitHub's compare API returns behind when comparing branch_head...checkpoint_commit.
2. madk-live/diverged: branch from the Business default branch and create a separate test-only commit. Record its full SHA as diverged_checkpoint_commit. This commit must not be reachable from madk-live/checkpoint; GitHub's compare API should return diverged when comparing madk-live/checkpoint's head to this SHA.

Create .madk-live-test-fixture.json in the Business repository's default branch using examples/live-github-fixture/business/.madk-live-test-fixture.json as a template. Fill in the exact repository names, handoff_branch, checkpoint_commit, and diverged_checkpoint_commit.

These branches and commits are fixture inputs. The test runner only reads them and never pushes to or deletes them.

## 4. Configure local environment variables

Required variables:

| Variable | Purpose |
|---|---|
| MADK_LIVE_GITHUB_TOKEN | User-bound GitHub token with the permissions above |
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

PowerShell example:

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

macOS/Linux example:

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

- both repositories are private and distinct;
- the exact two repository names are explicitly approved;
- the confirmation value matches exactly;
- both repositories contain their expected fixture marker files;
- the Project config allowlists the Business repository;
- the authenticated GitHub user matches the Leader, Worker, and disabled fixture Agent entries;
- the Leader and Worker secrets match their stored SHA-256 digests;
- the checkpoint branch/commit and diverged commit have the expected ancestry relationship.

The test exercises real GitHub REST calls for authenticated Session registration, Business Issue allowlist validation, Assignment publication, idempotent retry, immutable artifacts, Ownership Events, Handoff publication, branch-ancestry validation, and read-only comment reconciliation. It also checks wrong credentials, wrong role, wrong project ID, a disabled Worker, a non-ancestor checkpoint, and duplicate/conflicting marker comments.

## 6. Cleanup and retained evidence

The runner automatically:

- closes the disposable Business Issue;
- deletes only the temporary duplicate/conflict marker comments it created;
- leaves the canonical Assignment/Handoff comments in the closed Issue;
- leaves append-only Project MADK Ownership Events, Session records, and immutable Assignment/Handoff artifacts intact.

Retaining the canonical audit records is intentional. Repeated runs use unique IDs and create a new Issue. For a completely clean fixture, archive/delete both disposable repositories and create a fresh pair manually. Revoke the test token and rotate or discard local Agent credentials when finished.

The runner never deletes repositories, branches, commits, or Project MADK event history.

## 7. Normal CI behavior

The existing Ubuntu/Windows and Python 3.11/3.12 CI matrix remains secret-free. The live test is marked live and skips unless MADK_LIVE_GITHUB_TOKEN is present. No live credentials are stored in GitHub Actions, and the default python -m pytest -q run does not perform network writes.
