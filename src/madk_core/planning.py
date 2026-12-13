"""Outcome plans belong to the project, never to the requesting Worker."""

from .errors import PolicyViolation
from .issue_ref import validate_issue_ref

REASONS = ("dependency", "risk", "environment", "capacity", "independent_outcome", "handoff")
COUNTERS = ("spent", "stalled", "simulation_rounds", "forecast_rises")
STATES = ("ready", "blocked", "accepted", "deferred")


def require(value, reason):
    if not value:
        raise PolicyViolation(f"Dispatch blocked: {reason}")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_plan(plan):
    require(
        isinstance(plan, dict)
        and set(plan) == {"version", "paused", "outcomes"}
        and plan["version"] == "1.0"
        and type(plan["paused"]) is bool
        and isinstance(plan["outcomes"], dict),
        "invalid plan",
    )
    for issue, rule in plan["outcomes"].items():
        require(text(issue), "invalid requirement")
        validate_issue_ref(issue)
        fields = {"goal", "scope", "acceptance_criteria", "budget", "state", "split", *COUNTERS}
        require(
            isinstance(rule, dict)
            and set(rule) == fields
            and text(rule["goal"])
            and rule["state"] in STATES,
            "invalid outcome",
        )
        for key in ("scope", "acceptance_criteria"):
            require(
                isinstance(rule[key], list) and rule[key] and all(map(text, rule[key])),
                "missing scope or acceptance",
            )
        for key in ("budget", *COUNTERS):
            require(type(rule[key]) is int and rule[key] >= int(key == "budget"), "invalid effort")
        split = rule["split"]
        if split is not None:
            require(
                isinstance(split, dict)
                and set(split) == {"reason", "impact"}
                and split["reason"] in REASONS
                and text(split["impact"]),
                "unsupported split",
            )


def check_dispatch(plan, packet, history=()):
    """Pure check shared by previews and each publication attempt."""
    validate_plan(plan)
    require(not plan["paused"], "paused")
    issue = packet["issue_ref"]
    rule = plan["outcomes"].get(issue)
    require(rule is not None, "outside agreed scope")
    require(rule["state"] == "ready", rule["state"])
    require(
        rule["stalled"] < 2 and rule["simulation_rounds"] < 3 and rule["forecast_rises"] < 2,
        "replan before further dispatch",
    )
    require(
        packet["goal"] == rule["goal"]
        and packet["scope"]
        and set(packet["scope"]) <= set(rule["scope"])
        and packet["acceptance_criteria"] == rule["acceptance_criteria"],
        "goal, scope or acceptance changed",
    )
    require(
        packet["tests"]
        and packet["delivery"]
        and all(map(text, packet["tests"] + packet["delivery"])),
        "incomplete delivery",
    )
    for event in history:
        require(isinstance(event, dict) and event.get("project_id") == packet["project_id"]
                and text(event.get("event_type")) and text(event.get("aggregate_id"))
                and isinstance(event.get("payload"), dict), "invalid or foreign event history")
    prior = [
        e["payload"]
        for e in history
        if e["event_type"] == "assignment.created"
        and e["project_id"] == packet["project_id"]
        and e["payload"].get("issue_ref") == issue
        and e["aggregate_id"] != packet["assignment_id"]
    ]
    require(not prior or rule["split"] is not None, "missing split rationale")
    points = [row.get("points") for row in prior]
    require(all(type(p) is int and p > 0 for p in points), "unknown prior effort")
    projected = max(rule["spent"], sum(points)) + packet["points"]
    require(2 * projected <= 3 * rule["budget"], "over 150% of original budget")
    return {"issue_ref": issue, "projected_points": projected, "execution_authorized": False}
