"""Audit committed local Project evidence and an existing public PR summary."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from . import audit


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_NO_LAZY_FETCH="1",
        GIT_ALLOW_PROTOCOL="",
        GIT_TERMINAL_PROMPT="0",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS="1",
    )
    result = subprocess.run(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "protocol.allow=never",
            "-c",
            f"core.hooksPath={os.devnull}",
            *args,
        ],
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if result.returncode:
        raise OSError("local_git_unavailable")
    try:
        return result.stdout.decode("utf-8")
    except UnicodeError:
        raise OSError("invalid_snapshot_encoding") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--pr-summary", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        root = args.project.resolve()
        if Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve() != root:
            raise OSError
        revision = git(root, "rev-parse", "--verify", "HEAD^{commit}").strip()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
            raise OSError

        def read(path):
            entry = git(root, "ls-tree", revision, "--", path)
            if not entry:
                raise FileNotFoundError
            if not entry.startswith(("100644 blob ", "100755 blob ")):
                raise OSError
            try:
                return git(root, "cat-file", "blob", f"{revision}:{path}")
            except subprocess.TimeoutExpired:
                raise OSError("snapshot_read_timeout") from None

        try:
            summary = json.loads(args.pr_summary.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            summary = None
        report = audit(read, summary, revision)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        report = {
            "schema_version": "1.0",
            "observed_commit": None,
            "event_count": None,
            "checks": {"project": {"status": "unknown", "reason": "local_snapshot_unavailable"}},
            "manual_verification": [
                "current_session_state",
                "current_authority",
                "actual_test_results",
            ],
        }
    print(json.dumps(report, sort_keys=True))
    return int(any(check["status"] != "confirmed" for check in report["checks"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
