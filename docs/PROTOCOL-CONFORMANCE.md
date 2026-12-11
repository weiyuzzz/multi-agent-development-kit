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
- [ ] Publish a structured Handoff Report to the Issue and Project MADK Repository.
- [ ] Release Active after PR creation and delivery reporting.
- [ ] Keep PR rework in a queue without preempting another Active task.
- [ ] Report actual test commands/results without fabricating success.
- [ ] Report quota provenance, `observed_at`, and confidence; use Unknown when unavailable.
- [ ] Never read or modify another project's private management state.
