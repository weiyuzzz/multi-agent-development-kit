"""Shared gates and deterministic, capacity-limited Leader recommendations."""

import re
from collections import Counter
from pathlib import PurePosixPath

from .control import project_state
from .errors import PolicyViolation
from .historical import cancelled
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


def _target(issue, source):
    repo = source.get("delivery_repository", issue.split("#")[0])
    require(
        isinstance(repo, str) and re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repo),
        "unresolved delivery repository",
    )
    return repo.casefold()


def overlap(policies, a, b, *, target_a=None, target_b=None):
    rules = policies["dispatch"]["outcomes"]
    tasks = policies["outcome_control"]["tasks"]
    if a == b or set(tasks[a]["resources"]).intersection(tasks[b]["resources"]):
        return True
    if (target_a or _target(a, tasks[a])) != (target_b or _target(b, tasks[b])):
        return False
    return any(
        p == q or p in q.parents or q in p.parents
        for p in _paths(rules[a])
        for q in _paths(rules[b])
    )


def verify_handoff_release(event, handoff, leader):
    """Bind a Leader stop attestation to one immutable GitHub handoff."""
    assignment = handoff["aggregate_id"]
    report = handoff["payload"]
    require(
        event["event_type"] == "lease.released"
        and event["aggregate_type"] == "execution_lease"
        and event["aggregate_id"] == "handoff-" + assignment
        and event["actor_id"] == leader
        and event["project_id"] == handoff["project_id"]
        and event["idempotency_key"] == "lease.released:" + assignment
        and report.get("from_session_id")
        and report.get("handoff_id")
        and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", report.get("checkpoint_commit", ""))
        and event["payload"]
        == dict(
            report,
            assignment_id=assignment,
            reason="handoff",
            stopped_session=report["from_session_id"],
        ),
        "unverified handoff release",
    )


def supervised_receipt(event, assignment):
    """Recognize the managed release namespace, not proof of release."""
    return (
        event["aggregate_id"] in (f"delivery-{assignment}", f"handoff-{assignment}")
        or event.get("idempotency_key") == f"lease.released:{assignment}"
    )


def check_lease_sources(events):
    """A supervised receipt never clears a separate start, even on ID collision."""
    started = set()
    supervised = set()
    for event in events:
        if event["event_type"] == "assignment.started":
            started.add(event["aggregate_id"])
        elif event["event_type"] == "lease.released":
            key = event["payload"]["assignment_id"]
            if supervised_receipt(event, key):
                supervised.add(key)
    require(started.isdisjoint(supervised), "supervised receipt conflicts with explicit lease")


def _closed(events, leader):
    """Delivery alone leaves the slot occupied until a matching Leader release."""
    check_lease_sources(events)
    terminal = cancelled(events)
    closed = set()
    delivered = {}
    handoffs = {}
    created = {}
    for event in events:
        key, kind, data = event["aggregate_id"], event["event_type"], event["payload"]
        if kind == "lease.released":
            assignment = data["assignment_id"]
            require(assignment not in closed, "duplicate release")
            if assignment in terminal:
                closed.add(assignment)
                continue
            if assignment in handoffs:
                original = created.get(assignment)
                handoff = handoffs[assignment]
                require(
                    original
                    and original["actor_id"] == leader
                    and original["project_id"] == handoff["project_id"]
                    and original["payload"].get("preferred_worker_agent_id") == handoff["actor_id"]
                    and original["payload"].get("assignment_type") == "active"
                    and all(
                        original["payload"].get(k) == handoff["payload"][k]
                        for k in ("branch", "issue_ref")
                    ),
                    "inconsistent handoff ownership",
                )
                verify_handoff_release(event, handoff, leader)
                closed.add(assignment)
                continue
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
            if kind == "assignment.created":
                require(key not in created and key not in handoffs, "duplicate assignment")
                created[key] = event
            elif kind == "assignment.delivered":
                require(key not in handoffs, "handoff awaits release")
                delivered[key] = data
            elif kind == "assignment.handed_off":
                require(
                    key not in handoffs and key not in delivered and key not in closed,
                    "duplicate handoff",
                )
                handoffs[key] = event
            elif (
                kind in ("assignment.completed", "assignment.cancelled")
                and event["actor_id"] == leader
            ):
                require(key not in handoffs or key in closed, "handoff awaits release")
                closed.add(key)
    return closed


def occupied(project, events, registry, skip=None):
    """Replay the same verified releases as the Worker; never infer release from PRs."""
    leader = project["leader"]["agent_id"]
    require(all(e["project_id"] == project["project_id"] for e in events), "foreign event")
    closed = _closed(events, leader)
    # A reservation consumes an active slot as soon as it starts. The original
    # creation event stays immutable, so fold the transition before counting.
    started = {e["aggregate_id"] for e in events if e["event_type"] == "assignment.started"}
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
        mode = "active" if e["aggregate_id"] in started else p["assignment_type"]
        result.append((accounts[name], p["issue_ref"], name, mode, _target(p["issue_ref"], p)))
    return result


def check_outcome(
    policies, issue, worker, points, *, projection=None, continuing_reservation=False
):
    """Shared project-level admission for the adapter and in-process engine."""
    control = policies["outcome_control"]
    require(issue in control["tasks"], "outside approved milestone")
    state = (
        projection
        or project_state(
            policies,
            continuing_reservation=continuing_reservation,
        )
    )["items"][issue]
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
    old = next(
        (
            e
            for e in events
            if e["event_type"] == "assignment.created"
            and e["aggregate_id"] == packet["assignment_id"]
        ),
        None,
    )
    control = policies.get("outcome_control")
    closed = _closed(events, project["leader"]["agent_id"])
    terminal = cancelled(events)
    require(not any(e["aggregate_id"] in terminal
                    for e in events if e["event_type"] == "assignment.created"
                    and e["payload"].get("issue_ref", "").casefold() == packet["issue_ref"].casefold()),
            "cancelled outcome")
    if starting:
        require(
            old
            and packet["assignment_id"] not in closed
            and not any(
                e["aggregate_id"] == packet["assignment_id"]
                and e["event_type"] in ("assignment.handed_off", "assignment.delivered")
                for e in events
            ),
            "no current assignment",
        )
    if old:
        require(old["payload"].get("rework_of") == packet.get("rework_of"), "rework binding changed")
    if "rework_of" in packet:
        from .lifecycle import check_attempt

        require(control is not None and "lifecycle" in policies, "unmanaged rework")
        check_attempt(project, packet, events, closed=closed)
    if control is None:
        # A rollback must not turn a managed attempt into a legacy authorization.
        require(
            not any(
                e["event_type"] == "assignment.created"
                and "baseline" in e["payload"]
                and (
                    e["aggregate_id"] not in closed or e["aggregate_id"] == packet["assignment_id"]
                )
                for e in events
            ),
            "restore the approved baseline before dispatch",
        )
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
    if starting:
        require(old and old["payload"].get("baseline") == control["baseline"], "stale assignment")
    if old:
        require(old["payload"].get("baseline") == control["baseline"], "changed baseline")
    target = _target(issue, packet)
    if "delivery_repository" in task:
        require(target == _target(issue, task), "delivery repository changed")
    busy = occupied(project, events, registry, packet["assignment_id"])
    reserved = packet["assignment_type"] == "reserved" and not starting
    require(
        reserved or sum(mode != "reserved" for _, _, _, mode, _ in busy) < control["concurrency"],
        "concurrency limit",
    )
    for account, other, name, mode, other_target in busy:
        if reserved:
            require(mode != "reserved" or name != worker, "reservation occupied")
        else:
            require(
                mode == "reserved" or agents[worker]["account_id"] != account, "account occupied"
            )
        require(
            not overlap(policies, issue, other, target_a=target, target_b=other_target),
            "overlapping scope",
        )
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
    slots = c["concurrency"] - sum(mode != "reserved" for _, _, _, mode, _ in current)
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
        if any(other == issue for _, other, _, _, _ in current):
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
                delivery_repository=t.get("delivery_repository", issue.split("#")[0]),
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
