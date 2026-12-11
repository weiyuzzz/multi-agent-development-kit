# MADK Assignment Packet

- Protocol version: `1.0-draft`
- Assignment ID: `asg_...`
- Project ID: `...`
- Issue: `owner/repository#123`
- Type: `Active` / `Reserved` / `Rework`
- Preferred Worker: `agent-id` (required; this is the authenticated Handoff authorization binding)
- Created by Leader: `leader-agent-id`
- Points: `1 / 2 / 3 / 5 / 8 / 13`
- Branch: `feat/issue-123-short-description`

## Goal

Describe the observable outcome.

## In scope

- ...

## Out of scope

- ...

## Acceptance criteria

- [ ] ...

## Dependencies

- ...

## Tests required

- ...

## Delivery requirements

- [ ] Push commits to the Issue-specific branch.
- [ ] Create a PR referencing the Issue.
- [ ] Report actual test commands and results.
- [ ] Report changed files and known limitations.

## Reserved continuation

`reserved_continuation_authorized: true | false`

If true, the Worker may continue this Reserved task only in the same still-running Session after the current Active task reaches a safe checkpoint and dependencies are satisfied. This does not authorize remote Session wake-up.
