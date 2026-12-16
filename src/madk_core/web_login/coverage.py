"""Compare private operator observations with the business repository matrix.

No installation credentials, API calls or authorization decisions live here.
"""

import json
import re
import time

from .access import unique_keys

REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
EXPECTED = {"metadata": "read", "contents": "read", "issues": "write"}


def coverage(path, projects):
    """Only return statuses for registered business repositories, never raw input."""
    if path.is_symlink():
        return {"state": "invalid"}
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError
        data = json.loads(raw, object_pairs_hook=unique_keys)
        if not isinstance(data, dict) or set(data) != {"observed", "repositories"}:
            raise ValueError
        observed, rows = data["observed"], data["repositories"]
        if type(observed) is not int or not isinstance(rows, dict):
            raise ValueError
        age = time.time() - observed
        if age < 0:
            raise ValueError
        if age >= 3600:
            return {"state": "stale"}
        statuses = {}
        for name, grants in rows.items():
            if (
                not REPO.fullmatch(name)
                or name.lower() in statuses
                or not isinstance(grants, dict)
                or any(value not in ("read", "write", "admin") for value in grants.values())
            ):
                raise ValueError
            statuses[name.lower()] = "match" if grants == EXPECTED else "review"
        return {
            "state": "observed",
            "observed": observed,
            "repos": {
                repo: statuses.get(repo, "missing")
                for project in projects.values()
                for repo in project["repos"]
            },
        }
    except FileNotFoundError:
        return {"state": "absent"}
    except (OSError, ValueError, RecursionError):
        return {"state": "invalid"}
