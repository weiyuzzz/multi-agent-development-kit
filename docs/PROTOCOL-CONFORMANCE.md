# MADK Protocol Conformance Checklist

An Agent or adapter is MADK V1-compatible only if it can:

- [ ] Read the current protocol and schema versions.
- [ ] Use stable Account, Project, Agent, Session, Assignment, and Lease IDs.
- [ ] Read a repository-qualified Assignment Packet.
- [ ] Respect one Active and one Reserved per Worker.
- [ ] Allow independent Active leases in different projects while enforcing per-Worker and per-account-per-project limits.
- [ ] Publish/reconcile account usage in the Global Registry without treating it as the lease authority.
- [ ] Treat Reserved as preauthorization, not remote wake-up.
- [ ] Never release a lease solely because a Session becomes Unknown.
- [ ] Push a checkpoint Commit before declaring a successful handoff.
- [ ] Publish a structured Handoff Report to the Issue and Project MADK Repository history.
- [ ] Keep Active at PR creation. Release on verified persisted delivery, confirmed stoppage and explicit Leader release.
- [ ] Keep PR rework in a queue without preempting another Active task.
- [ ] Report actual test commands/results without fabricating success.
- [ ] Report quota provenance, observed_at, and confidence; use Unknown when unavailable.
- [ ] Never read or modify another project's private management state.

See the [Mac and cloud Worker field report](SKILL-PLATFORM-VALIDATION.md) for observed results and unverified scenarios.

## External GitHub checks

- [x] [Collaborator GraphQL add, reparent and remove](SUB-ISSUE-LIVE-VALIDATION.md) in one disposable repository, outside the adapter.
- [ ] Validate [installation token boundaries](GITHUB-APP-PERMISSIONS.md) and cross-repository writes after V1.

## GitHub Adapter MVP conformance

The current GitHub Adapter provides these operational capabilities:

- [x] Load and validate Project MADK configuration from GitHub Contents API.
- [x] Restrict Issue access to the configured Business Repository allowlist.
- [x] Distinguish a Business Issue from a Pull Request returned by the Issues API.
- [x] Publish Assignment Packets with stable comment markers and machine-readable JSON.
- [x] Append Ownership Events with stable idempotency keys and blob-SHA optimistic concurrency.
- [x] Persist immutable Assignment Packet and Handoff Report JSON artifacts.
- [x] Verify that a handoff checkpoint commit exists and is equal to or an ancestor of the exact assigned branch head in its Business Repository.
- [x] Require the stored Assignment Packet and match its project, Issue, and branch before accepting a Handoff Report.
- [x] Bind Agent IDs to the authenticated GitHub user or App installation plus a unique per-Agent credential; treat caller-supplied actor IDs only as assertions.
- [x] Enforce configured-Leader-only Assignment publication and assigned-Worker-only Handoff publication.
- [x] Register Sessions to authenticated Agents and require Handoffs to use a Session owned by the assigned Worker.
- [x] Reject unknown, disabled, wrong-role, wrong-project, and mismatched Session identities through the adapter.
- [x] Retry sequential partial publication without duplicating the Ownership Event.
- [x] Prove the checkpoint commit is equal to or an ancestor of the reported branch head; fail closed for missing branches and GitHub API errors.
- [x] Detect duplicate marker comments on publish/read and provide read-only reconciliation of equivalent and conflicting payloads.
- [x] Read native GitHub parent/Sub-issue relationships with repository-qualified references and enforce the configured Business Repository allowlist.
- [ ] Guarantee exactly-once Issue comments under simultaneous publishers (not provided by the MVP; GitHub's comment POST endpoint has no idempotency key or conditional-create primitive).
- [x] Partition the project event log into bounded, versioned files; migrate legacy JSONL without changing event IDs or order; reconstruct full history; and use SHA compare-and-swap with sealed partitions.
- [x] Write immutable rebuildable event snapshots without rewriting or deleting authoritative event history.
- [ ] Provide a hosted GitHub App installation lifecycle/token broker, token rotation, and webhook-based revocation. The manual CLI uses user-bound tokens; the adapter accepts an installation token only when a trusted caller supplies the matching broker-verified installation ID in-process. No hosted broker or installation lifecycle service exists yet.
- [ ] Synchronize GitHub webhooks and reconcile external changes automatically.

The unchecked items are explicit limitations, not claims of current support.
