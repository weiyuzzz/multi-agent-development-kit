"""Project-owned automation and immutable, reviewed attempts. No platform calls."""

import hashlib
import json
import re

from .control import project_state
from .decisions import _target
from .planning import require


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def validate(policies):
    spec = policies["lifecycle"]
    control = policies["outcome_control"]
    require(
        set(spec) == {"mode", "baseline", "tasks", "feedback"}
        and spec["mode"] in ("manual", "supervised", "auto_dispatch", "auto_delivery")
        and spec["baseline"] == control["baseline"]
        and isinstance(spec["feedback"], dict)
        and isinstance(spec["tasks"], dict)
        and spec["tasks"].keys() <= control["tasks"].keys(),
        "invalid lifecycle policy",
    )
    for row in spec["tasks"].values():
        require(
            set(row) - {"context_budget"} == {"tests", "read_first"}
            and type(row.get("context_budget", 1)) is int
            and row.get("context_budget", 1) > 0
            and row["tests"]
            and len(set(row["read_first"])) == len(row["read_first"])
            and all(
                isinstance(v, list) and all(isinstance(i, str) and i.strip() for i in v)
                for v in (row["tests"], row["read_first"])
            ),
            "invalid task commands",
        )
    for key, note in spec["feedback"].items():
        require(
            re.fullmatch(r"asg_[a-f0-9]{32}", key)
            and isinstance(note, str)
            and note.strip()
            and len(note) <= 1000
            and any(
                b["id"] == "review-" + key
                and any(d["result"] == "rejected" for d in b["decisions"])
                for b in control["batches"]
            ),
            "invalid revision request",
        )


def review_for(config, key):
    return next(
        (b for b in config["policies"]["outcome_control"]["batches"] if b["id"] == "review-" + key),
        None,
    )


def attempt_id(config, issue, previous):
    baseline = config["policies"]["outcome_control"]["baseline"]
    return "asg_" + digest([config["project_id"], baseline, issue, previous])[:32]


def revision_source(config, packet):
    """Find feedback for an authorized packet, never authority to restore files.

    A takeover retains the managed branch of the rework attempt but gets a
    new ID. Match that branch to its exact rejected delivery.
    """
    if "rework_of" in packet:
        return packet["rework_of"]
    issue = packet["issue_ref"]
    for batch in config["policies"]["outcome_control"]["batches"]:
        if not batch["id"].startswith("review-"):
            continue
        key = batch["id"].removeprefix("review-")
        if packet["branch"] == "madk/" + attempt_id(config, issue, key):
            require(
                batch["issue"] == issue
                and key in config["policies"]["lifecycle"]["feedback"]
                and any(d["result"] == "rejected" for d in batch["decisions"]),
                "inconsistent rework feedback",
            )
            return key
    return None


def packet_for(config, issue, worker, previous=None):
    policies = config["policies"]
    control = policies["outcome_control"]
    task = control["tasks"][issue]
    spec = policies["lifecycle"]["tasks"][issue]
    rule = policies["dispatch"]["outcomes"][issue]
    key = attempt_id(config, issue, previous)
    packet = {
        "schema_version": "1.0",
        "assignment_id": key,
        "issue_ref": issue,
        "project_id": config["project_id"],
        "created_by_leader": config["leader"]["agent_id"],
        "preferred_worker_agent_id": worker,
        "assignment_type": "active",
        "goal": rule["goal"],
        "scope": rule["scope"],
        "out_of_scope": [],
        "acceptance_criteria": rule["acceptance_criteria"],
        "dependencies": task["depends"],
        "points": task["points"],
        "branch": "madk/" + key,
        "tests": spec["tests"],
        "read_first": spec["read_first"],
        "delivery": ["Push checkpoint, open PR and persist delivery evidence"],
        "reserved_continuation_authorized": False,
    }
    if "delivery_repository" in task:
        packet["delivery_repository"] = task["delivery_repository"]
    if "context_budget" in spec:
        packet["context_budget"] = spec["context_budget"]
    if previous:
        packet["rework_of"] = previous
    return packet


def check_attempt(config, packet, events, *, closed):
    """A release by itself never grants a second attempt."""
    key = packet["assignment_id"]
    issue = packet["issue_ref"]
    previous = packet["rework_of"]
    history = [
        e
        for e in events
        if e["event_type"] == "assignment.created"
        and e["payload"]["issue_ref"] == issue
        and e["aggregate_id"] != key
    ]
    batch = review_for(config, previous)
    require(
        history
        and history[-1]["aggregate_id"] == previous
        and history[-1]["payload"].get("baseline")
        == config["policies"]["outcome_control"]["baseline"]
        and _target(issue, history[-1]["payload"]) == _target(issue, packet)
        and previous in closed
        and any(
            e["event_type"] == "lease.released" and e["payload"]["assignment_id"] == previous
            for e in events
        )
        and issue in config["policies"]["lifecycle"]["tasks"]
        and previous in config["policies"]["lifecycle"]["feedback"]
        and batch
        and batch["issue"] == issue
        and any(
            e["event_type"] == "assignment.delivered"
            and e["aggregate_id"] == previous
            and all(d["sha"] == e["payload"]["checkpoint_commit"] for d in batch["decisions"])
            for e in events
        )
        and packet == packet_for(config, issue, packet["preferred_worker_agent_id"], previous),
        "unverified rework",
    )


def project_review(config, packet, decisions, spent, feedback):
    """Build a new config in memory. Publication requires authenticated review and CAS."""
    from copy import deepcopy

    proposal = deepcopy(config)
    policies = proposal["policies"]
    issue = packet["issue_ref"]
    key = packet["assignment_id"]
    control = policies["outcome_control"]
    rule = policies["dispatch"]["outcomes"][issue]
    ids = [row["id"] for row in control["tasks"][issue]["criteria"]]
    require(
        [d["id"] for d in decisions] == ids
        and decisions
        and all(d["result"] in ("accepted", "rejected") for d in decisions),
        "supply one decision per criterion in order",
    )
    rejected = any(d["result"] == "rejected" for d in decisions)
    require(
        (bool(feedback.strip()) if rejected else feedback == ""),
        "supply feedback only for rejected work",
    )
    batch = {
        "id": "review-" + key,
        "issue": issue,
        "kind": "delivery",
        "spent": spent,
        "remaining": None if rejected else 0,
        "bug": None,
        "decisions": decisions,
    }
    prior = review_for(config, key)
    if prior:
        require(
            prior == batch and policies["lifecycle"]["feedback"].get(key, "") == feedback,
            "conflicting review",
        )
        return proposal
    require(rule["state"] == "ready", "reconcile outcome before review")
    control["batches"].append(batch)
    if rejected:
        policies["lifecycle"]["feedback"][key] = feedback
        rule["split"] = {"reason": "risk", "impact": "Rejected delivery " + key}
    else:
        rule["state"] = "accepted"
    result = project_state(policies)["items"][issue]
    require(
        rejected or result["complete"] and not result["dependencies"],
        "stale or incomplete evidence",
    )
    validate(policies)
    return proposal
