"""Compare alternatives without producing a dispatch packet or authorization."""

import json
import re
from collections import defaultdict
from statistics import median

from . import decisions
from .errors import PolicyViolation
from .lifecycle import digest
from .planning import require
from .quota_scheduling import PAUSE_THRESHOLD_PERCENT, suggest_schedule

_STAGES = ("execution", "waiting", "rework", "review", "handoff")


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate advice field")
    return obj


def _label(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value)


def _number(n):
    return type(n) is int and 0 <= n <= 2**53 - 1


def _validate(data):
    require(
        set(data)
        == {
            "version",
            "project",
            "revision",
            "observed",
            "expires",
            "issue",
            "kind",
            "pools",
            "models",
            "samples",
        }
        and type(data["version"]) is int
        and data["version"] == 1
        and all(isinstance(data[k], str) and data[k] for k in ("project", "issue", "revision"))
        and re.fullmatch("[a-f0-9]{40}", data["revision"])
        and _label(data["kind"])
        and _number(data["observed"])
        and _number(data["expires"])
        and 0 < data["expires"] - data["observed"] <= 300
        and isinstance(data["models"], dict)
        and isinstance(data["pools"], dict)
        and isinstance(data["samples"], list),
        "invalid advice envelope",
    )
    for pool in data["pools"].values():
        require(
            set(pool) == {"scope", "windows"}
            and pool["scope"] in ("free", "paused", "busy", "unknown")
            and isinstance(pool["windows"], dict)
            and set(pool["windows"]) <= {"300", "10080"}
            and all(v is None or (_number(v) and v <= 100) for v in pool["windows"].values()),
            "invalid pool",
        )
    for models in data["models"].values():
        require(
            isinstance(models, dict)
            and all(_label(k) and (v is None or _number(v)) for k, v in models.items()),
            "invalid model evidence",
        )
    ids = set()
    for sample in data["samples"]:
        require(
            set(sample) == {"id", "kind", "model", "accepted", "first_pass", *_STAGES}
            and all(_label(sample[k]) for k in ("id", "kind", "model"))
            and sample["id"] not in ids
            and all(type(sample[k]) is bool for k in ("accepted", "first_pass"))
            and all(_number(sample[k]) for k in _STAGES),
            "invalid history",
        )
        ids.add(sample["id"])


def read_evidence(path):
    try:
        require(
            not path.is_symlink() and path.is_file() and path.stat().st_size <= 2_000_000,
            "invalid advice source",
        )
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
        _validate(data)
        return data
    except (TypeError, KeyError, ValueError, RecursionError, OSError):
        raise PolicyViolation("invalid advice evidence") from None


def _distribution(samples):
    count = len(samples)
    if count < 10:
        return {"status": "insufficient", "count": count}

    def interval(field):
        values = sorted(s[field] for s in samples)
        return {"p50": median(values), "p90": values[(9 * count - 1) // 10]}

    return {
        "status": "observed",
        "count": count,
        "seconds": {k: interval(k) for k in _STAGES},
        "first_pass": sum(s["first_pass"] for s in samples),
    }


def _pool_reason(pool):
    if pool.get("scope") != "free":
        return "account_" + pool.get("scope", "unknown")
    windows = pool["windows"]
    if not windows or None in windows.values():
        return "window_unverified"
    if min(windows.values()) <= PAUSE_THRESHOLD_PERCENT:
        return "window_low"
    return None


def _outcomes(config, issue):
    policies = config["policies"]
    tasks = policies["outcome_control"]["tasks"]
    # Only surface existing independently testable tasks, never derive work from file paths.
    report = decisions.project_state(policies)["items"]
    group = [issue]
    for candidate in sorted(policies["lifecycle"]["tasks"]):
        if report[candidate]["reason"] not in ("ready", "resume"):
            continue
        if not any(decisions.overlap(policies, other, candidate) for other in group):
            group.append(candidate)
    if len(group) == 1:
        return []
    return [
        {
            "issue": i,
            "depends": tasks[i]["depends"],
            "criteria": [a["id"] for a in tasks[i]["criteria"]],
            "loss": "joint_acceptance_requires_separate_integration_check",
        }
        for i in group
    ]


def compare(config, registry, events, revision, rows, packet, state, disagreement, data, now):
    result = {
        "status": "wait",
        "revision": revision,
        "evidence": digest([revision, rows, data, state, disagreement]),
        "observed": data["observed"],
        "expires": data["expires"],
        "published": False,
        "execution_authorized": False,
        "invalidated_by": [
            "revision",
            "plan",
            "identity",
            "heartbeat",
            "occupancy",
            "windows",
            "models",
            "expiry",
        ],
        "alternatives": [],
        "excluded": {},
        "independent_outcomes": [],
    }
    if disagreement:
        return dict(result, reason="reconcile_gsd")
    if state["status"] not in ("dispatch", "idle"):
        return dict(result, reason=state["status"], outcomes=state.get("reasons", {}))
    issue = packet["issue_ref"] if packet else data["issue"]
    if (data["project"], data["revision"], data["issue"]) != (
        config["project_id"],
        revision,
        issue,
    ):
        return dict(result, reason="refresh_binding", issue=issue)
    if not data["observed"] <= now < data["expires"]:
        return dict(result, reason="refresh_evidence")
    accounts = {a["agent_id"]: a["account_id"] for a in registry["agents"]}
    schedule = suggest_schedule(rows, accounts=accounts, keep_aliases=True)
    rejected = {
        r["worker"]: r["reason"]
        for group in ("verify", "pause", "busy", "unavailable")
        for r in schedule[group]
    }
    available = {r["worker"]: r["remaining_percent"] for r in schedule["available"]}
    if state["status"] == "idle":
        report = decisions.recommend(config, events, registry, rows)
        reasons = {i: r["reason"] for i, r in report["items"].items()}
        return dict(result, reason="verify_or_wait", excluded=rejected, outcomes=reasons)
    models = defaultdict(list)
    for sample in data["samples"]:
        if sample["accepted"] and sample["kind"] == data["kind"]:
            models[sample["model"]].append(sample)
    history = {model: _distribution(samples) for model, samples in models.items()}
    task = config["policies"]["outcome_control"]["tasks"][issue]
    primary = packet["preferred_worker_agent_id"]
    result.update(issue=issue, independent_outcomes=_outcomes(config, issue))
    options = []
    for name in sorted({w["worker"] for w in rows} | set(task["workers"])):
        pool = data["pools"].get(accounts.get(name), {})
        reason = "role" if name not in task["workers"] else rejected.get(name)
        if not reason and name not in available:
            reason = "missing_worker"
        if not reason:
            reason = _pool_reason(pool)
        if not reason and not data["models"].get(name):
            reason = "model_unverified"
        if not reason:
            try:
                decisions.gate(
                    config, dict(packet, preferred_worker_agent_id=name), events, registry
                )
            except PolicyViolation as exc:
                reason = str(exc).removeprefix("Dispatch blocked: ")
        if reason:
            result["excluded"][name] = reason
            continue
        remaining = min(available[name], *pool["windows"].values())
        for model, cost in data["models"][name].items():
            stats = history.get(model, {"status": "insufficient", "count": 0})
            options.append(
                {
                    "worker": name,
                    "model": model,
                    "history": stats,
                    "remaining": remaining,
                    "handoff_seconds": cost,
                    "plan_choice": name == primary,
                }
            )

    def rank(row):
        cost = row["handoff_seconds"]
        stats = row["history"]
        total = sum(v["p50"] for k, v in stats.get("seconds", {}).items() if k != "handoff")
        return (
            not row["plan_choice"],
            cost is None or stats["status"] != "observed",
            total + cost if cost is not None and stats["status"] == "observed" else 0,
            -row["remaining"],
            row["worker"],
            row["model"],
        )

    chosen = {}
    for option in sorted(options, key=rank):
        worker = option["worker"]
        account = accounts[worker]
        if account in chosen and chosen[account] != worker:
            result["excluded"][worker] = "same_account"
        elif len(result["alternatives"]) < 3:
            chosen[account] = worker
            result["alternatives"].append(option)
        elif account not in chosen:
            result["excluded"][worker] = "rank_limit"
    if not options:
        return dict(result, reason="verify_or_wait")
    return dict(result, status="compare", reason="plan_then_comparable_time_then_capacity")
