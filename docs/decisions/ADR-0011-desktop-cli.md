# ADR-0011 · Desktop and CLI product boundary

Accepted by the owner on 2026-12-31. Applies to MADK itself.

The standalone Web interface, login service, browser pairing, local HTTP demo
and administration site are retired. This supersedes the interface assumptions
in earlier decisions. Their authorization, audit and project boundaries remain.
Reintroduction requires a new explicit owner decision.

Use [Desktop](../v3-desktop/D01.zh-CN.md) for local observation and the
[CLI](../INSTALL-GUIDE.md) for supervised operations. Desktop React, Electron,
trusted local IPC, WebSockets, authorized GitHub calls and optional Hub reads
remain in scope. No retired administrative write transfers to a Worker or Leader.
Keep old actor IDs and event history intact.

## Upgrade

Stop the old launcher and any separate login service under the operator's
normal change procedure. Revoke obsolete grants and review old deployment
credentials with their owner. Upgrading the toolkit cannot stop existing
services or erase old installations. Retain private audit records.
Use a fresh environment. For broker or signed device support install
`.[broker]` or `.[device,broker]` instead of the former login extra.

In-process consumers use `madk_core.read_access` with
[the monitoring request schema](../../schemas/monitoring/request.schema.json),
`madk_core.public_progress.snapshot` and `madk_core.review_watch.reviews`.
There is no replacement HTTP listener. The shared timeline projection is
still tested independently. Desktop D05 presentation requires separate evidence.
Do not count archived Issues, old browser checks or local projections as
desktop acceptance. Historical [CI requirements](../CI.zh-CN.md) remain exact.
