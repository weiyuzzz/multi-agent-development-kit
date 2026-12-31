# Phase 01 review · Refs #51

Reviewed the policy projection, account matching, admission gates, Worker handoff, CLI bridges and project overview against MADK-01 through MADK-07. GSD supplied phase scope. Review and testing were local, without a second model.

| Finding | Resolution and regression |
| --- | --- |
| A failed attempt followed by its verified fix incorrectly required replanning. | Count the failure once. Resume the original outcome at equal priority, keeping drift, pause, authority and budget checks. Exercise claim, supervised execution, delivery and Leader review in a temporary Git repository. |
| Wrong-version evidence cleared a stall. Revalidation could still appear stalled. | Use the same candidate test for credit and drift. Replay stale, current and revoked decisions. |
| Accepted intermediate nodes hid revoked prerequisites. | Propagate unsatisfied dependencies in topological order through preview and admission. Retain separate evidence for each node. |
| Busy account aliases could appear idle. Flexible tasks could unnecessarily displace earlier choices. | Check account occupancy before heartbeat filtering and matching. Try free accounts first, then augment when needed. |
| Incomplete quota readings could crash scheduling. The generic capacity list ignored observed heartbeat status. | Mark missing or unverified readings for verification. Apply the same availability checks across views. |

The supervised tests use local Git, real subprocess tests, synthetic approvals, an in-memory GitHub client and a deterministic development stub. No model calls, live devices, production writes or merge. Acceptance decisions remain reviewed inputs. The software cannot independently attest the contents behind an evidence reference.
