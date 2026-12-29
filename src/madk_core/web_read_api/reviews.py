"""Validate a single immutable review-watch publication before exposing it."""

import json
import os
import re
import stat
from datetime import UTC, datetime, timedelta

REVIEWS = "/v1/projects/madk/reviews"
MAX_AGE = 300
_LIMIT = 4 * 1024 * 1024


def _require(valid):
    if not valid:
        raise ValueError


def _plain(path):
    info = path.lstat()
    _require(
        not stat.S_ISLNK(info.st_mode)
        and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    return info


def _read(path, limit=_LIMIT):
    info = _plain(path)
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit)
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        _require(os.path.samestat(info, opened))
        content = stream.read(limit + 1)
        _require(
            len(content) == info.st_size
            and os.fstat(stream.fileno()).st_mtime_ns == info.st_mtime_ns
        )
    return content.decode("utf-8")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _validate_row(row, source):
    from ..review_inbox import CELLS, expected

    _require(set(row) == {"pr", "head", "draft", "target", "ci", "green", "reasons", "change"})
    _require(type(row["pr"]) is int and 0 < row["pr"] < 2**63)
    _require(re.fullmatch("[a-f0-9]{40}", row["head"]))
    _require(row["change"] in ("new", "updated", "status_changed", "duplicate"))
    _require(isinstance(row["ci"], dict))
    keys = CELLS if source == "cache" else expected(row["ci"])
    _require(type(row["green"]) is bool and keys and set(row["ci"]) == set(keys))
    results = set(row["ci"].values())
    reasons = row["reasons"]
    if source == "cache":
        _require(row["draft"] is None and row["target"] is None and not row["green"])
        _require(reasons == ["cache_without_ci"] and results == {"missing"})
        return
    _require(type(row["draft"]) is bool and row["target"] in ("main", "other"))
    _require(results <= {"success", "pending", "failure", "cancelled", "skipped", "timed_out"})
    _require(isinstance(reasons, list) and len(reasons) == len(set(reasons)))
    flags = set(reasons)
    _require(flags <= {"draft", "closed", "other_target", "ci_not_success"})
    _require(("draft" in flags) == row["draft"])
    _require(("other_target" in flags) == (row["target"] == "other"))
    _require(results == {"success"} or "ci_not_success" in flags)
    _require(row["green"] == (not flags - {"draft"}))


def _validate(report, cursor):
    # Late imports avoid the review_inbox -> web_read_api.progress import cycle.
    from ..review_inbox import REPO, classify

    _require(
        set(report) == {"schema_version", "repository", "source", "observed_at", "error", "items"}
    )
    _require(report["schema_version"] == "1.0" and report["repository"] == REPO)
    _require(report["source"] in ("cache", "live") and report["error"] is None)
    _require(isinstance(report["items"], list))
    _require(
        set(cursor) == {"review_inbox_version", "seen"} and cursor["review_inbox_version"] == "1.0"
    )
    _require(isinstance(cursor["seen"], dict))
    seen = set()
    for row in report["items"]:
        _validate_row(row, report["source"])
        number = str(row["pr"])
        _require(number not in seen)
        seen.add(number)
        raw = {k: v for k, v in row.items() if k != "change"}
        expected = classify({"items": [raw]}, {})[number]
        _require(cursor["seen"].get(number) == expected)
    timestamp = report["observed_at"]
    _require(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
            timestamp,
        )
    )
    return datetime.fromisoformat(timestamp)


def read_reviews(root, clock):
    from ..review_watch import _summary

    try:
        _require(stat.S_ISDIR(_plain(root).st_mode))
        pointer = _read(root / "CURRENT", 64)
        _require(re.fullmatch("review-[a-f0-9]{32}\\n", pointer))
        folder = root / pointer.rstrip()
        _require(stat.S_ISDIR(_plain(folder).st_mode))
        report = json.loads(_read(folder / "report.json"), object_pairs_hook=_unique)
        cursor = json.loads(_read(folder / "cursor.json"), object_pairs_hook=_unique)
        observed = _validate(report, cursor)
        _require(_read(folder / "summary.txt") == _summary(report))
        age = clock().astimezone(UTC) - observed
        _require(age >= timedelta())
        if age >= timedelta(seconds=MAX_AGE):
            return 503, "stale", {"error": "stale_report"}
        return 200, "fresh", report
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        OverflowError,
        RecursionError,
    ):
        return 503, "unknown", {"error": "report_unavailable"}
