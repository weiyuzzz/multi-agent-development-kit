# V1 security review for Issue 183

Baseline `5574eda071f4f639904c25dd2e0037fb5992ed9e`. The review covers
the manual GitHub client, device enrollment, trusted installation broker,
project Agent registry, assignment publication and loopback read API.
Severity reflects potential impact on confidentiality and authorization.
This is a source and offline control review. It does not establish that any
credential was disclosed or that unauthorized work was performed.

## Findings and fixes

| Severity | Control | Result and evidence |
| --- | --- | --- |
| High | Credential transport | The default manual REST client now requires HTTPS, rejects embedded user information, queries and fragments in the API base, and declines automatic redirects. Use the canonical trusted API endpoint. Broker and manual REST clients share the redirect policy. See tests/test_github_client.py. |
| High | Dispatch authorization | Plan checks alone did not refresh Agent bindings throughout publication. The adapter now reauthenticates the Leader and checks the assigned Worker on event append attempts, before packet storage and before posting a new Issue notice. Disabling either participant stops further publication. See tests/test_outcome_context.py. |
| Medium | Diagnostic confidentiality | Manual REST failures retain status and structured routing information without copying provider messages or transport reasons into error text. Registry errors identify field categories and record positions without reflecting arbitrary key names or duplicate IDs. See tests/test_github_client.py and tests/test_identity.py. |
| Medium | Registry consistency | Runtime checks now match the existing project-agents schema for top-level properties and optional text fields. Invalid status types return validation errors. Review legacy registries for extra fields or explicit nulls before upgrading. No schema migration is required for conforming registries. |

## Other controls checked

- Device enrollment requires the private project and approved principal.
  Native storage reads back the enrolled credential. The headless path checks
  independent environment credentials. Tests use synthetic identities and
  simulated stores. See tests/test_device.py.
- Token Broker authorization uses trusted installation metadata, selected
  repository IDs, separate project and business permissions, expiry and
  revocation. The adapter checks the bound router identity. The manual CLI
  remains a separate user-token path. See tests/token_broker and
  [ADR-0010](decisions/ADR-0010-token-broker.md).
- Web read routes use loopback, scoped sessions, fixed response headers and
  project-specific reads. Browser pairing and logout are local session
  operations. They grant no project writes or dispatch authority.
  See tests/web_read_api, especially test_loopback_reads.py.
- The dispatch guard continues to enforce configured pauses, scope, acceptance
  and budget on event retries. A previously recorded event or packet may
  survive an interruption. Reconcile the same assignment and verify authority
  before resuming. Never infer execution permission from a partial record.

## Verification and limits

Use a trusted development environment with the optional cryptography dependency
to include broker signing tests. Run from the repository root with src on
PYTHONPATH.

~~~sh
python -m pytest -q -rs tests/test_identity.py tests/test_device.py tests/test_github_client.py tests/test_github_adapter.py tests/token_broker tests/test_outcome_context.py tests/web_read_api
python -m pytest -q -m "not live" -rs
~~~

No critical finding was confirmed in this scope. The high-priority changes
reduce risk within the client. GitHub writes span separate resources and are
not atomic. The CLI cannot enforce server-side separation of a user token's
permissions. A trusted operator still selects the HTTPS endpoint and controls
host access. Production App installation, proxy behavior and remote Web
deployment require independent deployment validation.

References include the [Python redirect handler contract](https://docs.python.org/3.12/library/urllib.request.html#urllib.request.HTTPRedirectHandler.redirect_request)
and [GitHub installation token scope guidance](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app).
