# ADR-0003: PR creation releases the Worker execution lease

- Status: Historical v1 decision. Superseded for v2 by [the supervised release transition](../OUTCOME-WORKFLOW.md#protocol-migration).
- Decision: After creating a PR and publishing the required delivery report, the Worker releases its Active execution lease. The Issue remains In Review until merge.
- Rationale: Separates implementation capacity from Leader review capacity.
- Consequence: Changes Requested enter a Rework Queue. Rework does not preempt the original Worker's current Active task.
