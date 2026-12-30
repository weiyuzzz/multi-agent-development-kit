# Enroll a device from a trusted terminal

Use this optional path for trusted manual pilots on github.com. It uses the
currently authenticated GitHub CLI account and a native credential store.
No GitHub token or MADK secret needs to be pasted into a prompt.
Headless hosts without a native credential store (cloud workers, CI) use the
[environment credential mode](#environment-credential-mode-headless-hosts)
instead.

## Administrator preparation

Use a private Project repository with its default branch writable by the
operators. For a new project, follow [the installation guide](INSTALL-GUIDE.md)
and use `madk init` with `--json` even when PyYAML is installed.
Use only .madk/agents.json for the registry. Existing YAML projects
can keep their current workflow. Do not create shadow registries. Upgrade
participating clients before introducing pending entries. Older validators
will reject them. A pending entry is an unclaimed enrollment invitation,
separate from the protocol's membership lifecycle. The admin assigns all IDs.

~~~json
{
  "schema_version": "1.0",
  "agents": [
    {
      "agent_id": "worker-a",
      "account_id": "model-account-a",
      "github_user_id": 12345678,
      "status": "pending"
    }
  ]
}
~~~

Use the verified numeric GitHub ID. The same GitHub account can claim all
pending slots assigned to its ID. Agent labels do not verify a physical device.
A pending entry has no digest and cannot authenticate or receive an assignment.
Existing enabled and disabled entries retain their unique credential digests.
Never put secrets or tokens into the registry.

## Operator steps

Use a trusted Python 3.11+ virtual environment outside the business checkout.
Install from a reviewed toolkit checkout with `python -m pip install ".[device]"`.
Run in a normal user terminal. Keep the same active gh account during the whole
operation. Check for unintended GH_TOKEN or GITHUB_TOKEN overrides first.

~~~sh
gh api user --jq .login
madk github enroll --project-repository OWNER/PROJECT --agent-id worker-a
madk github whoami --project-repository OWNER/PROJECT --device worker-a
~~~

Enrollment verifies the GitHub identity, saves a random credential and reads
it back, updates only the matching pending record with a SHA-256 digest and
enabled status, then verifies the remote identity again. Only the identity
summary is printed. Git records the operator and registry change. No session,
lease, Issue or assignment is created by enrollment. Use the same environment
for subsequent commands. For example, once the Leader authorizes a session

~~~sh
madk github register-session --project-repository OWNER/PROJECT --device worker-a --session-id unique-session-id
~~~

## Environment credential mode (headless hosts)

Cloud workers and CI runners usually have no native credential store: no
Secret Service/D-Bus session on headless Linux, no GUI keychain. For those,
pre-provision two environment variables from the platform's secret store and
enroll with `--environment-credential`:

~~~sh
export GITHUB_TOKEN=...            # user-bound token for the registered GitHub account
export MADK_AGENT_CREDENTIAL=...   # this Agent's own pre-provisioned secret
madk github enroll --project-repository OWNER/PROJECT --agent-id worker-a \
  --environment-credential
madk github whoami --project-repository OWNER/PROJECT --actor-id worker-a
~~~

Requirements and behavior:

- Generate a distinct credential per Agent (for example with
  `madk github generate-agent-credential --agent-id worker-a` in a trusted
  terminal) and store the raw value only in that Agent's secret store. Never
  share one credential between Agents, and never put it in Git, prompts, or
  chat. Only its SHA-256 digest is written to the registry.
- The credential must be at least 32 characters and must differ from the
  GitHub token. The token's GitHub user ID must match the pending entry's
  `github_user_id`, the Project repository must be private, and only a
  `pending` entry can be claimed: an enabled or disabled entry is refused and
  its digest is never overwritten.
- Scope the GitHub token as narrowly as possible: only the Project MADK
  repository and the business repositories this Agent works in, with Contents
  and Issues write access. Plan for token expiry and rotation.
- Subsequent commands use the same environment variables without `--device`
  (see `whoami` above). Enrollment itself creates no session or lease.

Security difference from native enrollment: an environment variable is readable
by every process running as the same user, including agent shells, and the
credential is provisioned outside the device rather than generated on it.
Enrollment proves possession of the secret plus the GitHub token, not of a
physical device. Prefer native enrollment where a desktop credential store
exists, keep the pending window short, and treat a leaked environment
credential as a compromised Agent identity.

If the provisioned secret is lost or rotated after enrollment, the enabled
entry no longer matches and the Agent cannot authenticate. There is no
self-service recovery: an administrator must reset the entry (back to
`pending` without a digest, after checking ownership and stopping old
sessions) before the Agent can enroll again.

## Limits and recovery

- Backends are macOS Keychain, Windows Credential Manager and Linux Secret
  Service with an unlocked desktop collection. Headless hosts without a
  secure store use the environment credential mode above. There is no file
  fallback.
- Never run this command from an untrusted agent shell. Anyone with direct
  Contents write permissions can edit the registry outside MADK. Native
  storage does not isolate hostile processes running as the same OS user.
- A stale registry blob is re-read before retry. A lost response can be
  checked by repeating enrollment. A different enabled device, missing key,
  disabled entry or changed account cannot be silently overwritten. A failed
  update may leave an unused native credential. Check the authoritative digest
  before any manual cleanup. Only an administrator should reset a lost device
  after checking ownership, stopping the old session and revoking its access.
- Use only the default branch and paths in device mode. Do not switch GitHub
  accounts during writes. Keep the Project private and publish only synthetic
  payloads when testing against a public Business repository.
