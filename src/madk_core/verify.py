"""Reuse one clean-checkout local regression within the same trusted environment."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from importlib.metadata import distributions
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def fingerprint():
    if git("rev-parse", "--show-prefix") or git(
        "status", "--porcelain", "--untracked-files=normal"
    ):
        return None
    if any(name.startswith("MADK_LIVE_") for name in os.environ):
        return None
    packages = sorted((d.name or "", d.version or "") for d in distributions())
    # Only hash non-secret test switches. The caller remains responsible for
    # changes outside the checkout, including services and ignored fixtures.
    switches = {
        k: os.environ.get(k)
        for k in (
            "PYTHONPATH",
            "PYTEST_ADDOPTS",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
            "PYTEST_PLUGINS",
            "LANG",
            "TZ",
            "CI",
        )
    }
    if switches["PYTEST_ADDOPTS"] or switches["CI"]:
        return None
    data = [
        str(Path.cwd()),
        git("rev-parse", "HEAD^{tree}"),
        sys.executable,
        sys.version,
        platform.platform(),
        packages,
        switches,
        "pytest -q + compileall -q src tests",
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reuse", action="store_true", help="Reuse a matching local result for up to one hour"
    )
    args = parser.parse_args(argv)
    if git("rev-parse", "--show-prefix"):
        parser.error("Run at the repository root")
    folder = Path(git("rev-parse", "--absolute-git-dir")) / "madk-checks"
    key = fingerprint()
    path = folder / key if key else None
    if path and path.is_file():
        if (
            args.reuse
            and not path.is_symlink()
            and 0 <= time.time() - path.stat().st_mtime < 3600
            and path.read_bytes() == key.encode("ascii")
        ):
            print("Reused local pytest and compileall evidence", key, "(no rerun)")
            return 0
        path.unlink()
    for cmd in (["pytest", "-q"], ["compileall", "-q", "src", "tests"]):
        result = subprocess.run([sys.executable, "-m", *cmd], check=False)
        if result.returncode:
            return result.returncode
    if key and fingerprint() == key:
        folder.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False) as tmp:
            tmp.write(key)
        os.replace(tmp.name, path)
        print("Recorded local regression", key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
