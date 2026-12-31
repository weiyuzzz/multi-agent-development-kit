"""Coordinate trusted local checks across linked worktrees. Never grants merge approval."""

import argparse
import hashlib
import importlib.metadata
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTEST = (sys.executable, "-m", "pytest", "-q")
COMPILE = (sys.executable, "-m", "compileall", "-q", "src", "tests")
MAX_AGE = 24 * 3600


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def identity():
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("commit changes before full verification")
    if os.getenv("PYTEST_ADDOPTS") or os.getenv("PYTEST_PLUGINS"):
        raise ValueError("unset pytest overrides for full verification")
    tree = git("rev-parse", "HEAD^{tree}")
    packages = sorted((d.name or "", d.version or "") for d in importlib.metadata.distributions())
    environment = tuple(
        (key, os.getenv(key))
        for key in (
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
            "PYTHONUTF8",
            "PYTHONHASHSEED",
            "PYTHONWARNINGS",
            "LANG",
            "LC_ALL",
            "TZ",
            "PATH",
        )
    )
    inputs = (
        tree,
        PYTEST,
        COMPILE,
        sys.version,
        platform.platform(),
        platform.machine(),
        git("--version"),
        packages,
        environment,
    )
    return tree, hashlib.sha256(repr(inputs).encode()).hexdigest()


def full(state, fresh):
    tree, key = identity()
    marker = state / (key + ".passed")
    if marker.is_symlink():
        raise ValueError("invalid local receipt")
    if (
        not fresh
        and marker.is_file()
        and 0 <= time.time() - marker.stat().st_mtime < MAX_AGE
        and marker.read_bytes() == key.encode("ascii")
    ):
        print("Reused successful pytest and compileall", tree, key)
        return
    # A failed or interrupted forced recheck must invalidate the prior pass.
    marker.unlink(missing_ok=True)
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    print("Checking", tree, key, flush=True)
    # A new directory avoids deleting another run's base or failed-test evidence.
    base = tempfile.mkdtemp(prefix="full-")
    subprocess.run([*PYTEST, "--basetemp", base], cwd=ROOT, check=True, env=env)
    subprocess.run(COMPILE, cwd=ROOT, check=True, env=env)
    if (tree, key) != identity():
        raise ValueError("test inputs changed during verification")
    with tempfile.NamedTemporaryFile(dir=state, delete=False) as tmp:
        tmp.write(key.encode("ascii"))
    os.replace(tmp.name, marker)
    print("Verified", tree, key)


def run(suite, fresh=False):
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    state = common / "madk-local-checks"
    state.mkdir(exist_ok=True)
    lock = state / "exclusive.db"
    if state.is_symlink() or lock.is_symlink():
        raise ValueError("invalid local verification directory")
    with closing(sqlite3.connect(lock, timeout=0)) as db:
        db.execute("BEGIN IMMEDIATE")
        if suite == "full":
            full(state, fresh)
        else:
            desktop = ROOT / "desktop"
            npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
            if not npm:
                raise ValueError("npm is required")
            subprocess.run([npm, "run", "build"], cwd=desktop, check=True)
            args = (
                ["node", "test/desktop.cjs", "--secondary"]
                if suite == "desktop"
                else ["node", "test/scales.cjs"]
            )
            subprocess.run(args, cwd=desktop, check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("suite", choices=["full", "desktop", "scales"])
    parser.add_argument("--fresh", action="store_true", help="invalidate any matching full pass")
    args = parser.parse_args(argv)
    if args.fresh and args.suite != "full":
        parser.error("--fresh only applies to full")
    try:
        run(args.suite, args.fresh)
    except sqlite3.Error:
        print("Another verification holds the lock or the store is unavailable", file=sys.stderr)
        return 2
    except (subprocess.CalledProcessError, OSError, ValueError) as exc:
        print("Check failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
