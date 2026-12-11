# ADR-0007: Issue comment publication and reconciliation

- Status: Accepted
- Scope: Assignment Packet and Handoff Report comments in Business Issues.

## Decision

The three persisted representations have distinct authority:

1. Ownership Events are the authoritative append-only audit record of lifecycle transitions.
2. Immutable JSON artifacts in the Project MADK Repository are the canonical complete Assignment/Handoff payloads.
3. GitHub Issue comments are human-facing projections. They are repairable and are never used as the authoritative payload source.

Publication remains ordered: append the event, create the immutable artifact, then publish the marked Issue comment. Sequential retries reuse the event idempotency key and immutable artifact path/content.

## Concurrency strategy

The MVP does not implement a serialized publisher or GitHub App queue. GitHub's Issue-comment POST endpoint does not expose an idempotency key or conditional-create operation. A process-local lock is not a distributed lock and cannot serialize separate Agents or hosts. A real queue requires a hosted single-writer service and operational infrastructure, which are outside the current adapter MVP.

Instead, the adapter:
- scans all pages for the stable marker before posting;
- compares parsed JSON payloads semantically against the canonical artifact;
- scans again after POST to detect a concurrent publisher that has already created the same marker;
- returns deterministic duplicate IDs for equivalent payloads;
- fails closed when any marker payload is malformed or differs from the canonical artifact;
- detects duplicates/conflicts during reads;
- exposes a read-only reconciliation command that compares events, artifacts, and comments.

This provides deterministic detection and recoverable at-least-once publication, not exactly-once comments. A second POST can still land after a publisher's postflight scan; subsequent reads or reconciliation reveal it.

## Reconciliation policy

- The lowest numeric comment ID is reported as the deterministic reference when equivalent duplicates exist.
- Other equivalent IDs are reported as duplicates for human review.
- Conflicting payloads are reported by comment ID and are never silently accepted as idempotent.
- Reconciliation never deletes, edits, hides, or rewrites any comment. Human-authored content is outside the marker scan and remains untouched.
- Missing comments are reported as incomplete; rerunning the same publication repairs the projection without duplicating the event or immutable artifact.

## Consequences

- Assignment/Handoff readers load canonical payloads from immutable artifacts and verify the corresponding Ownership Event.
- A missing comment does not invalidate a recorded artifact, but duplicate or conflicting comments cause strict reads to fail closed.
- Strict exactly-once publication may be added later through a durable hosted single-writer/queue if operational requirements justify it.
