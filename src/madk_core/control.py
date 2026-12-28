"""Deterministic projection of a Leader-reviewed project policy. Never grants authority."""

import re
from collections import Counter
from graphlib import TopologicalSorter

from .planning import require, validate_plan

ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}"
SHA = r"[a-f0-9]{40}"
LIMITS = {"stalled": 2, "simulation_rounds": 3, "forecast_rises": 2, "failures": 3}


def _shape(obj, keys, optional=()):
    required = set(keys.split())
    require(
        isinstance(obj, dict) and required <= obj.keys() <= required.union(optional),
        "invalid control fields",
    )


def _number(n, minimum=0):
    return type(n) is int and n >= minimum


def _matches(value, pattern=ID):
    return isinstance(value, str) and re.fullmatch(pattern, value)


def validate_control(plan, control):
    validate_plan(plan)
    _shape(
        control,
        "version baseline milestone candidate reviewing concurrency tasks batches",
        ("allow_reserved_during_review",),
    )
    require(
        type(control.get("allow_reserved_during_review", True)) is bool,
        "invalid reservation policy",
    )
    tasks = control["tasks"]
    require(
        control["version"] == "1.0"
        and _matches(control["baseline"])
        and _matches(control["milestone"])
        and type(control["reviewing"]) is bool
        and (control["candidate"] is None or _matches(control["candidate"], SHA))
        and _number(control["concurrency"], 1)
        and isinstance(tasks, dict)
        and tasks
        and set(tasks) == set(plan["outcomes"])
        and isinstance(control["batches"], list),
        "invalid control baseline",
    )
    owners = {}
    weights = set()
    for issue, task in tasks.items():
        _shape(task, "priority points depends workers resources criteria", ("delivery_repository",))
        if "delivery_repository" in task:
            require(
                _matches(task["delivery_repository"], r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+"),
                "invalid delivery repository",
            )
        require(
            _number(task["priority"])
            and task["priority"] <= 3
            and _number(task["points"], 1)
            and task["points"] in (1, 2, 3, 5, 8, 13),
            "invalid owner priority or estimate",
        )
        for name in ("workers", "resources", "depends"):
            values = task[name]
            require(
                isinstance(values, list)
                and all(isinstance(v, str) for v in values)
                and len(values) == len(set(values)),
                "invalid task list",
            )
            if name != "depends":
                require(all(_matches(v) for v in values), "invalid capability binding")
        require(
            set(task["depends"]) <= tasks.keys() and issue not in task["depends"],
            "unknown dependency",
        )
        require(
            isinstance(task["criteria"], list)
            and len(task["criteria"]) == len(plan["outcomes"][issue]["acceptance_criteria"]),
            "missing criteria",
        )
        for c, title in zip(
            task["criteria"], plan["outcomes"][issue]["acceptance_criteria"], strict=True
        ):
            _shape(c, "id title weight proof")
            require(
                _matches(c["id"])
                and c["id"] not in owners
                and title == c["title"]
                and c["proof"] in ("product", "release", "device")
                and (c["weight"] is None or _number(c["weight"], 1)),
                "invalid criterion",
            )
            owners[c["id"]] = issue
            weights.add(c["weight"] is not None)
    require(len(weights) == 1, "partial weights")
    left = set(tasks)
    while left:
        ready = {i for i in left if left.isdisjoint(tasks[i]["depends"])}
        require(ready, "dependency cycle")
        left -= ready
    seen = set()
    for b in control["batches"]:
        _shape(b, "id issue kind spent remaining bug decisions")
        require(
            _matches(b["id"])
            and b["id"] not in seen
            and isinstance(b["issue"], str)
            and b["issue"] in tasks
            and _number(b["spent"])
            and (b["remaining"] is None or _number(b["remaining"]))
            and b["kind"] in ("delivery", "simulation", "failure", "fixed", "replan")
            and (_matches(b["bug"]) if b["kind"] in ("failure", "fixed") else b["bug"] is None)
            and isinstance(b["decisions"], list),
            "invalid or duplicate batch",
        )
        seen.add(b["id"])
        ids = set()
        for d in b["decisions"]:
            _shape(d, "id result evidence sha environment")
            require(
                _matches(d["id"])
                and owners.get(d["id"]) == b["issue"]
                and d["id"] not in ids
                and _matches(d["evidence"])
                and _matches(d["sha"], SHA)
                and d["result"] in ("accepted", "rejected", "revoked")
                and d["environment"] in ("ci", "device", "simulation")
                and (
                    d["result"] != "accepted"
                    or (b["kind"] in ("fixed", "delivery") and d["environment"] != "simulation")
                ),
                "invalid acceptance evidence",
            )
            ids.add(d["id"])


def project_state(policies, *, continuing_reservation=False):
    plan = policies["dispatch"]
    c = policies["outcome_control"]
    validate_control(plan, c)
    decisions = {}
    criteria = {v["id"]: v for t in c["tasks"].values() for v in t["criteria"]}

    def credited(d):
        return bool(
            d
            and d["result"] == "accepted"
            and (criteria[d["id"]]["proof"] == "product" or d["sha"] == c["candidate"])
        )

    stats = {i: Counter() for i in c["tasks"]}
    forecasts = {}
    bugs = {}
    resume = set()
    for b in c["batches"]:
        issue = b["issue"]
        s = stats[issue]
        s["spent"] += b["spent"]
        gained = False
        for d in b["decisions"]:
            previous = decisions.get(d["id"])
            if credited(d) and not credited(previous):
                gained = True
            if d["result"] == "accepted":
                criterion = criteria[d["id"]]
                require(
                    criterion["proof"] != "device" or d["environment"] == "device",
                    "real device evidence required",
                )
            decisions[d["id"]] = d
        kind = b["kind"]
        if kind == "replan":
            for key in LIMITS:
                s[key] = 0
            forecasts.pop(issue, None)
            continue
        if kind == "delivery":
            resume.discard(issue)
        # Closing an existing repair is not another failed delivery.
        if gained:
            s["stalled"] = 0
        elif kind != "fixed":
            s["stalled"] += 1
        s["simulation_rounds"] = s["simulation_rounds"] + 1 if kind == "simulation" else 0
        now = b["remaining"]
        prior = forecasts.get(issue)
        s["forecast_rises"] = (
            s["forecast_rises"] + 1 if prior is not None and now is not None and now > prior else 0
        )
        forecasts[issue] = now
        if kind == "failure":
            s["failures"] = s["failures"] + 1 if bugs.get(issue) == b["bug"] else 1
            require(issue not in bugs or bugs[issue] == b["bug"], "finish current repair first")
            bugs[issue] = b["bug"]
        if kind == "fixed":
            require(bugs.pop(issue, None) == b["bug"], "unmatched recovery")
            s["failures"] = 0
            resume.add(issue)
    rows = {}
    total = earned = done = count = 0
    for issue, t in c["tasks"].items():
        rule = plan["outcomes"][issue]
        s = stats[issue]
        missing = []
        stale = []
        for criterion in t["criteria"]:
            cid = criterion["id"]
            d = decisions.get(cid)
            proof = criterion["proof"]
            weight = criterion["weight"] or 0
            total += weight
            count += 1
            if (
                not d
                or d["result"] != "accepted"
                or (proof == "device" and d["environment"] != "device")
            ):
                missing.append(cid)
            elif not credited(d):
                stale.append(cid)
            else:
                earned += weight
                done += 1
        alerts = [k for k, v in LIMITS.items() if max(rule.get(k, 0), s[k]) >= v]
        if 2 * max(s["spent"], rule["spent"]) > 3 * rule["budget"]:
            alerts.append("budget")
        rows[issue] = dict(
            missing=missing,
            stale=stale,
            alerts=alerts,
            spent=max(s["spent"], rule["spent"]),
            priority=t["priority"],
            budget=rule["budget"],
            complete=not (missing or stale or issue in bugs),
            repair=issue in bugs,
            remaining=forecasts.get(issue),
            resume=issue in resume,
        )
    # An accepted intermediate outcome cannot hide a revoked prerequisite.
    graph = {i: t["depends"] for i, t in c["tasks"].items()}
    for issue in TopologicalSorter(graph).static_order():
        r = rows[issue]
        task = c["tasks"][issue]
        rule = plan["outcomes"][issue]
        deps = [
            i
            for i in task["depends"]
            if not rows[i]["complete"]
            or rows[i]["dependencies"]
            or plan["outcomes"][i]["state"] != "accepted"
        ]
        if plan["paused"]:
            reason = "paused"
        elif c["reviewing"] and not (
            continuing_reservation and c.get("allow_reserved_during_review", True)
        ):
            reason = "review"
        elif r["complete"] and rule["state"] == "accepted" and not deps:
            reason = "accepted"
        elif r["complete"] or rule["state"] == "accepted":
            reason = "reconcile"
        elif rule["state"] != "ready":
            reason = rule["state"]
        elif r["alerts"]:
            reason = "replan"
        elif r["repair"]:
            reason = "repair"
        elif deps:
            reason = "dependency"
        else:
            reason = "resume" if r["resume"] else "ready"
        r.update(reason=reason, dependencies=deps)
    return dict(
        baseline=c["baseline"],
        candidate=c["candidate"],
        release_missing=[
            v["id"]
            for issue, task in c["tasks"].items()
            for v in task["criteria"]
            if v["proof"] != "product" and v["id"] in rows[issue]["missing"] + rows[issue]["stale"]
        ],
        milestone=c["milestone"],
        accepted=done,
        total=count,
        percent=earned * 100 // total if total else None,
        items=rows,
        execution_authorized=False,
    )
