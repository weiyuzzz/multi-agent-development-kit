# ADR-0010 — Keep installation credentials inside the broker

Proposed for #24, pending disposable GitHub App validation in #23. This revises
the Worker distribution and numeric identity handoff in [ADR-0009](ADR-0009-github-app-permission-boundaries.md).
The permission matrix still applies.

## Decision and trust boundary

Run the adapter and broker together in a trusted process isolated from Worker
code. A Worker requests an authorized operation and receives its filtered result.
Giving a Worker even a narrowed bearer would let it bypass Agent and role checks.
A caller-supplied installation number cannot prove which credential was used.

The host authenticates the caller and resolves an approved installation, numeric
repository IDs and canonical names from its own verified inventory. It must enforce
membership and project policy before invoking the adapter. Neither a request nor
Agent Registry data, CLI flags, environment or checkout can populate that grant.
The registry identifies an expected principal only. The manual user CLI remains
separate. No new persistent record or external API is introduced.

## Distribution and failure handling

1. The host loads the RSA key from its secret manager. Only the isolated broker
   signs an RS256 JWT, backdated 60 seconds and expiring in 480 seconds.
2. The adapter passes a method and resource to a fixed router. Unknown names,
   paths and method combinations fail before minting. No direct Worker access
   to this client is allowed. The host constructs operations, including payloads
   and pagination, from validated inputs.
3. On a cache miss the broker posts the explicit IDs and permissions to
   GitHub's installation-specific access token endpoint over HTTPS. Proxies and
   redirects are disabled. Trust the authenticated mint endpoint for identity.
   Reject conflicting identity, missing evidence, mismatched names or IDs,
   broader or narrower permissions and invalid expiration. Enumeration alone
   cannot prove identity.
4. Bind the returned credential to a fresh internal HTTP client, installation
   grant, scope and deadline. The two scopes never share a cached client.
   The adapter derives installation identity only from its original broker
   router. A successful user probe conflicts with installation identity.
   Only a resource-level 403 or 404 on the user probe permits the installation
   path. A failed mint cannot masquerade as this response.
5. Serialize dispatch and refresh per broker. Refresh with 60 seconds left.
   Reject clock rollback and discard stale bindings on failures. A 401 or
   non-probe 403 disables this broker, including ambiguous rate-limit responses.
   The host calls revoke() on removal or suspension and reconstructs only after
   revalidation. Revoke waits for in-flight work and cannot undo it. No blind
   write retries. Reconcile unknown outcomes against GitHub first.
6. Audit mint, allowed scope and denial using fixed messages and installation ID.
   Never collect local variables, authorization headers, exceptions, raw HTTP
   traces or bodies. Keep audit storage outside Worker access.

## Consequences and limits

This prevents accidental credential mixing, untrusted identity assertions and
redirect leakage under the trusted-process assumption. Python object privacy
cannot protect against arbitrary host code execution. A compromised signer,
host clock or inventory remains a risk. Key rotation requires replacing the
broker. The lock bounds throughput. No durable audit sink, cross-process
invalidation, webhook listener or deployment is provided. GitHub may hide access
loss behind a 404. Revalidate inventory independently and treat ambiguous
visibility as a reason to stop. See the [runbook](../token-broker/README.md).
