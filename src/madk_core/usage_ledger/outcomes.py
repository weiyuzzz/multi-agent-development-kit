"""Opt-in outcome review. The embedding host supplies trusted grants and evidence."""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from statistics import median

from ..overview.trace import _unique
from . import _ID, STAGES, LedgerConflict, _check_projection, _counter_index


def _check(value):
    if not value:
        raise ValueError("Incomplete or inconsistent outcome evidence")


def _amount(value):
    return type(value) is int and 0 <= value < 2**53


def _name(value):
    return isinstance(value, str) and _ID.fullmatch(value)


def _validate(doc):
    _check(
        isinstance(doc, dict)
        and set(doc) == {"version", "project", "revision", "through", "outcomes"}
        and type(doc["version"]) is int
        and doc["version"] == 1
        and _name(doc["project"])
        and isinstance(doc["revision"], str)
        and re.fullmatch("[0-9a-f]{40}", doc["revision"])
        and _amount(doc["through"])
        and isinstance(doc["outcomes"], list)
    )
    attempts = {}
    for row in doc["outcomes"]:
        _check(
            isinstance(row, dict)
            and set(row) == {"issue", "kind", "accepted", "forecast_tokens", "attempts"}
            and type(row["accepted"]) is bool
            and _name(row["kind"])
            and isinstance(row["issue"], str)
            and row["issue"]
            and (row["forecast_tokens"] is None or _amount(row["forecast_tokens"]))
            and isinstance(row["attempts"], list)
            and row["attempts"]
        )
        for a in row["attempts"]:
            _check(
                isinstance(a, dict)
                and set(a) == {"id", "wait_seconds", "complete", "reads"}
                and _name(a["id"])
                and a["id"] not in attempts
                and type(a["complete"]) is bool
                and (a["wait_seconds"] is None or _amount(a["wait_seconds"]))
                and (a["reads"] is None or isinstance(a["reads"], list))
            )
            attempts[a["id"]] = row["issue"]
            for r in a["reads"] or []:
                _check(
                    isinstance(r, dict)
                    and set(r) == {"artifact", "purpose"}
                    and _name(r["artifact"])
                    and r["purpose"] in ("work", "authority", "acceptance", "retry")
                )
    return attempts


def _fraction(value, total):
    return value / total if total else None


def _metrics(row, entries, alias):
    covered = repeated = reads = waiting = known_wait = 0
    attempts = []
    models = set()
    total = rework = covered_tokens = hits = inputs = 0
    complete = True
    for a in row["attempts"]:
        groups = Counter()
        seen = set()
        if a["reads"] is not None:
            covered += 1
            for read in a["reads"]:
                if read["purpose"] == "work":
                    reads += 1
                    repeated += int(read["artifact"] in seen)
                    seen.add(read["artifact"])
        if a["wait_seconds"] is not None:
            known_wait += 1
            waiting += a["wait_seconds"]
        data = entries[a["id"]]
        if not data or not a["complete"]:
            complete = False
        for stage, model, amount, parts, origin in data:
            total += amount
            if stage == "rework":
                rework += amount
            groups[(stage, alias("model", model), origin)] += amount
            models.add(model)
            if parts:
                components = json.loads(parts)
                covered_tokens += amount
                inputs += sum(components[k] for k in ("input", "cache_read", "cache_write"))
                hits += components["cache_read"]
        attempts.append(
            {
                "id": alias("attempt", a["id"]),
                "wait_seconds": a["wait_seconds"],
                "covered": bool(data and a["complete"]),
                "rows": [
                    {"stage": k[0], "model": k[1], "source": k[2], "tokens": v}
                    for k, v in sorted(groups.items())
                ],
            }
        )
    n = len(attempts)
    estimate = row["forecast_tokens"]
    result = {
        "issue": alias("issue", row["issue"]),
        "kind": alias("kind", row["kind"]),
        "accepted": row["accepted"],
        "attempts": attempts,
        "tokens": total,
        "complete": complete,
        "rework_ratio": _fraction(rework, total) if complete else None,
        "component_coverage": _fraction(covered_tokens, total),
        "cache_read_ratio": _fraction(hits, inputs)
        if complete and covered_tokens == total
        else None,
        "read_coverage": covered / n,
        "repeat_read_ratio": _fraction(repeated, reads) if covered == n else None,
        "wait_coverage": known_wait / n,
        "wait_seconds": waiting if known_wait == n else None,
        "forecast_tokens": estimate,
        "error_tokens": total - estimate
        if row["accepted"] and complete and estimate is not None
        else None,
    }
    return result, models


def _estimates(groups):
    for (kind, model), values in sorted(groups.items()):
        values.sort()
        n = len(values)
        yield {
            "kind": kind,
            "model": model,
            "samples": n,
            "interval_tokens": None
            if n < 10
            else {
                "p10": values[(n - 1) // 10],
                "median": median(values),
                "p90": values[(9 * n - 1) // 10],
            },
        }


def _report(db, doc, detail):
    from ..issue_ref import issue_key

    binding = {aid: issue_key(ref) for aid, ref in _validate(doc).items()}
    scoped_issues = set(binding.values())
    # Each outcome has at least one attempt and must represent a distinct Issue.
    _check(len(scoped_issues) == len(doc["outcomes"]))
    _check(db.execute("SELECT project,version FROM scope").fetchall() == [(doc["project"], 1)])
    _check(db.execute("SELECT COALESCE(MAX(id),0) FROM increments").fetchone()[0] == doc["through"])
    _counter_index(db)
    aliases = defaultdict(dict)

    def alias(prefix, value):
        table = aliases[prefix]
        return table.setdefault(value, f"{prefix}-{len(table) + 1}")

    entries = defaultdict(list)
    totals = {"accepted": 0, "pending": 0, "unassigned": 0, "unmapped": 0}
    for issue, aid, stage, model, amount, parts, origin in db.execute(
        """SELECT issue,attempt,stage,model,quantity,components,json_extract(sample,'$.origin')
        FROM increments LEFT JOIN tips USING(stream) ORDER BY increments.id"""
    ):
        _check(origin in ("local", "receipt", "hub", "goal") and _amount(amount))
        issue = issue_key(issue)
        if not issue:
            totals["unassigned"] += amount
        elif aid not in binding:
            _check(issue not in scoped_issues)
            totals["unmapped"] += amount
        else:
            _check(binding[aid] == issue and stage in STAGES)
            entries[aid].append((stage, model, amount, parts, origin))
    groups = defaultdict(list)
    outcomes = []
    for row in doc["outcomes"]:
        item, models = _metrics(row, entries, alias)
        totals["accepted" if item["accepted"] else "pending"] += item["tokens"]
        if item["accepted"] and item["complete"] and len(models) == 1 and "unknown" not in models:
            groups[item["kind"], alias("model", next(iter(models)))].append(item["tokens"])
        outcomes.append(item)
    report = {"version": 1, "tokens": totals, "total_tokens": sum(totals.values())}
    if detail:
        report.update(outcomes=outcomes, estimates=list(_estimates(groups)))
    return report


def analyze(sources, *, grants, enabled=False):
    """Call only after host authentication. Grants come from the host, never a report file."""
    if enabled is not True:
        return {"status": "disabled"}
    totals = Counter()
    multiple = len(sources) > 1
    _check(sources)
    for project, (path, doc) in sources.items():
        role = grants.get(project)
        if role not in ("owner", "summary"):
            raise PermissionError("Outcome review forbidden")
        _check(project == doc.get("project") and path.is_file() and not path.is_symlink())
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            _check_projection(db, project)
            report = _report(db, doc, role == "owner" and not multiple)
        if not multiple:
            return report
        totals.update(report["tokens"])
    return {"version": 1, "tokens": dict(totals), "total_tokens": sum(totals.values())}


def main(argv=None):
    cli = argparse.ArgumentParser(
        description="Local administrator only. Never expose as a web endpoint."
    )
    cli.add_argument("--enable", action="store_true")
    cli.add_argument("--ledger", type=Path, required=True)
    cli.add_argument("--evidence", type=Path, required=True)
    cli.add_argument("--summary", action="store_true")
    args = cli.parse_args(argv)
    if not args.enable:
        print(json.dumps({"status": "disabled"}))
        return
    try:
        doc = json.loads(args.evidence.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
        project = doc["project"]
        result = analyze(
            {project: (args.ledger, doc)},
            grants={project: "summary" if args.summary else "owner"},
            enabled=True,
        )
    except LedgerConflict as exc:
        cli.error(str(exc))
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OSError,
        sqlite3.Error,
    ):
        cli.error("Check local ledger, scope and outcome evidence")
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
