# Enroll a device from a trusted terminal

Use this optional path for trusted manual pilots on github.com. It uses the
currently authenticated GitHub CLI account and a native credential store.
No GitHub token or MADK secret needs to be pasted into a prompt.

## Administrator preparation

Use a private Project repository with its default branch writable by the
operators. Use only .madk/agents.json for the registry. Existing YAML projects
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

## Limits and recovery

- Backends are macOS Keychain, Windows Credential Manager and Linux Secret
  Service with an unlocked desktop collection. Headless hosts without a
  secure store must use separately provisioned credentials via the existing
  trusted environment workflow. There is no file fallback.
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
