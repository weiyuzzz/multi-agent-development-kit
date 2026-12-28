"""Shared gates and deterministic, capacity-limited Leader recommendations."""

from collections import Counter
from pathlib import PurePosixPath

from .control import project_state
from .errors import PolicyViolation
from .planning import check_dispatch, require
from .quota_scheduling import suggest_schedule


def _paths(rule):
    paths = set()
    for name in rule["scope"]:
        path = PurePosixPath(name.replace("\\", "/").casefold())
        require(
            path.parts
            and not path.is_absolute()
            and ".." not in path.parts
            and not any(x in name for x in ":*?[]"),
            "explicit relative paths required",
        )
        paths.add(path)
    return paths


def overlap(policies, a, b):
    rules = policies["dispatch"]["outcomes"]
    tasks = policies["outcome_control"]["tasks"]
    if a == b or set(tasks[a]["resources"]).intersection(tasks[b]["resources"]):
        return True
    if a.split("#")[0].casefold() != b.split("#")[0].casefold():
        return False
    return any(
        p == q or p in q.parents or q in p.parents
        for p in _paths(rules[a])
        for q in _paths(rules[b])
    )


def _closed(events, leader):
    """Delivery alone leaves the slot occupied until a matching Leader release."""
    closed = set()
    delivered = {}
    for event in events:
        key, kind, data = event["aggregate_id"], event["event_type"], event["payload"]
        if kind == "lease.released":
            assignment = data["assignment_id"]
            report = delivered.get(assignment)
            if (
                not report
                or event["actor_id"] != leader
                or event["aggregate_type"] != "execution_lease"
                or key != "delivery-" + assignment
                or data
                != dict(report, reason="pr_created", stopped_session=report["from_session_id"])
            ):
                raise PolicyViolation("Unverified release")
            closed.add(assignment)
        elif event["aggregate_type"] == "assignment":
            if kind == "assignment.delivered":
                delivered[key] = data
            elif kind == "assignment.handed_off" or (
                kind in ("assignment.completed", "assignment.cancelled")
                and event["actor_id"] == leader
            ):
                closed.add(key)
    return closed


def occupied(project, events, registry, skip=None):
    """Replay the same verified releases as the Worker; never infer release from PRs."""
    leader = project["leader"]["agent_id"]
    require(all(e["project_id"] == project["project_id"] for e in events), "foreign event")
    closed = _closed(events, leader)
    accounts = {a["agent_id"]: a["account_id"] for a in registry["agents"]}
    result = []
    for e in events:
        if e["event_type"] != "assignment.created" or e["aggregate_id"] in closed:
            continue
        if e["aggregate_id"] == skip:
            continue
        p = e["payload"]
        name = p.get("preferred_worker_agent_id")
        require(
            name in accounts and p["issue_ref"] in project["policies"]["dispatch"]["outcomes"],
            "unreconciled ownership",
        )
        result.append((accounts[name], p["issue_ref"], name, p["assignment_type"]))
    return result


def check_outcome(policies, issue, worker, points, *, projection=None):
    """Shared project-level admission for the adapter and in-process engine."""
    control = policies["outcome_control"]
    require(issue in control["tasks"], "outside approved milestone")
    state = (projection or project_state(policies))["items"][issue]
    task = control["tasks"][issue]
    require(state["reason"] in ("ready", "resume"), state["reason"])
    require(worker in task["workers"], "worker not approved for outcome")
    require(points == task["points"], "estimate changed")
    _paths(policies["dispatch"]["outcomes"][issue])
    return state


def gate(project, packet, events, registry=None, *, starting=False, _projection=None):
    policies = project["policies"]
    plan = policies.get("dispatch")
    result = check_dispatch(plan, packet, events)
    if "rework_of" in packet:
        from .lifecycle import check_attempt
        require("lifecycle" in policies, "unmanaged rework")
        check_attempt(project, packet, events)
    if starting:
        require(
            any(
                e["event_type"] == "assignment.created"
                and e["aggregate_id"] == packet["assignment_id"]
                for e in events
            )
            and packet["assignment_id"] not in _closed(events, project["leader"]["agent_id"]),
            "no current assignment",
        )
    control = policies.get("outcome_control")
    if control is None:
        return dict(result, manual_review=bool(packet.get("dependencies")))
    issue = packet["issue_ref"]
    task = control["tasks"][issue]
    state = check_outcome(
        policies,
        issue,
        packet["preferred_worker_agent_id"],
        packet["points"],
        projection=_projection,
    )
    require(packet["dependencies"] == task["depends"], "estimate or dependency changed")
    require(
        packet["project_id"] == project["project_id"]
        and packet["created_by_leader"] == project["leader"]["agent_id"],
        "wrong authority",
    )
    worker = packet["preferred_worker_agent_id"]
    require(registry is not None, "registry required")
    agents = {a["agent_id"]: a for a in registry["agents"]}
    require(worker in agents and agents[worker]["status"] == "enabled", "worker unavailable")
    require(
        project["leader"]["agent_id"] != worker or project["leader"]["mode"] != "manager_only",
        "leader is not a worker",
    )
    old = next(
        (
            e
            for e in events
            if e["event_type"] == "assignment.created"
            and e["aggregate_id"] == packet["assignment_id"]
        ),
        None,
    )
    if starting:
        require(old and old["payload"].get("baseline") == control["baseline"], "stale assignment")
    if old:
        require(old["payload"].get("baseline") == control["baseline"], "changed baseline")
    busy = occupied(project, events, registry, packet["assignment_id"])
    reserved = packet["assignment_type"] == "reserved" and not starting
    require(
        reserved or sum(mode != "reserved" for _, _, _, mode in busy) < control["concurrency"],
        "concurrency limit",
    )
    for account, other, name, mode in busy:
        if reserved:
            require(mode != "reserved" or name != worker, "reservation occupied")
        else:
            require(
                mode == "reserved" or agents[worker]["account_id"] != account, "account occupied"
            )
        require(not overlap(policies, issue, other), "overlapping scope")
    floor = max(state["spent"], plan["outcomes"][issue]["spent"])
    require(
        2 * (floor + (0 if old else packet["points"])) <= 3 * plan["outcomes"][issue]["budget"],
        "over budget",
    )
    return dict(result, manual_review=bool(packet["dependencies"]), baseline=control["baseline"])


def recommend(project, events, registry, workers):
    """Maximum cardinality within ordered outcomes via augmenting account paths."""
    policies = project["policies"]
    c = policies["outcome_control"]
    tasks = c["tasks"]
    rules = policies["dispatch"]["outcomes"]
    report = project_state(policies)
    # An observed stale/unknown heartbeat is never positive execution evidence.
    # Offline what-if rows without telemetry are explicitly manual-only.
    heartbeats = {w["worker"]: w.get("heartbeat") for w in workers}
    accounts = {a["agent_id"]: a["account_id"] for a in registry["agents"]}
    require(
        len(accounts) == len(registry["agents"]) and all(accounts.values()), "ambiguous accounts"
    )
    require(len({w["worker"] for w in workers}) == len(workers), "duplicate capacity readings")
    # Keep busy aliases even if offline. Do not deduplicate idle aliases until
    # after each outcome's worker allowlist has been applied.
    schedule = suggest_schedule(workers, accounts=accounts, keep_aliases=True)
    available = {}
    for row in schedule["available"]:
        name = row["worker"]
        if name not in accounts:
            continue
        available[name] = row["remaining_percent"]
    unlocks = Counter(d for task in tasks.values() for d in task["depends"])
    current = occupied(project, events, registry)
    slots = c["concurrency"] - sum(mode != "reserved" for _, _, _, mode in current)
    choices = {}
    selected = {}

    def fit(issue, seen):
        # Preserve earlier preferences whenever an unused account suffices.
        for worker in sorted(choices[issue], key=lambda w: accounts[w] in selected):
            account = accounts[worker]
            if account in seen:
                continue
            seen.add(account)
            if account not in selected or fit(selected[account][0], seen):
                selected[account] = (issue, worker)
                return True
        return False

    for issue, row in report["items"].items():
        if row["reason"] not in ("ready", "resume"):
            continue
        if any(other == issue for _, other, _, _ in current):
            row["reason"] = "occupied"
            continue
        t = tasks[issue]
        candidates = []
        rejected = []
        for name in t["workers"]:
            if name not in available or name not in accounts:
                continue
            packet = dict(
                rules[issue],
                issue_ref=issue,
                project_id=project["project_id"],
                assignment_id=None,
                assignment_type="active",
                points=t["points"],
                preferred_worker_agent_id=name,
                dependencies=t["depends"],
                created_by_leader=project["leader"]["agent_id"],
                tests=["preview"],
                delivery=["preview"],
            )
            try:
                gate(project, packet, events, registry, _projection=report)
            except PolicyViolation as exc:
                rejected.append(str(exc).removeprefix("Dispatch blocked: "))
                continue
            candidates.append(name)
        if not candidates:
            row["reason"] = rejected[0] if rejected else "capacity"
            continue
        previous = next(
            (
                e["payload"].get("preferred_worker_agent_id")
                for e in reversed(events)
                if e["event_type"] == "assignment.created" and e["payload"]["issue_ref"] == issue
            ),
            None,
        )
        choices[issue] = sorted(candidates, key=lambda w: (w != previous, -available[w], w))

    def rank(i):
        return (
            tasks[i]["priority"],
            not report["items"][i]["resume"],
            -unlocks[i],
            len({accounts[n] for n in choices[i]}),
            tasks[i]["points"],
            i,
        )

    for i in sorted(choices, key=rank):
        row = report["items"][i]
        if len(selected) >= slots:
            row["reason"] = "concurrency"
        elif any(overlap(policies, i, j) for j, _ in selected.values()):
            row["reason"] = "conflict"
        elif not fit(i, set()):
            row["reason"] = "capacity"
    automation = policies.get("lifecycle", {})
    for i, w in selected.values():
        report["items"][i].update(
            worker=w,
            priority=tasks[i]["priority"],
            unlocks=unlocks[i],
            manual_review=heartbeats[w] is None or bool(tasks[i]["depends"]) and (
                automation.get("mode") not in ("supervised", "auto_dispatch", "auto_delivery")
                or i not in automation["tasks"]
            ),
        )
    return report
