"""Evaluate a pinned local checkout without granting execution rights."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from . import audit


def git(root, *args):
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(
        GIT_ALLOW_PROTOCOL="",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
    )
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", f"core.hooksPath={os.devnull}", *args],
            cwd=root,
            env=env,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=12,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise OSError("git_timeout") from None
    if result.returncode:
        raise OSError("git_error")
    return result.stdout.decode("utf-8")


def evaluate(root, revision, worker, assignment):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
        return {"status": "unknown", "reason": "full_revision_required"}
    try:
        root = root.resolve()
        top = Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve()
        if root != top:
            raise OSError
        head = lambda: git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
        if head() != revision:
            return {"status": "unknown", "reason": "stale_revision"}

        def read(path):
            entry = git(root, "ls-tree", revision, "--", path)
            if not entry:
                raise FileNotFoundError
            if not entry.startswith(("100644 blob ", "100755 blob ")):
                raise OSError
            spec = f"{revision}:{path}"
            if int(git(root, "cat-file", "-s", spec)) > 1024 * 1024:
                raise OSError
            return git(root, "cat-file", "blob", spec)

        result = audit(read, worker, assignment)
        if head() != revision:
            return {"status": "unknown", "reason": "stale_revision"}
        return result
    except (OSError, ValueError):
        return {"status": "unknown", "reason": "local_checkout_unavailable"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--worker", required=True)
    parser.add_argument("--assignment-id", required=True)
    args = parser.parse_args(argv)
    result = evaluate(args.project, args.revision, args.worker, args.assignment_id)
    print(json.dumps(result))
    return {"blocked": 1, "unknown": 2, "needs_live_check": 3}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
