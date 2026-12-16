"""Operator-run, anonymous GitHub.com reader. No Web credentials or dispatch."""

import argparse
import json
import os
import tempfile
import time
from pathlib import Path

import requests

from .access import identifier, unique_keys
from .coverage import REPO
from .registry import Registry

VERSION = "github-public/1.0"
APP_VERSION = "github-app/1.0"


def fetch(session, repo, page):
    with session.get(
        f"https://api.github.com/repos/{repo}/issues",
        params={
            "state": "open",
            "per_page": 100,
            "page": page,
            "sort": "created",
            "direction": "asc",
        },
        headers={"Accept": "application/vnd.github+json"},
        timeout=(8, 25),
        allow_redirects=False,
    ) as response:
        if response.status_code != 200:
            raise ValueError(f"GitHub HTTP {response.status_code}")
        return response.json()


def collect(repo, read):
    if not REPO.fullmatch(repo):
        raise ValueError("invalid repository")
    issues, pulls, seen = [], [], set()
    for page in range(1, 12):
        batch = read(repo, page)
        if not isinstance(batch, list) or len(batch) > 100:
            raise ValueError("invalid page")
        for row in batch:
            number = row["number"]
            if (
                type(number) is not int
                or number < 1
                or number in seen
                or row["state"] != "open"
                or row["repository_url"].lower() != f"https://api.github.com/repos/{repo}"
            ):
                raise ValueError("inconsistent page")
            seen.add(number)
            item = {
                "ref": f"{repo}#{number}",
                "title": row["title"],
                "labels": [label["name"] for label in row["labels"]],
                "priority": None,
                "points": None,
            }
            target = pulls if "pull_request" in row else issues
            target.append(item)
            if len(target) > 500:
                raise ValueError("snapshot limit exceeded")
        if len(batch) < 100:
            return {
                "schema_version": VERSION,
                "repo": repo,
                "observed": int(time.time()),
                "issues": issues,
                "pulls": pulls,
            }
    raise ValueError("incomplete pagination")


def store_snapshot(directory, project, repo, snapshot):
    return refresh(directory, project, repo, None, snapshot=snapshot)


def refresh(directory, project, repo, read, *, snapshot=None):
    from .intake import unpack

    if not identifier(project):
        raise ValueError("invalid project")
    registry = Registry(directory)
    projects, history = registry.load()
    if projects[project]["repos"] != [repo]:
        raise ValueError("expected one matching registered repository")
    path = directory / "issues.json"
    if path.is_symlink():
        raise ValueError("invalid source")
    before = path.read_bytes() if path.exists() else None
    data = json.loads(before, object_pairs_hook=unique_keys) if before is not None else {}
    if not isinstance(data, dict):
        raise TypeError("invalid source")
    source = APP_VERSION if snapshot is not None else VERSION
    if project in data:
        previous = data[project]
        if (
            not isinstance(previous, dict)
            or previous.get("schema_version") != source
            or (
                snapshot is not None
                and any(
                    previous.get(key) != snapshot[key]
                    for key in ("repository_id", "installation_id")
                )
            )
            or previous.get("repo") != repo
        ):
            raise ValueError("refusing to replace a different source")
    if snapshot is None:
        snapshot = collect(repo, read)
    unpack(snapshot, [repo])
    data[project] = snapshot
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
    if len(raw) > 4000000:
        raise ValueError("source too large")
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        temp.write_bytes(raw)
        if (
            registry.load()[1] != history
            or (path.read_bytes() if path.exists() else None) != before
        ):
            raise ValueError("local state changed")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return len(snapshot["issues"]), len(snapshot["pulls"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()
    try:
        with requests.Session() as session:
            session.trust_env = False
            counts = refresh(
                args.pilot,
                args.project,
                args.repo.lower(),
                lambda repo, page: fetch(session, repo, page),
            )
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        parser.error("Check project binding, public GitHub availability, limits and source")
    print(f"Public snapshot: {counts[0]} issues, {counts[1]} pull requests")


if __name__ == "__main__":
    main()
