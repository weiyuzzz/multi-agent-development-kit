# ADR-0004: Reserved is preauthorization, not remote wake-up

- Status: Accepted
- Decision: A Worker may continue a valid Reserved assignment in the same still-running Session after completing its Active task. A waiting/ended Session requires user action to resume.
- Rationale: Avoids assuming all agent platforms expose cross-session messaging or wake-up APIs.
- Consequence: Assignment Packets must explicitly say whether same-session continuation is authorized.
