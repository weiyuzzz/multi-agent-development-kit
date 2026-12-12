"""Offline acceptance of a complete, ordered synthetic trace for one cloud task."""

from dataclasses import dataclass

EXPECTED_REPLY = "MADK-R3-OK"
COMMON = {"type", "task_id", "seq", "elapsed_ms"}
COUNTS = {"submissions": 1, "attempts": 1, "executions": 1, "tool_calls": 0, "files_changed": 0}


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str
    lease: str = "held"
    retry: bool = False


def verify(trace: dict, *, expected_task_id: str, timeout_ms: int) -> Verdict:
    """The expected identity and budget come from the supervisor, never the trace."""
    if (
        type(expected_task_id) is not str
        or not expected_task_id.strip()
        or expected_task_id.strip() != expected_task_id
        or type(timeout_ms) is not int
        or timeout_ms <= 0
    ):
        return Verdict("unknown", "invalid_plan")
    if (
        type(trace) is not dict
        or trace.keys() != {"schema_version", "events"}
        or type(trace["schema_version"]) is not int
        or trace["schema_version"] != 1
        or type(trace["events"]) is not list
    ):
        return Verdict("unknown", "invalid_trace")

    previous = 0
    phase = "submit"
    failure = None
    for index, event in enumerate(trace["events"], 1):
        if type(event) is not dict or not COMMON <= event.keys():
            return Verdict("unknown", "missing_fields")
        if type(event["task_id"]) is not str or event["task_id"] != expected_task_id:
            return Verdict("unknown", "identity_mismatch")
        elapsed = event["elapsed_ms"]
        if (
            type(event["seq"]) is not int
            or event["seq"] != index
            or type(elapsed) is not int
            or elapsed < previous
        ):
            return Verdict("unknown", "invalid_order")
        if elapsed >= timeout_ms:
            return Verdict("unknown", "timeout")
        previous = elapsed
        kind = event["type"]
        if phase == "submit" and kind == "submitted" and event.keys() == COMMON:
            phase = "observe"
        elif phase == "observe" and kind == "running" and event.keys() == COMMON:
            continue
        elif phase == "observe" and kind == "terminal":
            if (
                event.keys() != COMMON | {"status", "reply"}
                or type(event["reply"]) is not str
                or event["status"] not in ("succeeded", "failed", "cancelled")
            ):
                return Verdict("unknown", "invalid_terminal")
            if event["status"] != "succeeded":
                failure = "unsuccessful"
            elif event["reply"] != EXPECTED_REPLY:
                failure = "unexpected_reply"
            phase = "audit"
        elif phase == "audit" and kind == "audit":
            if (
                event.keys() != COMMON | COUNTS.keys() | {"complete"}
                or event["complete"] is not True
                or any(type(event[key]) is not int or event[key] < 0 for key in COUNTS)
            ):
                return Verdict("unknown", "incomplete_audit")
            for key, expected in COUNTS.items():
                if event[key] != expected:
                    failure = key
                    break
            phase = "closed"
        else:
            return Verdict("unknown", "unexpected_event")

    if phase != "closed":
        return Verdict("unknown", "incomplete_trace")
    if failure:
        return Verdict("failed", failure)
    return Verdict("passed", "synthetic_evidence_only")
