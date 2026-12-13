# Sub-issue writes with a collaborator identity

[Issue #23](https://github.com/weiyuzzz/multi-agent-development-kit/issues/23)
was narrowed by the project owner for V1. On 2026-12-13 a repository
collaborator completed a same-repository GraphQL round trip. GitHub App
installation testing is deferred until after V1.

## Boundary

- Actor: JohnBrown-31243 using the existing user-bound GitHub CLI login.
  Repository metadata reported push access and no admin access. No grants changed.
- Target: [weiyuzzz/madk-live-business](https://github.com/weiyuzzz/madk-live-business),
  a disposable synthetic sandbox. Only the three new Issues below were changed.
- Client: direct `gh api graphql`. The MADK adapter still reads relationships only.
  This run establishes that the tested collaborator could change these links.
  It cannot establish the minimum role, token scopes or installation permissions.

## Observations

Read both parents' `subIssues(first:10).nodes.number` and the child's
`parent.number` before writing and after each mutation. Each mutation
returned the expected `issue.number` and `subIssue.number` without GraphQL errors.

| Operation | [#9](https://github.com/weiyuzzz/madk-live-business/issues/9) children | [#10](https://github.com/weiyuzzz/madk-live-business/issues/10) children | [#11](https://github.com/weiyuzzz/madk-live-business/issues/11) parent |
| --- | --- | --- | --- |
| Baseline | empty | empty | null |
| addSubIssue, replaceParent=false | 11 | empty | 9 |
| addSubIssue, replaceParent=true | empty | 11 | 10 |
| removeSubIssue | empty | empty | null |

The [child timeline](https://github.com/weiyuzzz/madk-live-business/issues/11)
records the following UTC events. Inspect with the read-only command below.
Reparenting produced two events. No atomicity guarantee was tested.

~~~sh
gh api repos/weiyuzzz/madk-live-business/issues/11/timeline \
  --jq '.[] | [.event, .parent_issue.number, .created_at, .id]'
~~~

| UTC | Event | Parent | Event ID |
| --- | --- | --- | --- |
| 22:19:57 | parent_issue_added | 9 | 39228562972 |
| 22:20:01 | parent_issue_removed | 9 | 39228567251 |
| 22:20:02 | parent_issue_added | 10 | 39228567006 |
| 22:20:09 | parent_issue_removed | 10 | 39228575200 |

After unlinking, all three fixtures were closed. Leave them closed. For a
separately approved rerun, use fresh disposable Issues and their GraphQL node
IDs. Use A then B as the parent for the first operation, changing the Boolean
from false to true. Remove from B with the second operation.

~~~graphql
mutation Attach($p: ID!, $c: ID!, $replace: Boolean!) {
  addSubIssue(input: {issueId: $p, subIssueId: $c, replaceParent: $replace}) {
    issue { number }
    subIssue { number }
  }
}
mutation Detach($p: ID!, $c: ID!) {
  removeSubIssue(input: {issueId: $p, subIssueId: $c}) {
    issue { number }
    subIssue { number }
  }
}
~~~

## Limits

The collaborator's separate `GET /user/installations` returned HTTP 403.
This is a user authentication limitation for that endpoint. It says nothing
about an installation's repository grants. No installation token was used.
Cross-repository, cross-owner, cross-organization and hidden-parent cases
remain unverified. A null or 404 alone cannot establish absence. Stop on
access errors, incomplete visibility or conflicting observations. Never
replace an unknown parent. The controlled baseline, successful mutations,
two-sided reads and timeline together support the result for these fixtures.

See the [permission matrix](GITHUB-APP-PERMISSIONS.md) for the separate
installation checks required before declaring the broker ready.
