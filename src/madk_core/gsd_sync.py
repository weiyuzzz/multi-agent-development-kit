"""Project verified acceptance onto the Leader's local GSD worktree."""

import os
import re
import tempfile
from pathlib import Path

from .control import project_state
from .leader_tools import reconcile
from .planning import require

BEGIN = "<!-- MADK:begin -->"
END = "<!-- MADK:end -->"


def _block(text, summary):
    require(text.count(BEGIN) == text.count(END) <= 1, "ambiguous GSD summary")
    if BEGIN not in text:
        return text.rstrip() + "\n\n" + BEGIN + "\n" + summary + "\n" + END + "\n"
    prefix, rest = text.split(BEGIN)
    require(END in rest, "invalid GSD summary")
    return prefix + BEGIN + "\n" + summary + "\n" + END + rest.split(END)[1]


def sync(folder, policies, *, write=False):
    folder = Path(folder)
    files = [folder / (name + ".md") for name in ("REQUIREMENTS", "ROADMAP", "STATE")]
    require(
        all(f.is_file() and not f.is_symlink() and f.stat().st_size <= 1_000_000 for f in files),
        "invalid GSD files",
    )
    originals = [f.read_bytes() for f in files]
    state = project_state(policies)
    mapping = reconcile(folder, policies, state)
    require(
        not any(mapping[k] for k in ("unmapped", "unapproved", "changed")),
        "review GSD mapping before dispatch",
    )
    if not write:
        return mapping
    missing = {k for row in state["items"].values() for k in row["missing"] + row["stale"]}
    requirements, roadmap, current = [raw.decode("utf-8-sig") for raw in originals]

    def checkbox(m):
        return m[1] + (" " if m[3] in missing else "x") + m[2] + m[3]

    requirements = re.sub(
        r"(?m)^([-*] \[)[ xX](\]\s+\**)([\w.-]+)(?=\**[:：])", checkbox, requirements
    )
    phases = {}
    for key, phase in mapping["phases"].items():
        phases.setdefault(phase, []).append(key)
    summary = "\n".join(
        f"- Phase {phase} · {sum(key not in missing for key in keys)}/{len(keys)}"
        for phase, keys in sorted(phases.items())
    )
    roadmap = _block(roadmap, summary)
    current = _block(
        current,
        f"{state['baseline']} · {state['accepted']}/{state['total']}\n"
        + "\n".join(f"- {k} · {v['reason']}" for k, v in state["items"].items()),
    )
    for f, raw, value in zip(files, originals, (requirements, roadmap, current), strict=True):
        if b"\r\n" in raw:
            value = value.replace("\r\n", "\n").replace("\n", "\r\n")
        data = value.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")
        require(not f.is_symlink() and f.read_bytes() == raw, "GSD changed during sync")
        if data != raw:
            with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
                tmp.write(data)
            try:
                require(f.read_bytes() == raw, "GSD changed before write")
                os.replace(tmp.name, f)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
    return reconcile(folder, policies, state)


def prepare(project, folder, bindings):
    """Compile a paused proposal. Only explicit owner inputs can name scopes and workers."""
    from copy import deepcopy

    from .config import validate_project_config
    from .leader_tools import map_gsd

    require(set(bindings) == {"baseline", "milestone", "concurrency", "tasks"}, "invalid bindings")
    cfg = deepcopy(project)
    policies = cfg["policies"]
    old = policies.get("outcome_control", {})
    prior = policies.get("dispatch", {})
    require(
        not old.get("batches")
        and old.get("baseline") != bindings["baseline"]
        and prior.get("paused", True)
        and not policies.get("lifecycle", {}).get("feedback")
        and all(
            r["state"] == "ready"
            and not any(r[k] for k in ("spent", "stalled", "forecast_rises", "simulation_rounds"))
            for r in prior.get("outcomes", {}).values()
        ),
        "use a fresh paused template, never reset live history",
    )
    checks, phases, titles = map_gsd(folder, bindings)
    require(checks.keys() == phases.keys(), "map each GSD criterion to a phase")
    outcomes, tasks, specs = {}, {}, {}
    for issue, row in bindings["tasks"].items():
        require(
            set(row) - {"delivery_repository", "context_budget"}
            == {
                "goal",
                "criteria",
                "scope",
                "tests",
                "read_first",
                "workers",
                "priority",
                "depends",
                "resources",
                "budget",
                "points",
            },
            "incomplete task binding",
        )
        criteria = [
            {"id": cid, "title": titles[cid], "weight": None, "proof": proof}
            for cid, proof in row["criteria"].items()
        ]
        tasks[issue] = {
            k: row[k] for k in ("priority", "points", "workers", "depends", "resources")
        }
        tasks[issue]["criteria"] = criteria
        if "delivery_repository" in row:
            tasks[issue]["delivery_repository"] = row["delivery_repository"]
        specs[issue] = {k: row[k] for k in ("tests", "read_first", "context_budget") if k in row}
        outcomes[issue] = {
            "goal": row["goal"],
            "scope": row["scope"],
            "budget": row["budget"],
            "acceptance_criteria": [c["title"] for c in criteria],
            "state": "ready",
            "spent": 0,
            "stalled": 0,
            "simulation_rounds": 0,
            "forecast_rises": 0,
            "split": None,
        }
    policies["dispatch"] = {"version": "1.0", "paused": True, "outcomes": outcomes}
    policies["outcome_control"] = {
        "version": "1.0",
        "baseline": bindings["baseline"],
        "milestone": bindings["milestone"],
        "candidate": None,
        "reviewing": False,
        "concurrency": bindings["concurrency"],
        "tasks": tasks,
        "batches": [],
    }
    if "allow_reserved_during_review" in old:
        policies["outcome_control"]["allow_reserved_during_review"] = old["allow_reserved_during_review"]
    policies["lifecycle"] = {
        "mode": "manual",
        "baseline": bindings["baseline"],
        "tasks": specs,
        "feedback": {},
    }
    require(not validate_project_config(cfg), "invalid project proposal")
    sync(folder, policies)
    return cfg
