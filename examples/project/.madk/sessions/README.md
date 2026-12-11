# Project Sessions

The adapter creates one immutable JSON record at `.madk/sessions/{session_id}.json` when an enabled Agent runs `madk github register-session`.

Each record binds the Session ID to the current project, Agent ID, account ID, and authenticated GitHub user ID. A Handoff Report's `from_session_id` must resolve to a record owned by the authenticated Worker submitting that report.

Session IDs are unique within a project and cannot be reassigned to another Agent. Session registration is idempotent. The corresponding `session.registered` Ownership Event is stored in the project event history.

This directory is managed by the adapter. Do not manually edit or reassign Session records.
