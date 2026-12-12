"""Git operations for a pinned checkout from an explicit local repository."""

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


class CheckoutBlocked(Exception):
    """The checkout cannot be prepared or re-used."""


def git(root: Path, *args: str) -> str:
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_ATTR_NOSYSTEM="1",
    )
    try:
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-c",
                f"core.hooksPath={os.devnull}",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.longpaths=true",
                "-c",
                "protocol.allow=never",
                "-c",
                "protocol.file.allow=always",
                "-c",
                "submodule.recurse=false",
                *args,
            ],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise CheckoutBlocked("git_unavailable") from None
    if result.returncode:
        raise CheckoutBlocked("git_check_failed")
    return os.fsdecode(result.stdout).rstrip("\r\n")


def check_source(source: Path, branch: str, commit: str) -> None:
    if branch.startswith("-"):
        raise CheckoutBlocked("invalid_branch")
    ref = "refs/heads/" + branch
    try:
        git(source, "check-ref-format", ref)
    except CheckoutBlocked as exc:
        if str(exc) != "git_check_failed":
            raise
        raise CheckoutBlocked("invalid_branch") from None
    root_arg = (
        "--absolute-git-dir"
        if git(source, "rev-parse", "--is-bare-repository") == "true"
        else ("--show-toplevel")
    )
    if Path(git(source, "rev-parse", root_arg)).resolve() != source:
        raise CheckoutBlocked("source_repository_mismatch")
    try:
        tip = git(source, "show-ref", "--verify", "--hash", ref)
    except CheckoutBlocked as exc:
        if str(exc) != "git_check_failed":
            raise
        raise CheckoutBlocked("branch_missing") from None
    if tip != commit:
        raise CheckoutBlocked("branch_drift")


def clone(source: Path, target: Path, branch: str) -> None:
    # Copy objects above the per-assignment directory so the pack helper does
    # not have to create its temporary packfiles below the full checkout path.
    with TemporaryDirectory(prefix="git-", dir=target.parent.parent) as staging:
        directory = Path(staging)
        git(
            directory,
            "clone",
            "--template=",
            "--no-local",
            "--single-branch",
            "--no-checkout",
            "--no-recurse-submodules",
            f"--branch={branch}",
            "--",
            str(source),
            "objects",
        )
        try:
            target.mkdir(mode=0o700)
        except FileExistsError:
            raise CheckoutBlocked("workspace_exists") from None
        (directory / "objects" / ".git").rename(target / ".git")
    git(target, "read-tree", "-m", "-u", "HEAD")


def verify_checkout(checkout: Path, source: Path, branch: str, commit: str) -> None:
    dotgit = checkout / ".git"
    config = dotgit / "config"
    if (
        checkout.resolve() != checkout
        or dotgit.is_symlink()
        or not dotgit.is_dir()
        or config.is_symlink()
        or not config.is_file()
    ):
        raise CheckoutBlocked("workspace_incomplete")
    keys = git(checkout, "config", "--file", str(config), "--no-includes", "--name-only", "--list")
    for key in keys.lower().splitlines():
        if key.startswith(("include.", "includeif.", "filter.")) or key in {
            "core.worktree",
            "extensions.worktreeconfig",
        }:
            raise CheckoutBlocked("workspace_config_changed")
    origin = git(checkout, "config", "--local", "--get-all", "remote.origin.url")
    if os.path.normcase(os.path.normpath(origin)) != os.path.normcase(str(source)):
        raise CheckoutBlocked("workspace_source_changed")
    if Path(git(checkout, "rev-parse", "--show-toplevel")).resolve() != checkout:
        raise CheckoutBlocked("workspace_config_changed")
    if git(checkout, "symbolic-ref", "--quiet", "HEAD") != "refs/heads/" + branch:
        raise CheckoutBlocked("workspace_branch_changed")
    if git(checkout, "rev-parse", "--verify", "HEAD") != commit:
        raise CheckoutBlocked("workspace_commit_changed")
    if _populated_submodule(checkout) or git(
        checkout,
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
        "--ignored=matching",
        "--ignore-submodules=all",
    ):
        raise CheckoutBlocked("workspace_dirty")


def _populated_submodule(checkout: Path) -> bool:
    # The pilot does not initialize submodules or run Git in an existing submodule.
    for record in git(checkout, "ls-files", "--stage", "-z").split("\0"):
        if record.startswith("160000 "):
            relative = Path(record.partition("\t")[2])
            path = checkout / relative
            if relative.is_absolute() or ".." in relative.parts or path.resolve() != path:
                return True
            if path.exists() and (not path.is_dir() or next(path.iterdir(), None) is not None):
                return True
    return False
