"""Offline mixed-source reconciliation. Uses two separate temporary project ledgers."""

import json
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from madk_core.usage_ledger import Ledger


def _scenario(project, groups, bindings):
    for i in range(groups):
        yield from _group(project, i, bindings)


def _group(project, i, bindings):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    # Counter IDs deliberately recur in the other project.
    at = start + timedelta(seconds=20 * i)

    def read(t, total, stage="execution", *, origin="receipt", counter="shared", epoch="one"):
        thread = f"{counter}-{i}"
        if counter != "unbound":
            bindings[project, stage, "session", thread] = "org/work#1"
        return {
            "project_id": project,
            "assignment_id": stage,
            "session_id": "session",
            "counter_id": thread,
            "epoch": epoch,
            "model": "unknown" if origin == "hub" else "demo",
            "origin": origin,
            "stage": stage,
            "total": total,
            "observed_at": (at + timedelta(seconds=t)).isoformat(),
            "components": None,
        }

    yield read(0, 100)
    yield read(2, 130)
    yield read(3, 130)
    yield read(1, 120)
    yield read(4, 160)
    yield read(0, 100, origin="hub")
    yield read(4, 160, origin="hub")
    yield read(5, 160, "rework")
    yield read(6, 180, "rework")
    yield read(7, 180, "review")
    yield read(8, 190, "review")
    yield read(9, 10, "review")
    yield read(10, 300, "handoff", origin="hub", epoch="two")
    yield read(11, 315, "handoff", origin="hub", epoch="two")
    yield read(11, 315, "handoff", origin="hub", epoch="two")
    yield read(12, 250)
    yield read(13, 5, counter="unbound")
    yield read(14, 12, counter="unbound")
    yield read(2, 50, counter="parallel")
    yield read(3, 70, counter="parallel")


def _measure(path, project, groups):
    links = {}
    with closing(Ledger(path, project)) as ledger:
        counts = ledger.ingest(_scenario(project, groups, links), links)
        result = ledger.report()
    totals = Counter()
    for row in result["rows"]:
        totals[row["stage"] or "unassigned"] += row["tokens"]
    if sum(counts.values()) != groups * 20 or result["unassigned_tokens"] != totals["unassigned"]:
        raise RuntimeError("Coverage mismatch")
    return totals, counts


def reconcile(groups=2500):
    expected = {"execution": 80, "rework": 20, "review": 10, "handoff": 15, "unassigned": 7}
    rows = []
    with TemporaryDirectory() as folder:
        for project in ("alpha", "beta"):
            path = Path(folder) / (project + ".db")
            first, counts = _measure(path, project, groups)
            replay, again = _measure(path, project, groups)
            if (
                set(first) != set(expected)
                or set(replay) != set(expected)
                or again.get("increment")
            ):
                raise RuntimeError("Unexpected stage or duplicate contribution")
            for stage, per_group in expected.items():
                target = per_group * groups
                rows.append(
                    {
                        "project": project,
                        "stage": stage,
                        "expected": target,
                        "first": first[stage],
                        "replay": replay[stage],
                        "first_difference": first[stage] - target,
                        "replay_difference": replay[stage] - target,
                    }
                )
            if counts.get("overlap") != 2 * groups or counts.get("retired") != groups:
                raise RuntimeError("Counter reconciliation mismatch")
    return {"offline": True, "events": groups * 40, "rows": rows}


if __name__ == "__main__":
    report = reconcile()
    print(json.dumps(report))
    if any(r["first_difference"] or r["replay_difference"] for r in report["rows"]):
        raise SystemExit(1)
