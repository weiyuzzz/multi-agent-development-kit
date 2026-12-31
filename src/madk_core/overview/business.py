"""Bounded GitHub data for one operator-selected project repository."""

import re

from ..errors import MadkError
from ..leader_status import _ci
from ..public_progress.github import Failed, _item

_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
_LIMITS = {"issues": 100, "pulls": 10}


def _collection(client, repository, kind):
    limit = _LIMITS[kind]
    try:
        items = client.get_json(
            f"/repos/{repository}/{kind}",
            params={"state": "open", "sort": "updated", "direction": "desc", "per_page": 100},
        )
        if type(items) is not list:
            raise ValueError
        rows = []
        seen = set()
        for raw in items[:limit]:
            if kind == "issues" and "pull_request" in raw:
                continue
            row = _item(raw, kind == "pulls")
            number = row["number"]
            if number in seen or number >= 2**53 or len(row["title"]) > 1024:
                raise ValueError
            seen.add(number)
            if kind == "pulls":
                row["ci"] = _ci(client, repository, row["head_sha"])
            rows.append(row)
        return {"rows": rows, "limited": len(items) >= 100 or len(items) > limit}
    except (MadkError, Failed, ValueError, KeyError, TypeError, OSError, OverflowError):
        return None


def business_status(client, repository, allowed):
    # Never derive the target from a consumer request or follow arbitrary config URLs.
    if not repository or not _REPO.fullmatch(repository) or repository not in allowed:
        return None
    return {
        "repository": repository,
        "issues": _collection(client, repository, "issues"),
        "pulls": _collection(client, repository, "pulls"),
    }
